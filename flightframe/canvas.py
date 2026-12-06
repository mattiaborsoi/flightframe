"""Compose a poster as SVG, rasterise it, quantise to six inks, pack for the panel.

Composing in SVG rather than drawing into a bitmap is worth it here: the
aircraft shapes are already SVG, transforms make placement and rotation
trivial, and text layout comes free. Everything rasterises once at 1200x1600.

A note on anti-aliasing. Cairo anti-aliases, and the panel has no greys to
render those soft edges with, so every intermediate pixel gets snapped to
whichever ink is nearest. For line art and type that is exactly what you want —
hard edges. For photographs it is not, which is what `dither=True` is for.
"""
from __future__ import annotations

import hashlib
import html
import io
import os
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from . import palette

# Cairo resolves these against the host's fonts. Three faces, each with one
# job: Barlow Condensed for the big things read from across the room (airport
# codes, flight numbers, countdowns), Inter for sentences and names, IBM Plex
# Mono for anything tabular (times, dates, labels). The Dockerfile installs
# all three and local previews want them too
# (`brew install --cask font-inter font-barlow-condensed font-ibm-plex-mono`)
# so laptop renders, tests, and the deployment share one set of glyph
# metrics. The fallbacks only exist so a bare host still renders
# *something* — with visibly shifted layout.
DISPLAY = "Barlow Condensed, Arial Narrow, Inter, DejaVu Sans, sans-serif"
SANS = "Inter, Helvetica Neue, Helvetica, Arial, DejaVu Sans, sans-serif"
MONO = "IBM Plex Mono, DejaVu Sans Mono, monospace"
SERIF = "Georgia, Times New Roman, DejaVu Serif, serif"


def esc(text: str) -> str:
    return html.escape(str(text), quote=True)


_MEASURE = None


def measure(text: str, size: float, *, family: str = SANS,
            weight: str = "400", spacing: float = 0.0) -> float:
    """How wide cairo will draw `text`, in pixels.

    The posters used to guess (0.6 em a glyph), which is fine for one face
    and wrong for a condensed one next to a monospace one. This asks cairo
    itself, the same way CairoSVG does when it draws: first family in the
    list, and only two weights, regular below 550 and bold from there up.
    """
    global _MEASURE
    text = str(text)
    if not text:
        return 0.0
    try:
        import cairocffi as cairo
        if _MEASURE is None:
            _MEASURE = cairo.Context(
                cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
        first = family.split(",")[0].strip("\"' ")
        bold = weight in ("bold", "bolder") or (
            str(weight).isdigit() and int(weight) >= 550)
        _MEASURE.select_font_face(
            first, cairo.FONT_SLANT_NORMAL,
            cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
        _MEASURE.set_font_size(size)
        width = _MEASURE.text_extents(text)[4]
    except Exception:       # no cairo here (a bare test host): guess
        width = 0.58 * size * len(text)
    return width + spacing * max(len(text) - 1, 0)


def fit(text: str, size: float, max_width: float, *, family: str = SANS,
        weight: str = "400", spacing: float = 0.0,
        floor: float = 23.0) -> float:
    """The largest size up to `size` at which `text` fits in `max_width`,
    never below `floor`: smaller than that does not survive the panel."""
    width = measure(text, size, family=family, weight=weight, spacing=spacing)
    if width <= max_width or width <= 0:
        return size
    return max(floor, size * max_width / width)


@dataclass
class Canvas:
    width: int = palette.WIDTH
    height: int = palette.HEIGHT
    background: str = palette.PAPER
    parts: list[str] = field(default_factory=list)

    def add(self, markup: str) -> None:
        self.parts.append(markup)

    # -- primitives -------------------------------------------------------

    def rect(self, x, y, w, h, fill, **kw) -> None:
        extra = "".join(f' {k.replace("_", "-")}="{v}"' for k, v in kw.items())
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}"{extra}/>')

    def line(self, x1, y1, x2, y2, stroke=palette.INK, width=2.0, **kw) -> None:
        extra = "".join(f' {k.replace("_", "-")}="{v}"' for k, v in kw.items())
        self.add(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
                 f'stroke="{stroke}" stroke-width="{width}"{extra}/>')

    def circle(self, cx, cy, r, fill="none", stroke=palette.INK, width=2.0) -> None:
        self.add(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{fill}" '
                 f'stroke="{stroke}" stroke-width="{width}"/>')

    def path(self, d, fill="none", stroke=palette.INK, width=2.0, **kw) -> None:
        extra = "".join(f' {k.replace("_", "-")}="{v}"' for k, v in kw.items())
        self.add(f'<path d="{d}" fill="{fill}" stroke="{stroke}" '
                 f'stroke-width="{width}"{extra}/>')

    def text(self, x, y, content, size=32, fill=palette.INK, *, anchor="start",
             family=SANS, weight="400", spacing=0.0, style="normal") -> None:
        self.add(
            f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" '
            f'font-weight="{weight}" font-style="{style}" fill="{fill}" '
            f'text-anchor="{anchor}" letter-spacing="{spacing}" '
            f'xml:space="preserve">{esc(content)}</text>'
        )

    def run(self, x, y, parts, size=32, fill=palette.INK, *,
            weight="400", gap=0.0) -> float:
        """Several pieces of text on one baseline, each in its own face:
        `parts` is [(text, family), ...]. For the one case a single face
        cannot carry, a route arrow between two names set in a display
        face that has no arrow. Returns the x where the run ends."""
        for content, family in parts:
            self.text(x, y, content, size=size, fill=fill, family=family,
                      weight=weight)
            x += measure(content, size, family=family, weight=weight) + gap
        return x

    def halo_text(self, x, y, content, size=32, fill=palette.INK, *,
                  anchor="start", weight="400", halo=palette.PAPER,
                  halo_width=6.0, family=SANS) -> None:
        """Text with a paper-coloured outline behind it.

        The only way to keep a label legible over a dense plot when there are
        no greys to fade the background with. Drawn as a thick stroke of the
        same glyphs, then the fill on top.
        """
        common = (f'font-family="{family}" font-size="{size}" font-weight="{weight}" '
                  f'text-anchor="{anchor}" xml:space="preserve"')
        body = esc(content)
        self.add(f'<text x="{x}" y="{y}" {common} fill="none" stroke="{halo}" '
                 f'stroke-width="{halo_width}" stroke-linejoin="round">{body}</text>')
        self.add(f'<text x="{x}" y="{y}" {common} fill="{fill}">{body}</text>')

    def polyline(self, points, stroke, width=4.0, opacity=1.0) -> None:
        pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        self.add(f'<polyline points="{pts}" fill="none" stroke="{stroke}" '
                 f'stroke-width="{width}" stroke-linecap="round" '
                 f'stroke-linejoin="round" opacity="{opacity}"/>')

    # -- output -----------------------------------------------------------

    def svg(self) -> str:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" '
            f'height="{self.height}" viewBox="0 0 {self.width} {self.height}">'
            f'<rect width="{self.width}" height="{self.height}" fill="{self.background}"/>'
            + "".join(self.parts)
            + "</svg>"
        )

    def rasterise(self) -> Image.Image:
        import cairosvg
        png = cairosvg.svg2png(
            bytestring=self.svg().encode("utf-8"),
            output_width=self.width,
            output_height=self.height,
        )
        return Image.open(io.BytesIO(png)).convert("RGB")


