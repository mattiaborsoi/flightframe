/* SPDX-FileCopyrightText: 2026 flightframe
 * SPDX-License-Identifier: Apache-2.0 */
#include "page_text.h"

#include <stddef.h>
#include <stdio.h>
#include <string.h>

#define ROW_BYTES (FP_PAGE_WIDTH / 2)
#define QUIET_MODULES 4

/* A captioned page, top to bottom: the reason, the QR, the instructions. */
#define TITLE_TOP 84
#define QR_TOP 306
#define QR_BOX 840
#define LINES_TOP 1176
#define GROUP_GAP 26

typedef struct {
    uint16_t cp;        /* Unicode code point                       */
    uint8_t advance;    /* pen movement, pixels                     */
    int8_t x;           /* bitmap's left edge from the pen          */
    uint8_t y;          /* bitmap's top edge from the line's top    */
    uint8_t w, h;       /* bitmap size                              */
    uint32_t at;        /* first byte; rows are padded to a byte    */
} glyph_t;

typedef struct {
    uint8_t line;       /* line box height                          */
    uint8_t count;
    const glyph_t *glyphs;
    const uint8_t *bits;
} font_t;

#include "page_glyphs.inc"

/* One code point of UTF-8; anything malformed reads as '?'. */
static uint32_t next_cp(const char **text)
{
    const unsigned char *s = (const unsigned char *)*text;
    uint32_t cp = *s++;
    int more = 0;
    if (cp >= 0xf0) {
        cp &= 0x07;
        more = 3;
    } else if (cp >= 0xe0) {
        cp &= 0x0f;
        more = 2;
    } else if (cp >= 0xc0) {
        cp &= 0x1f;
        more = 1;
    } else if (cp >= 0x80) {
        cp = '?';
    }
    while (more-- > 0) {
        if ((*s & 0xc0) != 0x80) {
            cp = '?';
            break;
        }
        cp = (cp << 6) | (*s++ & 0x3f);
    }
    *text = (const char *)s;
    return cp;
}

static const glyph_t *glyph(const font_t *font, uint32_t cp)
{
    const glyph_t *unknown = &font->glyphs[0];
    for (int i = 0; i < font->count; ++i) {
        if (font->glyphs[i].cp == cp) {
            return &font->glyphs[i];
        }
        if (font->glyphs[i].cp == '?') {
            unknown = &font->glyphs[i];
        }
    }
    return unknown;
}

int fp_text_line_height(fp_font_t font)
{
    return s_fonts[font].line;
}

int fp_text_width(fp_font_t font, const char *utf8)
{
    int width = 0;
    while (*utf8) {
        width += glyph(&s_fonts[font], next_cp(&utf8))->advance;
    }
    return width;
}

void fp_page_set_black(uint8_t *fb, int x, int y)
{
    if (x < 0 || x >= FP_PAGE_WIDTH || y < 0 || y >= FP_PAGE_HEIGHT) {
        return;
    }
    size_t i = (size_t)y * ROW_BYTES + (size_t)x / 2;
    if ((x & 1) == 0) {
        fb[i] &= 0x0f; /* left pixel is the high nibble */
    } else {
        fb[i] &= 0xf0;
    }
}

void fp_text_draw_centered(uint8_t *fb, fp_font_t font, int y,
                           const char *utf8)
{
    const font_t *f = &s_fonts[font];
    int pen = (FP_PAGE_WIDTH - fp_text_width(font, utf8)) / 2;
    while (*utf8) {
        const glyph_t *g = glyph(f, next_cp(&utf8));
        int stride = (g->w + 7) / 8;
        for (int row = 0; row < g->h; ++row) {
            const uint8_t *bits = f->bits + g->at + (size_t)row * stride;
            for (int col = 0; col < g->w; ++col) {
                if (bits[col / 8] & (0x80 >> (col % 8))) {
                    fp_page_set_black(fb, pen + g->x + col, y + g->y + row);
                }
            }
        }
        pen += g->advance;
    }
}

