"""Please-charge poster: what a frame shows when its battery is nearly flat.

Not a design anyone can pick — the server swaps to it when telemetry reports
low voltage, and swaps back when the frame reports recovery. E-ink keeps it
visible even after the battery finally dies, which is the whole point: a dead
frame explains itself instead of freezing on a stale sky.

Nothing on it changes from one wake to the next, so the frame paints it
once and then leaves the glass alone.
"""
from __future__ import annotations

from .. import palette
from ..canvas import DISPLAY, MONO, SANS, Canvas, fit

STRINGS = {
    "en": ("Please charge me", "plug USB-C into the back of the frame",
           "the sky returns on its own once charging"),
    "it": ("Caricami, per favore", "collega il cavo USB-C dietro la cornice",
           "le immagini tornano da sole appena in carica"),
}

_COPY = {
    "en": {
        "masthead_l": "LOW BATTERY",
        "masthead_r": "POWER RESERVE · STANDBY",
        "plate_l": "BATTERY LEVEL",
        "plate_badge": "USB-C · 5V",
        "reserve_tag": "UNDER 15%",
        "step1_title": "01 · CONNECT POWER",
        "step1_head": "Rear USB-C port",
        "step1_sub": "Any standard 5V charger",
        "step2_title": "02 · RECOVERY",
        "step2_head": "Automatic resume",
        "step2_sub": "No buttons needed",
        "step2_pill": "AUTO-RESUME",
        "port_label": "USB-C",
        "rear_label": "BACK OF FRAME",
        "footer_r": "FLIGHTFRAME · POWER RESERVE",
    },
    "it": {
        "masthead_l": "BATTERIA SCARICA",
        "masthead_r": "RISERVA · IN ATTESA",
        "plate_l": "LIVELLO BATTERIA",
        "plate_badge": "USB-C · 5V",
        "reserve_tag": "SOTTO IL 15%",
        "step1_title": "01 · COLLEGAMENTO",
        "step1_head": "Porta USB-C dietro",
        "step1_sub": "Qualsiasi caricatore da 5V",
        "step2_title": "02 · RIPRISTINO",
        "step2_head": "Ripresa automatica",
        "step2_sub": "Nessun tasto richiesto",
        "step2_pill": "AUTOMATICO",
        "port_label": "USB-C",
        "rear_label": "RETRO CORNICE",
        "footer_r": "FLIGHTFRAME · RISERVA",
    },
}