def _atomic_write(path: Path, data: bytes) -> None:
    """Write via a temp file and rename.

    The web server reads these while the renderer writes them, so a poll can
    otherwise catch a half-written PNG. Once the device server exists the same
    race hands the frame a truncated .bin, which it drops on the hash check —
    a wake that fails silently and is near-impossible to diagnose from the
    other end. os.replace is atomic within a filesystem.
    """
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def render(canvas: Canvas, out_dir: Path, name: str, *, dither: bool = False,
           keep_svg: bool = False) -> dict[str, Path]:
    """Rasterise, quantise, pack, and write everything to out_dir.

    Produces the .bin the frame consumes, plus a PNG showing what the panel
    will actually look like — same six inks, so it is a true preview rather
    than an idealised one.

    Skips writing entirely when the packed bytes are unchanged. That matters
    well beyond saving a little disk I/O: the firmware compares image_hash and
    only blits when it differs, so an untouched .bin means the frame wakes for
    ~5 seconds instead of spending ~15 seconds driving the panel. On a poster
    that only changes every quarter of an hour, most wakes should cost nothing.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}

    indexed = palette.quantise(canvas.rasterise(), dither=dither)
    packed = palette.pack(indexed)
    palette.verify(packed)

    binary = out_dir / f"{name}.bin"
    preview = out_dir / f"{name}.png"
    written["bin"], written["png"] = binary, preview

    # Both files must be present to skip. Checking only the .bin meant a
    # deleted or never-written PNG was never regenerated, because the packed
    # bytes matched and the whole write was short-circuited.
    if (binary.exists() and preview.exists()
            and binary.stat().st_size == len(packed)
            and hashlib.sha256(binary.read_bytes()).digest()
            == hashlib.sha256(packed).digest()):
        written["unchanged"] = True
        return written

    if keep_svg:
        svg = out_dir / f"{name}.svg"
        _atomic_write(svg, canvas.svg().encode("utf-8"))
        written["svg"] = svg

    buf = io.BytesIO()
    palette.to_preview(indexed).save(buf, format="PNG")
    _atomic_write(preview, buf.getvalue())
    # Keep the outgoing image one generation longer. A frame that was told
    # a hash seconds before this write must still be able to download it —
    # without this, roughly one wake in thirty raced the renderer, 404'd,
    # and cost a silent backoff cycle.
    if binary.exists():
        os.replace(binary, binary.with_suffix(".bin.prev"))
    _atomic_write(binary, packed)
    return written