static void titles(fp_attention_t why, const char **it, const char **en)
{
    switch (why) {
    case FP_ATTN_WIFI:
        *it = "Wi-Fi non raggiungibile";
        *en = "Can't join the saved Wi-Fi";
        break;
    case FP_ATTN_DNS:
        *it = "Server non trovato (DNS)";
        *en = "Can't find the server (DNS)";
        break;
    case FP_ATTN_CLOCK:
        *it = "Internet non raggiungibile";
        *en = "No internet connection";
        break;
    case FP_ATTN_SERVER:
        *it = "Il server non risponde";
        *en = "The server isn't answering";
        break;
    case FP_ATTN_NEEDS_CODE:
        *it = "Cornice da registrare";
        *en = "Frame needs registering";
        break;
    case FP_ATTN_USER:
        *it = "Cambia rete Wi-Fi";
        *en = "Change Wi-Fi network";
        break;
    default:
        *it = "Collega la cornice al Wi-Fi";
        *en = "Connect the frame to Wi-Fi";
        break;
    }
}

void fp_caption_for_setup(fp_caption_t *out, fp_attention_t why,
                          const char *hotspot, uint32_t open_minutes,
                          uint32_t hold_ms)
{
    memset(out, 0, sizeof(*out));
    const char *it = "";
    const char *en = "";
    titles(why, &it, &en);
    snprintf(out->title[0], FP_CAPTION_LINE_MAX, "%s", it);
    snprintf(out->title[1], FP_CAPTION_LINE_MAX, "%s", en);
    snprintf(out->line[0], FP_CAPTION_LINE_MAX,
             "Inquadra il codice con il telefono e scegli la rete Wi-Fi.");
    snprintf(out->line[1], FP_CAPTION_LINE_MAX,
             "Scan the code with your phone and choose the Wi-Fi network.");
    if (hotspot && hotspot[0]) {
        /* For a phone that will not read the QR. A hotspot name too long
         * for the line loses the address first, then the line. */
        const int room = FP_PAGE_WIDTH - 2 * FP_PAGE_MARGIN;
        snprintf(out->line[2], FP_CAPTION_LINE_MAX,
                 "Oppure \xc2\xb7 Or: Wi-Fi \"%.32s\", http://192.168.4.1",
                 hotspot);
        if (fp_text_width(FP_FONT_BODY, out->line[2]) > room) {
            snprintf(out->line[2], FP_CAPTION_LINE_MAX,
                     "Oppure \xc2\xb7 Or: Wi-Fi \"%.32s\"", hotspot);
        }
        if (fp_text_width(FP_FONT_BODY, out->line[2]) > room) {
            out->line[2][0] = 0;
        }
    }
    unsigned minutes = (unsigned)open_minutes;
    unsigned seconds = (unsigned)((hold_ms + 500) / 1000);
    if (seconds != 0) {
        snprintf(out->line[3], FP_CAPTION_LINE_MAX,
                 "Si chiude dopo %u minuti: per riaprirla tieni premuto "
                 "un tasto %u secondi.", minutes, seconds);
        snprintf(out->line[4], FP_CAPTION_LINE_MAX,
                 "It closes after %u minutes: to reopen it, hold any "
                 "button for %u seconds.", minutes, seconds);
    }
}

void fp_caption_draw(uint8_t *fb, const fp_caption_t *caption)
{
    int y = TITLE_TOP;
    for (int i = 0; i < FP_CAPTION_TITLES; ++i) {
        if (caption->title[i][0]) {
            fp_text_draw_centered(fb, FP_FONT_TITLE, y, caption->title[i]);
            y += fp_text_line_height(FP_FONT_TITLE);
        }
    }
    y = LINES_TOP;
    for (int i = 0; i < FP_CAPTION_LINES; ++i) {
        if (i == 2 || i == 3) {
            y += GROUP_GAP;    /* how to; the other way in; how to reopen */
        }
        if (caption->line[i][0]) {
            fp_text_draw_centered(fb, FP_FONT_BODY, y, caption->line[i]);
            y += fp_text_line_height(FP_FONT_BODY);
        }
    }
}

bool fp_qr_place(int modules, bool captioned, fp_qr_place_t *out)
{
    if (modules <= 0) {
        return false;
    }
    int total = modules + 2 * QUIET_MODULES;
    int box = captioned ? QR_BOX
        : (FP_PAGE_WIDTH < FP_PAGE_HEIGHT ? FP_PAGE_WIDTH : FP_PAGE_HEIGHT);
    int scale = box / total;
    if (scale < 1) {
        return false;
    }
    int square = total * scale;
    int top = captioned ? QR_TOP + (QR_BOX - square) / 2
                        : (FP_PAGE_HEIGHT - square) / 2;
    out->scale = scale;
    out->origin_x = (FP_PAGE_WIDTH - square) / 2 + QUIET_MODULES * scale;
    out->origin_y = top + QUIET_MODULES * scale;
    return true;
}
