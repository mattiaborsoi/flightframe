/* SPDX-FileCopyrightText: 2026 flightframe
 * SPDX-License-Identifier: Apache-2.0 */
/* Host test for the words on the setup page: every line of every caption
 * fits the glass, the layout leaves the QR alone, and a letter the
 * typeface lacks cannot draw outside the buffer. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../main/page_text.h"

#define BYTES (FP_PAGE_WIDTH * FP_PAGE_HEIGHT / 2)

static int black(const uint8_t *fb, int x, int y)
{
    uint8_t b = fb[(size_t)y * (FP_PAGE_WIDTH / 2) + x / 2];
    return ((x & 1) ? (b & 0x0f) : (b >> 4)) == 0;
}

static int row_has_ink(const uint8_t *fb, int y)
{
    for (int x = 0; x < FP_PAGE_WIDTH; ++x) {
        if (black(fb, x, y)) {
            return 1;
        }
    }
    return 0;
}

int main(void)
{
    const int room = FP_PAGE_WIDTH - 2 * FP_PAGE_MARGIN;
    /* The longest hotspot name a build can produce: 32 characters. */
    const char *hotspots[] = { "Frame-8088", "Cornice-9DF8",
                               "ABCDEFGHIJKLMNOPQRSTUVWXYZ-ABCD",
                               "WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW" };
    fp_caption_t cap;

    /* Every reason, known or not, gets two titles and they all fit. */
    for (int why = 0; why <= 9; ++why) {
        for (size_t h = 0; h < sizeof(hotspots) / sizeof(hotspots[0]); ++h) {
            fp_caption_for_setup(&cap, (fp_attention_t)why, hotspots[h],
                                 15, 3000);
            for (int i = 0; i < FP_CAPTION_TITLES; ++i) {
                assert(cap.title[i][0]);
                assert(fp_text_width(FP_FONT_TITLE, cap.title[i]) <= room);
            }
            for (int i = 0; i < FP_CAPTION_LINES; ++i) {
                assert(cap.line[i][0] || (i == 2 && h == 3));
                assert(fp_text_width(FP_FONT_BODY, cap.line[i]) <= room);
            }
            /* The hotspot is named whole or not at all; the widest name
             * possible is left out, and the two real ones keep the address
             * of the form as well. */
            assert(h == 3 ? !cap.line[2][0]
                          : strstr(cap.line[2], hotspots[h]) != NULL);
            assert(h > 1 || strstr(cap.line[2], "192.168.4.1"));
        }
    }
    /* The reason is the reason, in both languages. */
    fp_caption_for_setup(&cap, FP_ATTN_WIFI, "Frame-8088", 15, 3000);
    assert(strstr(cap.title[0], "Wi-Fi") && strstr(cap.title[1], "Wi-Fi"));
    assert(strstr(cap.line[3], "15 minuti") && strstr(cap.line[3], "3 secondi"));
    assert(strstr(cap.line[4], "15 minutes") && strstr(cap.line[4], "3 seconds"));
    fp_caption_for_setup(&cap, FP_ATTN_DNS, "Frame-8088", 15, 3000);
    assert(strstr(cap.title[0], "DNS") && strstr(cap.title[1], "DNS"));
    /* A build with the hold gesture switched off promises no gesture, and
     * no hotspot name prints no empty quotes. */
    fp_caption_for_setup(&cap, FP_ATTN_WIFI, "", 15, 0);
    assert(!cap.line[2][0] && !cap.line[3][0] && !cap.line[4][0]);

    /* Widths: empty is nothing, accents are letters not question marks,
     * and bytes that are not UTF-8 count as one unknown letter each. */
    assert(fp_text_width(FP_FONT_BODY, "") == 0);
    assert(fp_text_width(FP_FONT_BODY, "ab") ==
           fp_text_width(FP_FONT_BODY, "a") + fp_text_width(FP_FONT_BODY, "b"));
    assert(fp_text_width(FP_FONT_TITLE, "Wi-Fi") >
           fp_text_width(FP_FONT_BODY, "Wi-Fi"));
    assert(fp_text_width(FP_FONT_BODY, "\xc3\xa8") ==
           fp_text_width(FP_FONT_BODY, "e"));
    assert(fp_text_width(FP_FONT_BODY, "\xff\xfe") ==
           2 * fp_text_width(FP_FONT_BODY, "?"));
    assert(fp_text_width(FP_FONT_BODY, "\xe2\x82\xac") ==
           fp_text_width(FP_FONT_BODY, "?"));          /* a euro sign */
    assert(fp_text_width(FP_FONT_BODY, "\xc3") ==
           fp_text_width(FP_FONT_BODY, "?"));          /* cut short */

    /* The QR alone keeps the upstream geometry: full width, centred. */
    fp_qr_place_t p;
    assert(fp_qr_place(29, false, &p));
    assert(p.scale == 32 && p.origin_x == 8 + 4 * 32);
    assert(p.origin_y == (1600 - 37 * 32) / 2 + 4 * 32);
    assert(!fp_qr_place(0, false, &p));
    assert(!fp_qr_place(2000, true, &p));

    /* Drawn: the caption stays clear of the QR and its quiet zone, of the
     * panel's edges, and of rows it has no business in. */
    uint8_t *guarded = malloc(BYTES + 64);
    assert(guarded);
    memset(guarded, 0x11, BYTES + 64);
    uint8_t *fb = guarded + 32;
    fp_caption_for_setup(&cap, FP_ATTN_CLOCK,
                         "ABCDEFGHIJKLMNOPQRSTUVWXYZ-ABCD", 15, 3000);
    fp_caption_draw(fb, &cap);
    for (int modules = 21; modules <= 41; modules += 4) {
        assert(fp_qr_place(modules, true, &p));
        int quiet = 4 * p.scale;
        assert(p.scale >= 12);                 /* a phone reads it easily */
        for (int y = p.origin_y - quiet;
             y < p.origin_y + modules * p.scale + quiet; ++y) {
            assert(!row_has_ink(fb, y));
        }
    }
    assert(row_has_ink(fb, 150) && row_has_ink(fb, 1250));
    for (int y = 0; y < 60; ++y) {
        assert(!row_has_ink(fb, y) && !row_has_ink(fb, 1599 - y));
    }
    for (int y = 0; y < FP_PAGE_HEIGHT; ++y) {
        for (int x = 0; x < FP_PAGE_MARGIN; ++x) {
            assert(!black(fb, x, y) && !black(fb, 1199 - x, y));
        }
    }
    /* Text asked for off the glass is clipped, not written past the end. */
    fp_text_draw_centered(fb, FP_FONT_TITLE, -50, "Wi-Fi");
    fp_text_draw_centered(fb, FP_FONT_TITLE, 1590, "Wi-Fi \xff");
    fp_page_set_black(fb, -1, 0);
    fp_page_set_black(fb, 1200, 1599);
    fp_page_set_black(fb, 0, 1600);
    for (int i = 0; i < 32; ++i) {
        assert(guarded[i] == 0x11 && guarded[32 + BYTES + i] == 0x11);
    }
    free(guarded);

    printf("page_text: all cases pass\n");
    return 0;
}
