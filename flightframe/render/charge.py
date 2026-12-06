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
        "masthead_r": "NEEDS CHARGING",
        "step1_title": "STEP 1",
        "step1_head": "USB-C on the back",
        "step1_sub": "Any phone charger",
        "step2_title": "STEP 2",
        "step2_head": "Starts on its own",
        "step2_sub": "No buttons to press",
        "port_label": "USB-C",
        "rear_label": "BACK OF FRAME",
        "footer_r": "FLIGHTFRAME",
    },
    "it": {
        "masthead_l": "BATTERIA SCARICA",
        "masthead_r": "DA CARICARE",
        "step1_title": "PASSO 1",
        "step1_head": "USB-C sul retro",
        "step1_sub": "Qualsiasi caricatore",
        "step2_title": "PASSO 2",
        "step2_head": "Riparte da sola",
        "step2_sub": "Nessun tasto da premere",
        "port_label": "USB-C",
        "rear_label": "RETRO CORNICE",
        "footer_r": "FLIGHTFRAME",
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

    # 2. Framed low-battery illustration (no fake percentage scale)
    bay_x, bay_y, bay_w, bay_h = 76, 176, 1048, 448
    c.add(f'<rect x="{bay_x}" y="{bay_y}" width="{bay_w}" height="{bay_h}" '
          f'fill="url(#charge-stipple)" stroke="{ink}" stroke-width="4"/>')

    # Corner registration ticks
    inset, tick = 24, 16
    tb, bb = bay_y + inset, bay_y + bay_h - inset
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
    bat_y = bay_y + round((bay_h - bat_h) / 2)

    c.rect(bat_x - 24, bat_y - 24, total_w + 48, bat_h + 48, paper, stroke=ink, stroke_width="4")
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

    # 3. Primary human message (preserves original EN/IT STRINGS verbatim)
    c.text(76, 762, title, size=fit(title, 108, 1048, family=DISPLAY, weight="700"),
           weight="700", family=DISPLAY, fill=ink)
    c.rect(76, 792, 128, 8, red)
    c.text(76, 866, line1, size=fit(line1, 38, 1048, family=SANS, weight="700"),
           weight="700", family=SANS, fill=blue)
    c.text(76, 924, line2, size=fit(line2, 32, 1048, family=SANS, weight="400"),
           weight="400", family=SANS, fill=ink)

    # 4. Two-column charging guide
    ledger_top, ledger_bot, split_x = 1016, 1396, 636
    c.line(76, ledger_top, 1124, ledger_top, stroke=ink, width=4)
    c.line(split_x, ledger_top, split_x, ledger_bot, stroke=ink, width=2)

    # Column 1: Rear USB-C schematic + step copy
    c.text(76, ledger_top + 56, t["step1_title"], size=24, weight="700",
           family=MONO, fill=blue, spacing=1.5)
    dx, dy = 76, ledger_top + 92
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
    c.text(sx, dy + 48, t["step1_head"], size=fit(t["step1_head"], 44, 290, family=DISPLAY, weight="700"),
           weight="700", family=DISPLAY, fill=ink)
    c.text(sx, dy + 92, t["step1_sub"], size=fit(t["step1_sub"], 27, 290, family=SANS, weight="400"),
           weight="400", family=SANS, fill=blue)
    c.rect(sx, dy + 118, 118, 36, ink)
    c.text(sx + 59, dy + 144, t["port_label"], size=23, weight="700", family=MONO, fill=paper, anchor="middle")
    c.text(dx, ledger_bot - 24, t["rear_label"], size=23, weight="400", family=MONO, fill=blue)

    # Column 2: Automatic recovery (no redundant pill)
    rx = split_x + 34
    c.rect(split_x + 2, ledger_top + 2, 1124 - split_x - 2, 10, green)
    c.text(rx, ledger_top + 56, t["step2_title"], size=24, weight="700",
           family=MONO, fill=green, spacing=1.5)
    c.text(rx, ledger_top + 142, t["step2_head"], size=fit(t["step2_head"], 56, 440, family=DISPLAY, weight="700"),
           weight="700", family=DISPLAY, fill=ink)
    c.text(rx, ledger_top + 196, t["step2_sub"], size=fit(t["step2_sub"], 28, 440, family=SANS, weight="400"),
           weight="400", family=SANS, fill=blue)

    # 5. Footer colophon
    c.line(76, 1470, 1124, 1470, stroke=red, width=4)
    c.text(76, 1528, label, size=28, weight="700", family=MONO, fill=blue)
    c.text(1124, 1528, t["footer_r"], size=24, weight="700", family=MONO,
           fill=ink, anchor="end", spacing=1.5)
    return c
