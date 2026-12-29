/* SPDX-FileCopyrightText: 2026 YODE PTE LTD
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include "esp_err.h"

#include "page_text.h"

/* Draw one full-screen black/white QR, with a standards-compliant quiet zone.
 * The payload is never logged. */
esp_err_t fp_qr_display(const char *payload);

/* flightframe: the same QR, smaller, with the caption's lines above and
 * below it. A NULL caption is fp_qr_display. */
esp_err_t fp_qr_display_captioned(const char *payload,
                                  const fp_caption_t *caption);

/* Durably invalidate the poster hash before a QR can replace it on glass.
 * Expiry also calls this idempotently before dismissing QR lifecycle state. */
esp_err_t fp_qr_invalidate_cached_poster(void);
