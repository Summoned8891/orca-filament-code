"""Zero-dependency vector stroke font engine for 3D-printable engraving.

Provides two built-in font styles:
- ``stencil``: bridged characters (A, B, D, O, P, Q, R, 0, 4, 6, 8, 9, #)
  so negative engraving on the first layer never produces detached floating
  islands that could peel off the build plate.
- ``block``: solid sans-serif glyphs ideal for top surfaces and side walls.

Community contributors can register additional fonts via :func:`register_font`.
"""

from __future__ import annotations

import logging
import math
import unicodedata
from collections.abc import Sequence

logger = logging.getLogger("filament_code_stamp")

GLYPH_ASPECT: float = 0.65  # width / height ratio of a single character cell
Segment2D = tuple[tuple[float, float], tuple[float, float]]

# Exceptions that Unicode NFKD decomposition does not map to ASCII base letters
_SPECIAL_TRANSLITERATION: dict[str, str] = {
    "Ł": "L",
    "Ø": "O",
    "Đ": "D",
    "Ð": "D",
    "Þ": "TH",
    "Æ": "AE",
    "Œ": "OE",
    "ß": "S",
}

_COMMON_GLYPHS: dict[str, list[Segment2D]] = {
    "C": [
        ((0.92, 0.86), (0.72, 1.0)),
        ((0.72, 1.0), (0.28, 1.0)),
        ((0.28, 1.0), (0.08, 0.84)),
        ((0.08, 0.84), (0.08, 0.16)),
        ((0.08, 0.16), (0.28, 0.0)),
        ((0.28, 0.0), (0.72, 0.0)),
        ((0.72, 0.0), (0.92, 0.14)),
    ],
    "E": [
        ((0.12, 0.0), (0.12, 1.0)),
        ((0.12, 1.0), (0.92, 1.0)),
        ((0.12, 0.50), (0.78, 0.50)),
        ((0.12, 0.0), (0.92, 0.0)),
    ],
    "F": [
        ((0.12, 0.0), (0.12, 1.0)),
        ((0.12, 1.0), (0.92, 1.0)),
        ((0.12, 0.52), (0.78, 0.52)),
    ],
    "G": [
        ((0.92, 0.86), (0.72, 1.0)),
        ((0.72, 1.0), (0.28, 1.0)),
        ((0.28, 1.0), (0.08, 0.84)),
        ((0.08, 0.84), (0.08, 0.16)),
        ((0.08, 0.16), (0.28, 0.0)),
        ((0.28, 0.0), (0.76, 0.0)),
        ((0.76, 0.0), (0.92, 0.14)),
        ((0.92, 0.14), (0.92, 0.48)),
        ((0.92, 0.48), (0.52, 0.48)),
    ],
    "H": [
        ((0.10, 0.0), (0.10, 1.0)),
        ((0.90, 0.0), (0.90, 1.0)),
        ((0.10, 0.50), (0.90, 0.50)),
    ],
    "I": [
        ((0.50, 0.0), (0.50, 1.0)),
        ((0.22, 1.0), (0.78, 1.0)),
        ((0.22, 0.0), (0.78, 0.0)),
    ],
    "J": [
        ((0.82, 1.0), (0.82, 0.18)),
        ((0.82, 0.18), (0.64, 0.0)),
        ((0.64, 0.0), (0.30, 0.0)),
        ((0.30, 0.0), (0.12, 0.18)),
    ],
    "K": [
        ((0.12, 0.0), (0.12, 1.0)),
        ((0.88, 1.0), (0.16, 0.48)),
        ((0.36, 0.62), (0.90, 0.0)),
    ],
    "L": [
        ((0.12, 1.0), (0.12, 0.0)),
        ((0.12, 0.0), (0.92, 0.0)),
    ],
    "M": [
        ((0.06, 0.0), (0.06, 1.0)),
        ((0.06, 1.0), (0.50, 0.36)),
        ((0.50, 0.36), (0.94, 1.0)),
        ((0.94, 1.0), (0.94, 0.0)),
    ],
    "N": [
        ((0.10, 0.0), (0.10, 1.0)),
        ((0.10, 1.0), (0.90, 0.0)),
        ((0.90, 0.0), (0.90, 1.0)),
    ],
    "S": [
        ((0.90, 0.86), (0.72, 1.0)),
        ((0.72, 1.0), (0.28, 1.0)),
        ((0.28, 1.0), (0.10, 0.84)),
        ((0.10, 0.84), (0.10, 0.64)),
        ((0.10, 0.64), (0.26, 0.52)),
        ((0.26, 0.52), (0.74, 0.48)),
        ((0.74, 0.48), (0.90, 0.36)),
        ((0.90, 0.36), (0.90, 0.16)),
        ((0.90, 0.16), (0.72, 0.0)),
        ((0.72, 0.0), (0.26, 0.0)),
        ((0.26, 0.0), (0.08, 0.14)),
    ],
    "T": [
        ((0.06, 1.0), (0.94, 1.0)),
        ((0.50, 1.0), (0.50, 0.0)),
    ],
    "U": [
        ((0.10, 1.0), (0.10, 0.18)),
        ((0.10, 0.18), (0.28, 0.0)),
        ((0.28, 0.0), (0.72, 0.0)),
        ((0.72, 0.0), (0.90, 0.18)),
        ((0.90, 0.18), (0.90, 1.0)),
    ],
    "V": [
        ((0.08, 1.0), (0.50, 0.0)),
        ((0.50, 0.0), (0.92, 1.0)),
    ],
    "W": [
        ((0.04, 1.0), (0.24, 0.0)),
        ((0.24, 0.0), (0.50, 0.58)),
        ((0.50, 0.58), (0.76, 0.0)),
        ((0.76, 0.0), (0.96, 1.0)),
    ],
    "X": [
        ((0.10, 1.0), (0.90, 0.0)),
        ((0.10, 0.0), (0.90, 1.0)),
    ],
    "Y": [
        ((0.08, 1.0), (0.50, 0.50)),
        ((0.92, 1.0), (0.50, 0.50)),
        ((0.50, 0.50), (0.50, 0.0)),
    ],
    "Z": [
        ((0.10, 1.0), (0.90, 1.0)),
        ((0.90, 1.0), (0.10, 0.0)),
        ((0.10, 0.0), (0.90, 0.0)),
    ],
    "1": [
        ((0.26, 0.78), (0.52, 1.0)),
        ((0.52, 1.0), (0.52, 0.0)),
        ((0.22, 0.0), (0.82, 0.0)),
    ],
    "2": [
        ((0.10, 0.80), (0.28, 1.0)),
        ((0.28, 1.0), (0.74, 1.0)),
        ((0.74, 1.0), (0.90, 0.82)),
        ((0.90, 0.82), (0.90, 0.62)),
        ((0.90, 0.62), (0.10, 0.0)),
        ((0.10, 0.0), (0.92, 0.0)),
    ],
    "3": [
        ((0.10, 0.84), (0.28, 1.0)),
        ((0.28, 1.0), (0.74, 1.0)),
        ((0.74, 1.0), (0.90, 0.84)),
        ((0.90, 0.84), (0.90, 0.64)),
        ((0.90, 0.64), (0.70, 0.52)),
        ((0.36, 0.52), (0.70, 0.52)),
        ((0.70, 0.52), (0.90, 0.38)),
        ((0.90, 0.38), (0.90, 0.16)),
        ((0.90, 0.16), (0.72, 0.0)),
        ((0.72, 0.0), (0.26, 0.0)),
        ((0.26, 0.0), (0.10, 0.16)),
    ],
    "5": [
        ((0.88, 1.0), (0.14, 1.0)),
        ((0.14, 1.0), (0.14, 0.54)),
        ((0.14, 0.54), (0.72, 0.54)),
        ((0.72, 0.54), (0.90, 0.38)),
        ((0.90, 0.38), (0.90, 0.16)),
        ((0.90, 0.16), (0.72, 0.0)),
        ((0.72, 0.0), (0.26, 0.0)),
        ((0.26, 0.0), (0.10, 0.14)),
    ],
    "7": [
        ((0.10, 1.0), (0.90, 1.0)),
        ((0.90, 1.0), (0.34, 0.0)),
    ],
    "-": [((0.18, 0.50), (0.82, 0.50))],
    "_": [((0.08, 0.05), (0.92, 0.05))],
    ".": [((0.46, 0.05), (0.54, 0.05))],
    "/": [((0.16, 0.0), (0.84, 1.0))],
    "+": [
        ((0.16, 0.50), (0.84, 0.50)),
        ((0.50, 0.16), (0.50, 0.84)),
    ],
    ":": [
        ((0.46, 0.25), (0.54, 0.25)),
        ((0.46, 0.72), (0.54, 0.72)),
    ],
    " ": [],
}

