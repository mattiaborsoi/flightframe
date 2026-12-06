"""Which poster the frame is currently showing.

Deliberately a single stored choice rather than a rotation.

A tracked flight overrides the choice entirely and reverts when it expires,
which is why `effective()` exists and callers should use it rather than
reading `current()` directly.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .render import BY_NAME, NAMES

DEFAULT = "next"
FLIGHT = "flight"

# How the posters are drawn. "classic" is what every frame has shown so
# far; "swiss" is the Dec 2026 redesign. A frame gets the new one only when
# it is asked for by name, so a frame nobody has touched never changes.
STYLES = ("classic", "swiss")


class Selection:
    def __init__(self, data_dir: Path):
        self.path = data_dir / "display.json"

    def _stored(self) -> dict:
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return stored if isinstance(stored, dict) else {}

    def _store(self, stored: dict) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(stored), encoding="utf-8")
        os.replace(tmp, self.path)

    def current(self) -> str:
        """The design the owner chose, ignoring any tracked flight."""
        name = self._stored().get("design")
        return name if name in BY_NAME and name != FLIGHT else DEFAULT

    def style(self) -> str:
        """Which drawing of the posters this frame gets."""
        style = self._stored().get("style")
        return style if style in STYLES else STYLES[0]

    def set_style(self, style: str) -> tuple[bool, str]:
        style = (style or "").strip().lower()
        if style not in STYLES:
            return False, f"Unknown style. Choose one of: {', '.join(STYLES)}."
        self._store({**self._stored(), "style": style})
        return True, f"Posters set to {style}."

    def set(self, name: str) -> tuple[bool, str]:
        name = (name or "").strip().lower()
        if name == FLIGHT:
            return False, "Use the flight tracker to show a flight."
        if name not in BY_NAME:
            return False, f"Unknown design. Choose one of: {', '.join(self.selectable())}."
        self._store({**self._stored(), "design": name})
        return True, f"Frame set to {BY_NAME[name].title}."

    @staticmethod
    def selectable() -> list[str]:
        """Everything a person can choose. `flight` appears on its own terms."""
        return [n for n in NAMES if n != FLIGHT]

    def effective(self, tracking_active: bool) -> str:
        """What the frame should actually show right now."""
        return FLIGHT if tracking_active else self.current()
