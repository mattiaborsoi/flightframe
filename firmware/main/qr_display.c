/* SPDX-FileCopyrightText: 2026 YODE PTE LTD
 * SPDX-License-Identifier: Apache-2.0 */
#include "qr_display.h"

#include <string.h>

#include "esp_heap_caps.h"
#include "esp_log.h"
#include "nvs.h"
#include "qrcode.h"

#include "api_client.h"
#include "nvs_schema.h"
#include "panel.h"

typedef struct {
    uint8_t *framebuffer;
    const fp_caption_t *caption;   /* flightframe: words around the QR */
    esp_err_t result;
} qr_context_t;

/* qrcode 0.1.x has no callback context. Generation is serialized by the
 * state machine, so a short-lived private pointer is sufficient. */
static qr_context_t *s_context;

esp_err_t fp_qr_invalidate_cached_poster(void)
{
    nvs_handle_t nvs = 0;
    esp_err_t err = nvs_open(FP_NVS_NAMESPACE, NVS_READWRITE, &nvs);
    if (err != ESP_OK) {
        return err;
    }
    err = nvs_erase_key(nvs, FP_NVS_IMAGE_HASH);
    if (err == ESP_ERR_NVS_NOT_FOUND) {
        err = ESP_OK;
    }
    if (err == ESP_OK) {
        err = nvs_commit(nvs);
    }
    nvs_close(nvs);
    return err;
}

static void render_qr(esp_qrcode_handle_t qr)
{
    qr_context_t *ctx = s_context;
    if (!ctx) {
        return;
    }
    int modules = esp_qrcode_get_size(qr);
    fp_qr_place_t place;
    if (!fp_qr_place(modules, ctx->caption != NULL, &place)) {
        ctx->result = ESP_ERR_INVALID_SIZE;
        return;
    }
    int scale = place.scale;
    int origin_x = place.origin_x;
    int origin_y = place.origin_y;
    for (int my = 0; my < modules; ++my) {
        for (int mx = 0; mx < modules; ++mx) {
            if (!esp_qrcode_get_module(qr, mx, my)) {
                continue;
            }
            int x0 = origin_x + mx * scale;
            int y0 = origin_y + my * scale;
            for (int y = y0; y < y0 + scale; ++y) {
                for (int x = x0; x < x0 + scale; ++x) {
                    fp_page_set_black(ctx->framebuffer, x, y);
                }
            }
        }
    }
    if (ctx->caption) {
        fp_caption_draw(ctx->framebuffer, ctx->caption);
    }
    ctx->result = fp_panel_draw(ctx->framebuffer);
}

esp_err_t fp_qr_display(const char *payload)
{
    return fp_qr_display_captioned(payload, NULL);
}

esp_err_t fp_qr_display_captioned(const char *payload,
                                  const fp_caption_t *caption)
{
    if (!payload || payload[0] == '\0') {
        return ESP_ERR_INVALID_ARG;
    }
    esp_err_t err = fp_qr_invalidate_cached_poster();
    if (err != ESP_OK) {
        /* Never put a QR on glass while the old poster hash can still make
         * the recovery poll skip the redraw. */
        return err;
    }
    uint8_t *buf = heap_caps_malloc(FP_IMAGE_BYTES,
                                    MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!buf) {
        return ESP_ERR_NO_MEM;
    }
    memset(buf, 0x11, FP_IMAGE_BYTES); /* Spectra code 1 = white */
    qr_context_t ctx = {
        .framebuffer = buf,
        .caption = caption,
        .result = ESP_FAIL,
    };
    esp_qrcode_config_t cfg = ESP_QRCODE_CONFIG_DEFAULT();
    cfg.display_func = render_qr;
    cfg.max_qrcode_version = 20;
    cfg.qrcode_ecc_level = ESP_QRCODE_ECC_QUART;
    /* The upstream 0.1.x component logs the encoded text at INFO. QR
     * payloads contain live credentials/nonces and must never be logged. */
    esp_log_level_set("QRCODE", ESP_LOG_NONE);
    s_context = &ctx;
    err = esp_qrcode_generate(&cfg, payload);
    s_context = NULL;
    if (err == ESP_OK) {
        err = ctx.result;
    }
    heap_caps_free(buf);
    return err;
}