# Stencil overrides: every enclosed loop (including '#') has bridges to eliminate floating islands.
_STENCIL_OVERRIDES: dict[str, list[Segment2D]] = {
    "A": [
        ((0.06, 0.0), (0.46, 1.0)),
        ((0.54, 1.0), (0.94, 0.0)),
        ((0.36, 0.32), (0.64, 0.32)),
    ],
    "B": [
        ((0.10, 0.0), (0.10, 1.0)),
        ((0.36, 1.0), (0.72, 1.0)),
        ((0.72, 1.0), (0.88, 0.84)),
        ((0.88, 0.84), (0.88, 0.64)),
        ((0.88, 0.64), (0.70, 0.52)),
        ((0.36, 0.52), (0.70, 0.52)),
        ((0.70, 0.52), (0.90, 0.38)),
        ((0.90, 0.38), (0.90, 0.16)),
        ((0.90, 0.16), (0.72, 0.0)),
        ((0.72, 0.0), (0.36, 0.0)),
    ],
    "D": [
        ((0.10, 0.0), (0.10, 1.0)),
        ((0.36, 1.0), (0.66, 1.0)),
        ((0.66, 1.0), (0.90, 0.76)),
        ((0.90, 0.76), (0.90, 0.24)),
        ((0.90, 0.24), (0.66, 0.0)),
        ((0.66, 0.0), (0.36, 0.0)),
    ],
    "O": [
        ((0.36, 1.0), (0.22, 1.0)),
        ((0.22, 1.0), (0.08, 0.82)),
        ((0.08, 0.82), (0.08, 0.18)),
        ((0.08, 0.18), (0.22, 0.0)),
        ((0.22, 0.0), (0.36, 0.0)),
        ((0.64, 1.0), (0.78, 1.0)),
        ((0.78, 1.0), (0.92, 0.82)),
        ((0.92, 0.82), (0.92, 0.18)),
        ((0.92, 0.18), (0.78, 0.0)),
        ((0.78, 0.0), (0.64, 0.0)),
    ],
    "P": [
        ((0.10, 0.0), (0.10, 1.0)),
        ((0.36, 1.0), (0.72, 1.0)),
        ((0.72, 1.0), (0.90, 0.84)),
        ((0.90, 0.84), (0.90, 0.62)),
        ((0.90, 0.62), (0.72, 0.46)),
        ((0.72, 0.46), (0.36, 0.46)),
    ],
    "Q": [
        ((0.36, 1.0), (0.22, 1.0)),
        ((0.22, 1.0), (0.08, 0.82)),
        ((0.08, 0.82), (0.08, 0.18)),
        ((0.08, 0.18), (0.22, 0.0)),
        ((0.22, 0.0), (0.36, 0.0)),
        ((0.64, 1.0), (0.78, 1.0)),
        ((0.78, 1.0), (0.92, 0.82)),
        ((0.92, 0.82), (0.92, 0.18)),
        ((0.92, 0.18), (0.78, 0.0)),
        ((0.78, 0.0), (0.64, 0.0)),
        ((0.62, 0.24), (0.96, -0.06)),
    ],
    "R": [
        ((0.10, 0.0), (0.10, 1.0)),
        ((0.36, 1.0), (0.72, 1.0)),
        ((0.72, 1.0), (0.90, 0.84)),
        ((0.90, 0.84), (0.90, 0.62)),
        ((0.90, 0.62), (0.72, 0.46)),
        ((0.72, 0.46), (0.36, 0.46)),
        ((0.56, 0.46), (0.92, 0.0)),
    ],
    "0": [
        ((0.36, 1.0), (0.22, 1.0)),
        ((0.22, 1.0), (0.08, 0.82)),
        ((0.08, 0.82), (0.08, 0.18)),
        ((0.08, 0.18), (0.22, 0.0)),
        ((0.22, 0.0), (0.36, 0.0)),
        ((0.64, 1.0), (0.78, 1.0)),
        ((0.78, 1.0), (0.92, 0.82)),
        ((0.92, 0.82), (0.92, 0.18)),
        ((0.92, 0.18), (0.78, 0.0)),
        ((0.78, 0.0), (0.64, 0.0)),
    ],
    "4": [
        ((0.74, 0.0), (0.74, 1.0)),
        ((0.54, 0.96), (0.08, 0.34)),
        ((0.08, 0.34), (0.50, 0.34)),
        ((0.74, 0.34), (0.94, 0.34)),
    ],
    "6": [
        ((0.86, 0.88), (0.68, 1.0)),
        ((0.68, 1.0), (0.28, 1.0)),
        ((0.28, 1.0), (0.10, 0.80)),
        ((0.10, 0.80), (0.10, 0.18)),
        ((0.10, 0.18), (0.28, 0.0)),
        ((0.28, 0.0), (0.40, 0.0)),
        ((0.64, 0.0), (0.76, 0.0)),
        ((0.76, 0.0), (0.90, 0.16)),
        ((0.90, 0.16), (0.90, 0.42)),
        ((0.90, 0.42), (0.72, 0.56)),
        ((0.72, 0.56), (0.36, 0.56)),
    ],
    "8": [
        ((0.36, 1.0), (0.22, 1.0)),
        ((0.22, 1.0), (0.10, 0.86)),
        ((0.10, 0.86), (0.10, 0.64)),
        ((0.10, 0.64), (0.28, 0.52)),
        ((0.28, 0.52), (0.10, 0.38)),
        ((0.10, 0.38), (0.10, 0.16)),
        ((0.10, 0.16), (0.24, 0.0)),
        ((0.24, 0.0), (0.36, 0.0)),
        ((0.64, 1.0), (0.78, 1.0)),
        ((0.78, 1.0), (0.90, 0.86)),
        ((0.90, 0.86), (0.90, 0.64)),
        ((0.90, 0.64), (0.72, 0.52)),
        ((0.72, 0.52), (0.90, 0.38)),
        ((0.90, 0.38), (0.90, 0.16)),
        ((0.90, 0.16), (0.76, 0.0)),
        ((0.76, 0.0), (0.64, 0.0)),
    ],
    "9": [
        ((0.14, 0.12), (0.32, 0.0)),
        ((0.32, 0.0), (0.72, 0.0)),
        ((0.72, 0.0), (0.90, 0.20)),
        ((0.90, 0.20), (0.90, 0.82)),
        ((0.90, 0.82), (0.72, 1.0)),
        ((0.72, 1.0), (0.60, 1.0)),
        ((0.36, 1.0), (0.24, 1.0)),
        ((0.24, 1.0), (0.10, 0.84)),
        ((0.10, 0.84), (0.10, 0.58)),
        ((0.10, 0.58), (0.28, 0.44)),
        ((0.28, 0.44), (0.64, 0.44)),
    ],
    # Bridged '#' so the center square is never a detached floating island
    "#": [
        ((0.28, 0.0), (0.36, 1.0)),
        ((0.64, 0.0), (0.72, 1.0)),
        ((0.06, 0.34), (0.32, 0.34)),
        ((0.68, 0.34), (0.94, 0.34)),
        ((0.06, 0.66), (0.32, 0.66)),
        ((0.68, 0.66), (0.94, 0.66)),
    ],
}

