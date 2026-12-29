/* SPDX-FileCopyrightText: 2026 flightframe
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once

/* Words on the glass, for the one page the frame draws by itself.
 *
 * The setup page used to be a bare QR: nothing said why it had appeared,
 * what to do with it, or that the hotspot behind it closes after a while.
 * This is the text around the QR and the little it takes to draw it: two
 * compiled-in typefaces and a centred line. Pure C over a caller's frame
 * buffer, so the layout is checked on a desk (tests/test_page_text.c). */

#include <stdbool.h>
#include <stdint.h>

#include "frame_policy.h"

#define FP_PAGE_WIDTH 1200
#define FP_PAGE_HEIGHT 1600
/* Text keeps this far from the left and right edges. */
#define FP_PAGE_MARGIN 40

typedef enum {
    FP_FONT_BODY = 0,
    FP_FONT_TITLE = 1,
} fp_font_t;

#define FP_CAPTION_TITLES 2
#define FP_CAPTION_LINES 5
#define FP_CAPTION_LINE_MAX 96

/* What is printed around the QR: the reason above it, the instructions
 * below. Italian first, then English, as on the form it leads to. An empty
 * string is a line left out. */
typedef struct {
    char title[FP_CAPTION_TITLES][FP_CAPTION_LINE_MAX];
    char line[FP_CAPTION_LINES][FP_CAPTION_LINE_MAX];
} fp_caption_t;

/* The caption of the setup page: why it opened, how to use it, the name of
 * the frame's hotspot for a phone that will not read the QR, how long the
 * hotspot stays up and the gesture that brings it back. */
void fp_caption_for_setup(fp_caption_t *out, fp_attention_t why,
                          const char *hotspot, uint32_t open_minutes,
                          uint32_t hold_ms);

int fp_text_width(fp_font_t font, const char *utf8);
int fp_text_line_height(fp_font_t font);

/* One black pixel in a 4-bit-per-pixel panel buffer; out of range is
 * ignored. */
void fp_page_set_black(uint8_t *fb, int x, int y);

/* One line, centred, its line box starting at row y. */
void fp_text_draw_centered(uint8_t *fb, fp_font_t font, int y,
                           const char *utf8);

/* The caption's lines, in their places around a captioned QR. */
void fp_caption_draw(uint8_t *fb, const fp_caption_t *caption);

/* Where a QR of `modules` modules a side goes: the size of a module in
 * pixels and the corner of its first module. Alone it fills the panel's
 * width; with a caption it leaves room above and below. False if it cannot
 * be drawn at even one pixel a module. */
typedef struct {
    int scale;
    int origin_x;
    int origin_y;
} fp_qr_place_t;

bool fp_qr_place(int modules, bool captioned, fp_qr_place_t *out);