def render(*, label: str, lang: str = "en") -> Canvas:
    c = Canvas(background=palette.PAPER)
    ink = palette.INK
    paper = palette.PAPER
    red = palette.HEX["red"]
    blue = palette.HEX["blue"]
    green = palette.HEX["green"]
    yellow = palette.HEX["yellow"]

    title, line1, line2 = STRINGS.get(lang, STRINGS["en"])
    t = _COPY.get(lang, _COPY["en"])

    # Coarse 1-bit Slate Blue stipple for recessed instrument plate
    c.add(
        f'<defs><pattern id="charge-stipple" width="12" height="12" patternUnits="userSpaceOnUse">'
        f'<rect width="12" height="12" fill="{paper}"/>'
        f'<rect x="0" y="0" width="2" height="2" fill="{blue}"/>'
        f'<rect x="6" y="6" width="2" height="2" fill="{blue}"/>'
        f'</pattern></defs>'
    )

    # 1. Full-bleed Brick Red masthead + Ochre caution accent band
    c.rect(0, 0, 1200, 108, red)
    c.text(76, 72, t["masthead_l"], size=52, weight="700", family=DISPLAY,
           fill=paper, spacing=3)
    c.text(1124, 66, t["masthead_r"], size=25, weight="700", family=MONO,
           fill=paper, anchor="end", spacing=1.5)
    c.rect(0, 108, 1200, 12, yellow)
    c.line(0, 120, 1200, 120, stroke=ink, width=4)

    # 2. Swiss instrument bay: 5-cell battery gauge
    bay_x, bay_y, bay_w, bay_h = 76, 172, 1048, 564
    c.add(f'<rect x="{bay_x}" y="{bay_y}" width="{bay_w}" height="{bay_h}" '
          f'fill="url(#charge-stipple)" stroke="{ink}" stroke-width="4"/>')
    c.rect(bay_x, bay_y, bay_w, 64, paper, stroke=ink, stroke_width="4")
    c.text(bay_x + 28, bay_y + 42, t["plate_l"], size=25, weight="700",
           family=MONO, fill=ink, spacing=2)

    badge_w, badge_h = 192, 40
    badge_x, badge_y = bay_x + bay_w - badge_w - 20, bay_y + 12
    c.rect(badge_x, badge_y, badge_w, badge_h, yellow, stroke=ink, stroke_width="2")
    c.text(badge_x + badge_w / 2, badge_y + 29, t["plate_badge"], size=23,
           weight="700", family=MONO, fill=ink, anchor="middle", spacing=1)

    res_w = 240
    res_x = badge_x - res_w - 14
    c.rect(res_x, badge_y, res_w, badge_h, red)
    c.text(res_x + res_w / 2, badge_y + 29, t["reserve_tag"], size=23,
           weight="700", family=MONO, fill=paper, anchor="middle", spacing=1)

    # Corner registration ticks
    inset, tick = 22, 16
    tb, bb = bay_y + 64 + inset, bay_y + bay_h - inset
    lb, rb = bay_x + inset, bay_x + bay_w - inset
    c.path(
        f"M {lb} {tb + tick} L {lb} {tb} L {lb + tick} {tb} "
        f"M {rb - tick} {tb} L {rb} {tb} L {rb} {tb + tick} "
        f"M {lb} {bb - tick} L {lb} {bb} L {lb + tick} {bb} "
        f"M {rb - tick} {bb} L {rb} {bb} L {rb} {bb - tick}",
        stroke=ink, width=4,
    )

    bat_w, bat_h, cap_w, cap_gap = 680, 264, 42, 14
    total_w = bat_w + cap_gap + cap_w
    bat_x = round(600 - total_w / 2)
    bat_y = bay_y + 124

    c.rect(bat_x - 20, bat_y - 20, total_w + 40, bat_h + 40, paper, stroke=ink, stroke_width="4")
    c.add(f'<rect x="{bat_x}" y="{bat_y}" width="{bat_w}" height="{bat_h}" rx="12" '
          f'fill="{paper}" stroke="{ink}" stroke-width="10"/>')
    c.add(f'<rect x="{bat_x + bat_w + cap_gap}" y="{bat_y + 74}" width="{cap_w}" '
          f'height="{bat_h - 148}" rx="8" fill="{ink}"/>')

    cell_pad, cell_gap, cell_count = 24, 16, 5
    inner_w = bat_w - cell_pad * 2
    inner_h = bat_h - cell_pad * 2
    cell_w = (inner_w - cell_gap * (cell_count - 1)) / cell_count
    for i in range(cell_count):
        cx = round(bat_x + cell_pad + i * (cell_w + cell_gap))
        cw = round(cell_w)
        cy = bat_y + cell_pad
        if i == 0:
            c.add(f'<rect x="{cx}" y="{cy}" width="{cw}" height="{inner_h}" rx="4" fill="{red}"/>')
            mx, my = cx + cw / 2, cy + inner_h / 2
            pts = (
                f"{mx + 10:.1f},{my - 48:.1f} {mx - 22:.1f},{my + 6:.1f} "
                f"{mx - 2:.1f},{my + 6:.1f} {mx - 10:.1f},{my + 48:.1f} "
                f"{mx + 22:.1f},{my - 6:.1f} {mx + 2:.1f},{my - 6:.1f}"
            )
            c.add(f'<polygon points="{pts}" fill="{paper}"/>')
        else:
            c.add(f'<rect x="{cx}" y="{cy}" width="{cw}" height="{inner_h}" rx="4" '
                  f'fill="{paper}" stroke="{blue}" stroke-width="2" stroke-dasharray="10 8"/>')

    # Calibrated 0-100% scale bar
    scale_y = bat_y + bat_h + 54
    scale_l, scale_w = bat_x - 20, total_w + 40
    track_l, track_r = scale_l + 44, scale_l + scale_w - 44
    track_span = track_r - track_l
    c.rect(scale_l, scale_y - 14, scale_w, 76, paper, stroke=ink, stroke_width="2")
    c.line(track_l, scale_y + 12, track_r, scale_y + 12, stroke=ink, width=4)
    c.line(track_l, scale_y + 12, round(track_l + track_span * 0.12), scale_y + 12, stroke=red, width=8)
    for pct in (0, 25, 50, 75, 100):
        tx = round(track_l + (pct / 100.0) * track_span)
        c.line(tx, scale_y + 2, tx, scale_y + 22, stroke=red if pct == 0 else ink, width=4)
        c.text(tx, scale_y + 50, f"{pct}%", size=23, weight="700", family=MONO,
               fill=red if pct == 0 else blue, anchor="middle")

    # 3. Primary human message (preserves original EN/IT STRINGS verbatim)
    c.text(76, 868, title, size=fit(title, 104, 1048, family=DISPLAY, weight="700"),
           weight="700", family=DISPLAY, fill=ink)
    c.rect(76, 894, 128, 8, red)
    c.text(76, 962, line1, size=fit(line1, 36, 1048, family=SANS, weight="700"),
           weight="700", family=SANS, fill=blue)
    c.text(76, 1018, line2, size=fit(line2, 31, 1048, family=SANS, weight="400"),
           weight="400", family=SANS, fill=ink)

    # 4. Two-column ground-power instruction ledger
    ledger_top, ledger_bot, split_x = 1086, 1418, 636
    c.line(76, ledger_top, 1124, ledger_top, stroke=ink, width=4)
    c.line(split_x, ledger_top, split_x, ledger_bot, stroke=ink, width=4)

    # Column 1: Rear USB-C schematic + step copy
    c.text(76, ledger_top + 48, t["step1_title"], size=24, weight="700",
           family=MONO, fill=blue, spacing=1.5)
    dx, dy = 76, ledger_top + 74
    c.add(f'<rect x="{dx}" y="{dy}" width="104" height="142" rx="4" fill="{paper}" stroke="{ink}" stroke-width="4"/>')
    c.add(f'<rect x="{dx + 14}" y="{dy + 14}" width="76" height="114" fill="none" stroke="{blue}" stroke-width="2" stroke-dasharray="6 6"/>')
    c.add(f'<rect x="{dx + 80}" y="{dy + 84}" width="24" height="22" rx="4" fill="{ink}"/>')
    px, py = dx + 136, dy + 80
    c.line(dx + 130, dy + 95, dx + 109, dy + 95, stroke=red, width=4)
    c.add(f'<polyline points="{dx + 119},{dy + 86} {dx + 109},{dy + 95} {dx + 119},{dy + 104}" fill="none" stroke="{red}" stroke-width="4"/>')
    c.add(f'<rect x="{px}" y="{py + 7}" width="16" height="16" rx="2" fill="{blue}"/>')
    c.add(f'<rect x="{px + 16}" y="{py}" width="38" height="30" rx="5" fill="{ink}"/>')
    c.path(f"M {px + 54} {py + 15} L {px + 68} {py + 15} Q {px + 80} {py + 15} {px + 80} {py + 30} L {px + 80} {dy + 142}",
           stroke=ink, width=6)

    sx = dx + 240
    c.text(sx, dy + 48, t["step1_head"], size=fit(t["step1_head"], 40, 290, family=DISPLAY, weight="700"),
           weight="700", family=DISPLAY, fill=ink)
    c.text(sx, dy + 90, t["step1_sub"], size=fit(t["step1_sub"], 25, 290, family=SANS, weight="400"),
           weight="400", family=SANS, fill=blue)
    c.rect(sx, dy + 114, 118, 36, ink)
    c.text(sx + 59, dy + 140, t["port_label"], size=23, weight="700", family=MONO, fill=paper, anchor="middle")
    c.text(dx, ledger_bot - 22, t["rear_label"], size=23, weight="400", family=MONO, fill=blue)

    # Column 2: Automatic recovery
    rx = split_x + 34
    c.rect(split_x + 2, ledger_top + 2, 1124 - split_x - 2, 10, green)
    c.text(rx, ledger_top + 54, t["step2_title"], size=24, weight="700",
           family=MONO, fill=green, spacing=1.5)
    c.text(rx, ledger_top + 128, t["step2_head"], size=fit(t["step2_head"], 48, 440, family=DISPLAY, weight="700"),
           weight="700", family=DISPLAY, fill=ink)
    c.text(rx, ledger_top + 176, t["step2_sub"], size=fit(t["step2_sub"], 28, 440, family=SANS, weight="400"),
           weight="400", family=SANS, fill=blue)
    c.rect(rx, ledger_top + 216, 224, 44, green)
    c.circle(rx + 24, ledger_top + 238, 7, fill=paper, stroke="none", width=0)
    c.text(rx + 44, ledger_top + 247, t["step2_pill"], size=24, weight="700", family=MONO, fill=paper)

    # 5. Footer colophon
    c.line(76, 1470, 1124, 1470, stroke=red, width=4)
    c.text(76, 1528, label, size=28, weight="700", family=MONO, fill=blue)
    c.text(1124, 1528, t["footer_r"], size=24, weight="700", family=MONO,
           fill=ink, anchor="end", spacing=1.5)
    return c