_BLOCK_OVERRIDES: dict[str, list[Segment2D]] = {
    "A": [
        ((0.06, 0.0), (0.50, 1.0)),
        ((0.50, 1.0), (0.94, 0.0)),
        ((0.22, 0.32), (0.78, 0.32)),
    ],
    "B": [
        ((0.10, 0.0), (0.10, 1.0)),
        ((0.10, 1.0), (0.72, 1.0)),
        ((0.72, 1.0), (0.88, 0.84)),
        ((0.88, 0.84), (0.88, 0.64)),
        ((0.88, 0.64), (0.70, 0.52)),
        ((0.10, 0.52), (0.70, 0.52)),
        ((0.70, 0.52), (0.90, 0.38)),
        ((0.90, 0.38), (0.90, 0.16)),
        ((0.90, 0.16), (0.72, 0.0)),
        ((0.72, 0.0), (0.10, 0.0)),
    ],
    "D": [
        ((0.10, 0.0), (0.10, 1.0)),
        ((0.10, 1.0), (0.66, 1.0)),
        ((0.66, 1.0), (0.90, 0.76)),
        ((0.90, 0.76), (0.90, 0.24)),
        ((0.90, 0.24), (0.66, 0.0)),
        ((0.66, 0.0), (0.10, 0.0)),
    ],
    "O": [
        ((0.26, 1.0), (0.74, 1.0)),
        ((0.74, 1.0), (0.92, 0.82)),
        ((0.92, 0.82), (0.92, 0.18)),
        ((0.92, 0.18), (0.74, 0.0)),
        ((0.74, 0.0), (0.26, 0.0)),
        ((0.26, 0.0), (0.08, 0.18)),
        ((0.08, 0.18), (0.08, 0.82)),
        ((0.08, 0.82), (0.26, 1.0)),
    ],
    "P": [
        ((0.10, 0.0), (0.10, 1.0)),
        ((0.10, 1.0), (0.72, 1.0)),
        ((0.72, 1.0), (0.90, 0.84)),
        ((0.90, 0.84), (0.90, 0.62)),
        ((0.90, 0.62), (0.72, 0.46)),
        ((0.72, 0.46), (0.10, 0.46)),
    ],
    "Q": [
        ((0.26, 1.0), (0.74, 1.0)),
        ((0.74, 1.0), (0.92, 0.82)),
        ((0.92, 0.82), (0.92, 0.18)),
        ((0.92, 0.18), (0.74, 0.0)),
        ((0.74, 0.0), (0.26, 0.0)),
        ((0.26, 0.0), (0.08, 0.18)),
        ((0.08, 0.18), (0.08, 0.82)),
        ((0.08, 0.82), (0.26, 1.0)),
        ((0.60, 0.26), (0.96, -0.06)),
    ],
    "R": [
        ((0.10, 0.0), (0.10, 1.0)),
        ((0.10, 1.0), (0.72, 1.0)),
        ((0.72, 1.0), (0.90, 0.84)),
        ((0.90, 0.84), (0.90, 0.62)),
        ((0.90, 0.62), (0.72, 0.46)),
        ((0.72, 0.46), (0.10, 0.46)),
        ((0.54, 0.46), (0.92, 0.0)),
    ],
    "0": [
        ((0.26, 1.0), (0.74, 1.0)),
        ((0.74, 1.0), (0.92, 0.82)),
        ((0.92, 0.82), (0.92, 0.18)),
        ((0.92, 0.18), (0.74, 0.0)),
        ((0.74, 0.0), (0.26, 0.0)),
        ((0.26, 0.0), (0.08, 0.18)),
        ((0.08, 0.18), (0.08, 0.82)),
        ((0.08, 0.82), (0.26, 1.0)),
        ((0.20, 0.20), (0.80, 0.80)),
    ],
    "4": [
        ((0.74, 0.0), (0.74, 1.0)),
        ((0.74, 1.0), (0.08, 0.34)),
        ((0.08, 0.34), (0.94, 0.34)),
    ],
    "6": [
        ((0.86, 0.88), (0.68, 1.0)),
        ((0.68, 1.0), (0.28, 1.0)),
        ((0.28, 1.0), (0.10, 0.80)),
        ((0.10, 0.80), (0.10, 0.18)),
        ((0.10, 0.18), (0.28, 0.0)),
        ((0.28, 0.0), (0.74, 0.0)),
        ((0.74, 0.0), (0.90, 0.16)),
        ((0.90, 0.16), (0.90, 0.42)),
        ((0.90, 0.42), (0.72, 0.56)),
        ((0.72, 0.56), (0.10, 0.56)),
    ],
    "8": [
        ((0.24, 1.0), (0.76, 1.0)),
        ((0.76, 1.0), (0.90, 0.86)),
        ((0.90, 0.86), (0.90, 0.64)),
        ((0.90, 0.64), (0.72, 0.52)),
        ((0.72, 0.52), (0.28, 0.52)),
        ((0.28, 0.52), (0.10, 0.64)),
        ((0.10, 0.64), (0.10, 0.86)),
        ((0.10, 0.86), (0.24, 1.0)),
        ((0.28, 0.52), (0.10, 0.38)),
        ((0.10, 0.38), (0.10, 0.16)),
        ((0.10, 0.16), (0.24, 0.0)),
        ((0.24, 0.0), (0.76, 0.0)),
        ((0.76, 0.0), (0.90, 0.16)),
        ((0.90, 0.16), (0.90, 0.38)),
        ((0.90, 0.38), (0.72, 0.52)),
    ],
    "9": [
        ((0.14, 0.12), (0.32, 0.0)),
        ((0.32, 0.0), (0.72, 0.0)),
        ((0.72, 0.0), (0.90, 0.20)),
        ((0.90, 0.20), (0.90, 0.82)),
        ((0.90, 0.82), (0.72, 1.0)),
        ((0.72, 1.0), (0.26, 1.0)),
        ((0.26, 1.0), (0.10, 0.84)),
        ((0.10, 0.84), (0.10, 0.58)),
        ((0.10, 0.58), (0.28, 0.44)),
        ((0.28, 0.44), (0.90, 0.44)),
    ],
    "#": [
        ((0.28, 0.0), (0.36, 1.0)),
        ((0.64, 0.0), (0.72, 1.0)),
        ((0.08, 0.34), (0.92, 0.34)),
        ((0.08, 0.66), (0.92, 0.66)),
    ],
}

FONT_LABELS: dict[str, str] = {
    "stencil": "Stencil (bridged — no detached islands on 1st layer)",
    "block": "Block Sans (solid — best for top/side walls)",
}

FONT_GLYPHS: dict[str, dict[str, list[Segment2D]]] = {
    "stencil": {**_COMMON_GLYPHS, **_STENCIL_OVERRIDES},
    "block": {**_COMMON_GLYPHS, **_BLOCK_OVERRIDES},
}


def register_font(name: str, label: str, glyphs: dict[str, list[Segment2D]]) -> None:
    """Register a custom stroke font style so it automatically appears in Config UI."""
    key = name.strip().lower()
    FONT_GLYPHS[key] = {**_COMMON_GLYPHS, **glyphs}
    FONT_LABELS[key] = label


def transliterate_text(text: str) -> str:
    """Normalize text to uppercase ASCII characters via Unicode NFKD + special-letter map."""
    out: list[str] = []
    for ch in text.strip().upper():
        if ch in _SPECIAL_TRANSLITERATION:
            out.append(_SPECIAL_TRANSLITERATION[ch])
            continue
        decomposed = unicodedata.normalize("NFKD", ch)
        ascii_only = "".join(c for c in decomposed if not unicodedata.combining(c))
        out.append(ascii_only or ch)
    return "".join(out)


def estimate_stamp_box_size(
    text: str,
    char_height_mm: float,
    *,
    letter_spacing: float = 0.38,
    margin_pct: float = 12.0,
) -> tuple[float, float]:
    """Return ideal ``(width_mm, height_mm)`` for a stamp box holding ``text`` at ``char_height_mm``."""
    cleaned = transliterate_text(text)
    count = max(1, len(cleaned))
    total_norm_w = count * GLYPH_ASPECT + max(0, count - 1) * (GLYPH_ASPECT * letter_spacing)
    margin_factor = max(0.05, min(0.35, margin_pct / 100.0))
    scale = 1.0 / (1.0 - 2.0 * margin_factor)
    return ((total_norm_w * char_height_mm) * scale, char_height_mm * scale)


def layout_text_segments(
    text: str,
    box_width: float,
    box_height: float,
    *,
    font_style: str = "stencil",
    margin_pct: float = 12.0,
    letter_spacing: float = 0.38,
    stroke_ratio: float = 0.15,
    min_stroke_mm: float = 0.45,
    mirror_x: bool = False,
) -> tuple[list[Segment2D], float]:
    """Layout text strokes centered inside ``[-box_width/2, box_width/2] x [-box_height/2, box_height/2]``."""
    cleaned = transliterate_text(text)
    if not cleaned or box_width <= 0.1 or box_height <= 0.1:
        return ([], 0.0)

    glyphs = FONT_GLYPHS.get(font_style, FONT_GLYPHS["stencil"])
    margin_factor = max(0.0, min(0.45, margin_pct / 100.0))
    usable_w = box_width * (1.0 - 2.0 * margin_factor)
    usable_h = box_height * (1.0 - 2.0 * margin_factor)
    if usable_w <= 0.1 or usable_h <= 0.1:
        return ([], 0.0)

    count = len(cleaned)
    total_norm_w = count * GLYPH_ASPECT + max(0, count - 1) * (GLYPH_ASPECT * letter_spacing)
    char_h = min(usable_h, usable_w / max(total_norm_w, 1e-6))
    stroke_w = max(min_stroke_mm, char_h * stroke_ratio)

    # Reserve space for stroke thickness so capsules stay strictly inside the padded box
    effective_h = max(0.2, char_h - stroke_w)
    effective_total_w = total_norm_w * effective_h
    if effective_total_w + stroke_w > usable_w:
        scale_down = max(0.1, (usable_w - stroke_w) / max(effective_total_w, 1e-6))
        effective_h *= scale_down
        effective_total_w = total_norm_w * effective_h

    char_w = effective_h * GLYPH_ASPECT
    advance = char_w * (1.0 + letter_spacing)
    start_x = -0.5 * effective_total_w
    start_y = -0.5 * effective_h

    segments: list[Segment2D] = []
    for idx, ch in enumerate(cleaned):
        glyph_segs = glyphs.get(ch)
        if glyph_segs is None:
            logger.warning("Filament Code Stamp: unsupported character %r replaced with '-'.", ch)
            glyph_segs = glyphs.get("-", [])
        ox = start_x + idx * advance
        for (x0, y0), (x1, y1) in glyph_segs:
            px0 = ox + x0 * char_w
            py0 = start_y + y0 * effective_h
            px1 = ox + x1 * char_w
            py1 = start_y + y1 * effective_h
            if mirror_x:
                px0, px1 = -px0, -px1
            segments.append(((px0, py0), (px1, py1)))

    return (segments, stroke_w)


def build_frame_segments(
    box_width: float,
    box_height: float,
    inset_mm: float = 0.6,
) -> list[Segment2D]:
    """Build 4 border segments for an optional engraved frame around the stamp."""
    hw = max(0.5, 0.5 * box_width - inset_mm)
    hh = max(0.5, 0.5 * box_height - inset_mm)
    return [
        ((-hw, -hh), (hw, -hh)),
        ((hw, -hh), (hw, hh)),
        ((hw, hh), (-hw, hh)),
        ((-hw, hh), (-hw, -hh)),
    ]


def segment_to_capsule_polygon(
    p0: tuple[float, float],
    p1: tuple[float, float],
    width: float,
    cap_steps: int = 4,
) -> list[tuple[float, float]]:
    """Expand a 2D line segment into a CCW rounded-cap polygon of thickness ``width``."""
    r = max(0.05, width * 0.5)
    dx = p1[0] - p0[0]
    dy = p1[1] - p0[1]
    length = math.hypot(dx, dy)
    pts: list[tuple[float, float]] = []

    if length < 1e-6:
        steps = max(8, cap_steps * 2)
        for i in range(steps):
            ang = 2.0 * math.pi * i / steps
            pts.append((p0[0] + r * math.cos(ang), p0[1] + r * math.sin(ang)))
        return pts

    base_angle = math.atan2(dy, dx)
    for i in range(cap_steps + 1):
        ang = base_angle - math.pi * 0.5 + math.pi * (i / cap_steps)
        pts.append((p1[0] + r * math.cos(ang), p1[1] + r * math.sin(ang)))
    for i in range(cap_steps + 1):
        ang = base_angle + math.pi * 0.5 + math.pi * (i / cap_steps)
        pts.append((p0[0] + r * math.cos(ang), p0[1] + r * math.sin(ang)))
    return pts


def slice_segments_at_y(
    segments: Sequence[Segment2D], stroke_width: float, y: float
) -> list[tuple[float, float]]:
    """Intersect thickened 2D stroke segments with horizontal line ``Y = y`` (side walls)."""
    r = max(0.05, stroke_width * 0.5)
    raw_intervals: list[tuple[float, float]] = []

    for (x0, y0), (x1, y1) in segments:
        if y < min(y0, y1) - r or y > max(y0, y1) + r:
            continue
        dy = y1 - y0
        dx = x1 - x0
        if abs(dy) < 1e-6:
            raw_intervals.append((min(x0, x1) - r, max(x0, x1) + r))
        else:
            t_lo = max(0.0, min(1.0, (y - r - y0) / dy))
            t_hi = max(0.0, min(1.0, (y + r - y0) / dy))
            xa = x0 + dx * t_lo
            xb = x0 + dx * t_hi
            length = math.hypot(dx, dy)
            half_x = min(r * (length / max(abs(dy), 1e-6)), r * 1.6)
            raw_intervals.append((min(xa, xb) - half_x, max(xa, xb) + half_x))

    if not raw_intervals:
        return []
    raw_intervals.sort()
    merged: list[tuple[float, float]] = [raw_intervals[0]]
    for lo, hi in raw_intervals[1:]:
        prev_lo, prev_hi = merged[-1]
        if lo <= prev_hi + 1e-4:
            merged[-1] = (prev_lo, max(prev_hi, hi))
        else:
            merged.append((lo, hi))
    return merged
