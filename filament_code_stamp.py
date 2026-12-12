# /// script
# requires-python = ">=3.11"
#
# [tool.orcaslicer.plugin]
# name = "Filament Code Stamp"
# version = "0.4.0"
# description = "Automatically engraves filament identification codes (from Filament Notes, e.g. FCode=\"SPEHS\") onto the first layer with contrasting nozzle direction — zero per-model setup required."
# author = "3Desky"
# license = "MIT"
# homepage = "https://github.com/Summoned8891/orca-filament-code"
# ///
"""OrcaSlicer plugin: Filament Code Stamp (v0.3.0).

Automatically engraves a filament identification code (read from the active
filament's ``filament_notes``, e.g. ``FCode="SPEHS"``) into sliced layers.

Two complementary workflows:
1. **Zero-click Auto-Stamp (default):** Every object without an explicit
   ``FCODE`` modifier automatically gets a clean, legible bottom-layer stamp
   placed inside the largest flat area on layer 0, complete with a contrasting
   first-layer infill direction (via ``Surface.bridge_angle`` at
   ``Step.posPrepareInfill``). Skip individual objects with ``#nofcode`` in
   the object name or an ``FCODE:off`` modifier.
2. **Manual Modifier override:** Attach a Modifier named ``FCODE`` (or
   ``FCODE:bottom``, ``FCODE:top``, ``FCODE:side``, ``FCODE:bottom:TEXT``) to
   pin an exact location, size, rotation, or top/side wall placement. Saved
   natively inside ``.3mf`` project files.
"""

from __future__ import annotations

import json
import logging
import math
import re
from dataclasses import dataclass
from typing import Any, Sequence

try:
    import orca  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - allows offline unit testing outside OrcaSlicer
    orca = None  # type: ignore[assignment]

logger = logging.getLogger("filament_code_stamp")

PLUGIN_VERSION = "0.4.0"

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "auto_stamp": "bottom",  # "bottom" | "off"
    "char_height_mm": 5.0,  # target character height for Auto-Stamp (mm)
    "min_char_height_mm": 3.5,  # minimum height before Auto-Stamp skips tiny parts
    "notes_key": "FCode",
    "modifier_prefix": "FCODE",
    "quick_primitive": "none",  # "none" | "torus" | "disc" | "cone" | "text"
    "font_style": "stencil",  # "stencil" | "block"
    "stroke_ratio": 0.15,  # fraction of character height
    "min_stroke_mm": 0.45,  # minimum groove width in mm (keeps 0.4mm nozzle legible)
    "depth_mode": "layers",  # "layers" | "mm"
    "depth_layers": 1,
    "depth_mm": 0.25,
    "contrast_infill": True,  # auto-rotate first-layer infill inside stamp rectangle
    "contrast_angle_deg": 0.0,  # infill angle (degrees, relative to stamp X axis)
    "frame_enabled": False,  # optional engraved border groove around the text
    "placement_mode": "auto",  # "auto" | "bottom" | "top" | "side"
    "margin_pct": 12.0,  # inner padding inside modifier bounds (%)
    "letter_spacing": 0.38,  # fraction of glyph width (0.65 * char_height)
    "mirror_bottom": True,
    "missing_code_behavior": "skip",  # "skip" | "fallback"
    "fallback_text": "NO_CODE",
}

# Diacritic transliteration map so Polish / European characters never silently turn into '-'
_TRANSLITERATION_MAP: dict[str, str] = {
    "Ą": "A", "Ć": "C", "Ę": "E", "Ł": "L", "Ń": "N", "Ó": "O", "Ś": "S", "Ź": "Z", "Ż": "Z",
    "Ä": "A", "Ö": "O", "Ü": "U", "ß": "S", "É": "E", "È": "E", "Ê": "E", "Á": "A", "À": "A",
    "Č": "C", "Ď": "D", "Ě": "E", "Ň": "N", "Ř": "R", "Š": "S", "Ť": "T", "Ů": "U", "Ž": "Z",
}

# ---------------------------------------------------------------------------
# Vector Stroke Font Engine (zero external dependencies)
# ---------------------------------------------------------------------------

Segment2D = tuple[tuple[float, float], tuple[float, float]]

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
    "#": [
        ((0.28, 0.0), (0.36, 1.0)),
        ((0.64, 0.0), (0.72, 1.0)),
        ((0.08, 0.34), (0.92, 0.34)),
        ((0.08, 0.66), (0.92, 0.66)),
    ],
    ":": [
        ((0.46, 0.25), (0.54, 0.25)),
        ((0.46, 0.72), (0.54, 0.72)),
    ],
    " ": [],
}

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
}

FONT_GLYPHS: dict[str, dict[str, list[Segment2D]]] = {
    "stencil": {**_COMMON_GLYPHS, **_STENCIL_OVERRIDES},
    "block": {**_COMMON_GLYPHS, **_BLOCK_OVERRIDES},
}


# ---------------------------------------------------------------------------
# Pure Python Helpers (fully unit-testable outside OrcaSlicer)
# ---------------------------------------------------------------------------


def merge_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Merge stored capability config with defaults and clamp numeric bounds."""
    cfg = dict(DEFAULT_CONFIG)
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in cfg and value is not None:
                cfg[key] = value
    cfg["enabled"] = bool(cfg["enabled"])
    cfg["auto_stamp"] = "off" if str(cfg["auto_stamp"]).lower() == "off" else "bottom"
    cfg["char_height_mm"] = max(2.5, min(30.0, float(cfg["char_height_mm"])))
    cfg["min_char_height_mm"] = max(2.0, min(cfg["char_height_mm"], float(cfg["min_char_height_mm"])))
    cfg["notes_key"] = str(cfg["notes_key"]).strip() or "FCode"
    cfg["modifier_prefix"] = str(cfg["modifier_prefix"]).strip() or "FCODE"
    qp = str(cfg["quick_primitive"]).lower()
    cfg["quick_primitive"] = qp if qp in {"none", "torus", "disc", "cone", "text"} else "none"
    cfg["font_style"] = (
        str(cfg["font_style"]).lower()
        if str(cfg["font_style"]).lower() in FONT_GLYPHS
        else "stencil"
    )
    cfg["stroke_ratio"] = max(0.08, min(0.35, float(cfg["stroke_ratio"])))
    cfg["min_stroke_mm"] = max(0.20, min(2.0, float(cfg["min_stroke_mm"])))
    cfg["depth_mode"] = "mm" if str(cfg["depth_mode"]).lower() == "mm" else "layers"
    cfg["depth_layers"] = max(1, min(20, int(cfg["depth_layers"])))
    cfg["depth_mm"] = max(0.08, min(5.0, float(cfg["depth_mm"])))
    cfg["contrast_infill"] = bool(cfg["contrast_infill"])
    cfg["contrast_angle_deg"] = float(cfg["contrast_angle_deg"]) % 180.0
    cfg["frame_enabled"] = bool(cfg["frame_enabled"])
    mode = str(cfg["placement_mode"]).lower()
    cfg["placement_mode"] = mode if mode in {"auto", "bottom", "top", "side"} else "auto"
    cfg["margin_pct"] = max(0.0, min(40.0, float(cfg["margin_pct"])))
    cfg["letter_spacing"] = max(0.05, min(1.0, float(cfg["letter_spacing"])))
    cfg["mirror_bottom"] = bool(cfg["mirror_bottom"])
    cfg["missing_code_behavior"] = (
        "fallback" if str(cfg["missing_code_behavior"]).lower() == "fallback" else "skip"
    )
    cfg["fallback_text"] = str(cfg["fallback_text"]).strip()
    return cfg


def transliterate_text(text: str) -> str:
    """Normalize text to uppercase ASCII-safe characters supported by the vector font."""
    out: list[str] = []
    for ch in text.strip().upper():
        out.append(_TRANSLITERATION_MAP.get(ch, ch))
    return "".join(out)


def split_serialized_config_strings(raw: Any) -> list[str]:
    """Parse OrcaSlicer's serialized ConfigOptionStrings value into a list of strings."""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        return [str(item) for item in raw]
    text = str(raw)
    if not text:
        return []

    items: list[str] = []
    buf: list[str] = []
    in_quotes = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_quotes:
            if ch == "\\" and i + 1 < n:
                nxt = text[i + 1]
                if nxt == '"':
                    buf.append('"')
                elif nxt == "\\":
                    buf.append("\\")
                elif nxt == "n":
                    buf.append("\n")
                elif nxt == "r":
                    buf.append("\r")
                elif nxt == "t":
                    buf.append("\t")
                else:
                    buf.append(nxt)
                i += 2
                continue
            if ch == '"':
                in_quotes = False
                i += 1
                continue
            buf.append(ch)
            i += 1
        else:
            if ch == '"' and not buf:
                in_quotes = True
                i += 1
                continue
            if ch == ";":
                items.append("".join(buf))
                buf = []
                i += 1
                continue
            buf.append(ch)
            i += 1
    items.append("".join(buf))
    return items


def parse_filament_code(notes: str | None, key: str = "FCode") -> str | None:
    """Extract a filament code from OrcaSlicer filament_notes."""
    if not notes:
        return None
    normalized = str(notes).replace('\\"', '"').replace("\\n", "\n")
    escaped_key = re.escape(key.strip())
    quoted = re.search(
        rf'(?<![A-Za-z0-9_]){escaped_key}\s*[:=]\s*(["\'])(.*?)\1',
        normalized,
        flags=re.IGNORECASE,
    )
    if quoted:
        val = quoted.group(2).strip()
        return val or None
    unquoted = re.search(
        rf"(?<![A-Za-z0-9_]){escaped_key}\s*[:=]\s*([^\s;,\"'\\]+)",
        normalized,
        flags=re.IGNORECASE,
    )
    if unquoted:
        val = unquoted.group(1).strip()
        return val or None
    return None


_QUICK_PRIMITIVE_PATTERNS: dict[str, str] = {
    "torus": r"^generic[\s_\-]?torus(?:[\s_\-]?\d+)?$",
    "disc": r"^generic[\s_\-]?disc(?:[\s_\-]?\d+)?$",
    "cone": r"^generic[\s_\-]?cone(?:[\s_\-]?\d+)?$",
    "text": r"^(?:text[\s_\-]?shape|text)(?:[\s_\-]?\d+)?$",
}


def parse_modifier_tag(
    volume_name: str,
    prefix: str = "FCODE",
    quick_primitive: str = "none",
) -> tuple[bool, str | None, str | None]:
    """Check if a ModelVolume name matches the stamp modifier naming convention.

    Supported examples (case-insensitive):
    - ``FCODE`` / ``FCODE.stl`` -> ``(True, None, None)``
    - ``FCODE:off`` -> ``(True, "off", None)`` (suppresses Auto-Stamp on this object)
    - ``FCODE:bottom`` / ``FCODE:top`` / ``FCODE:side`` -> ``(True, mode, None)``
    - ``FCODE:bottom:CUSTOM`` -> ``(True, "bottom", "CUSTOM")``
    """
    name = (volume_name or "").strip()
    if not name:
        return (False, None, None)
    name = re.sub(r"\.(?:stl|3mf|obj|step|stp)$", "", name, flags=re.IGNORECASE)

    qp_pattern = _QUICK_PRIMITIVE_PATTERNS.get((quick_primitive or "none").lower())
    if qp_pattern and re.match(qp_pattern, name, flags=re.IGNORECASE):
        return (True, None, None)

    clean_prefix = re.escape(prefix.strip())
    match = re.match(
        rf"^{clean_prefix}(?:$|[\s_\-:]+(.*)$)",
        name,
        flags=re.IGNORECASE,
    )
    if not match:
        return (False, None, None)
    rest = (match.group(1) or "").strip()
    if not rest:
        return (True, None, None)
    tokens = [t.strip() for t in re.split(r"[:_\-\s]+", rest) if t.strip()]
    placement_override: str | None = None
    text_override: str | None = None
    if tokens and tokens[0].lower() in {"bottom", "top", "side", "auto", "off"}:
        placement_override = tokens[0].lower()
        if len(tokens) > 1 and placement_override != "off":
            text_override = " ".join(tokens[1:])
    return (True, placement_override, text_override)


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
    glyph_aspect = 0.65
    total_norm_w = count * glyph_aspect + max(0, count - 1) * (glyph_aspect * letter_spacing)
    margin_factor = max(0.05, min(0.35, margin_pct / 100.0))
    scale = 1.0 / (1.0 - 2.0 * margin_factor)
    w = (total_norm_w * char_height_mm) * scale
    h = char_height_mm * scale
    return (w, h)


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
    glyph_aspect = 0.65
    margin_factor = max(0.0, min(0.45, margin_pct / 100.0))
    usable_w = box_width * (1.0 - 2.0 * margin_factor)
    usable_h = box_height * (1.0 - 2.0 * margin_factor)
    if usable_w <= 0.1 or usable_h <= 0.1:
        return ([], 0.0)

    count = len(cleaned)
    total_norm_w = count * glyph_aspect + max(0, count - 1) * (glyph_aspect * letter_spacing)
    char_h = min(usable_h, usable_w / max(total_norm_w, 1e-6))
    stroke_w = max(min_stroke_mm, char_h * stroke_ratio)

    effective_h = max(0.2, char_h - stroke_w)
    effective_total_w = total_norm_w * effective_h
    if effective_total_w + stroke_w > usable_w:
        scale_down = max(0.1, (usable_w - stroke_w) / max(effective_total_w, 1e-6))
        effective_h *= scale_down
        effective_total_w = total_norm_w * effective_h

    char_w = effective_h * glyph_aspect
    advance = char_w * (1.0 + letter_spacing)
    start_x = -0.5 * effective_total_w
    start_y = -0.5 * effective_h

    segments: list[Segment2D] = []
    for idx, ch in enumerate(cleaned):
        glyph_segs = glyphs.get(ch)
        if glyph_segs is None:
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


# ---------------------------------------------------------------------------
# 3D Modifier Geometry & Auto-Stamp Placement (pure Python)
# ---------------------------------------------------------------------------


def _mat4_mul(a: Sequence[Sequence[float]], b: Sequence[Sequence[float]]) -> list[list[float]]:
    out = [[0.0] * 4 for _ in range(4)]
    for i in range(4):
        for j in range(4):
            out[i][j] = sum(float(a[i][k]) * float(b[k][j]) for k in range(4))
    return out


def _mat4_point(m: Sequence[Sequence[float]], p: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = p
    return (
        float(m[0][0]) * x + float(m[0][1]) * y + float(m[0][2]) * z + float(m[0][3]),
        float(m[1][0]) * x + float(m[1][1]) * y + float(m[1][2]) * z + float(m[1][3]),
        float(m[2][0]) * x + float(m[2][1]) * y + float(m[2][2]) * z + float(m[2][3]),
    )


def _mat4_vec(m: Sequence[Sequence[float]], v: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = v
    return (
        float(m[0][0]) * x + float(m[0][1]) * y + float(m[0][2]) * z,
        float(m[1][0]) * x + float(m[1][1]) * y + float(m[1][2]) * z,
        float(m[2][0]) * x + float(m[2][1]) * y + float(m[2][2]) * z,
    )


def compose_trs_matrix(
    offset: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rotation: tuple[float, float, float] = (0.0, 0.0, 0.0),
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
    mirror: tuple[float, float, float] = (1.0, 1.0, 1.0),
) -> list[list[float]]:
    """Build a 4x4 affine matrix matching libslic3r Geometry::Transformation (T * Rz * Ry * Rx * S)."""
    sx = float(scale[0]) * float(mirror[0])
    sy = float(scale[1]) * float(mirror[1])
    sz = float(scale[2]) * float(mirror[2])

    cx, sx_r = math.cos(float(rotation[0])), math.sin(float(rotation[0]))
    cy, sy_r = math.cos(float(rotation[1])), math.sin(float(rotation[1]))
    cz, sz_r = math.cos(float(rotation[2])), math.sin(float(rotation[2]))

    r00 = cz * cy
    r01 = cz * sy_r * sx_r - sz_r * cx
    r02 = cz * sy_r * cx + sz_r * sx_r
    r10 = sz_r * cy
    r11 = sz_r * sy_r * sx_r + cz * cx
    r12 = sz_r * sy_r * cx - cz * sx_r
    r20 = -sy_r
    r21 = cy * sx_r
    r22 = cy * cx

    return [
        [r00 * sx, r01 * sy, r02 * sz, float(offset[0])],
        [r10 * sx, r11 * sy, r12 * sz, float(offset[1])],
        [r20 * sx, r21 * sy, r22 * sz, float(offset[2])],
        [0.0, 0.0, 0.0, 1.0],
    ]


def compute_object_to_print_matrix(
    model_obj: Any,
    print_obj: Any,
    scale_inv: float,
) -> list[list[float]]:
    """Compute the ModelObject -> PrintObject 4x4 matrix without calling numpy-backed .trafo()."""
    if model_obj.instance_count() > 0:
        inst = model_obj.instance(0)
        lin_m = compose_trs_matrix(
            offset=(0.0, 0.0, 0.0),
            rotation=inst.rotation(),
            scale=inst.scaling_factor(),
            mirror=inst.mirror(),
        )
    else:
        lin_m = compose_trs_matrix()

    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    for vol in model_obj.volumes():
        if not vol.is_model_part():
            continue
        vm = compose_trs_matrix(
            offset=vol.offset(),
            rotation=vol.rotation(),
            scale=vol.scaling_factor(),
            mirror=vol.mirror(),
        )
        m_part = _mat4_mul(lin_m, vm)
        vbb = vol.bounding_box()
        for ix in (vbb.min[0], vbb.max[0]):
            for iy in (vbb.min[1], vbb.max[1]):
                for iz in (vbb.min[2], vbb.max[2]):
                    px, py, pz = _mat4_point(m_part, (ix, iy, iz))
                    xs.append(px)
                    ys.append(py)
                    zs.append(pz)

    if not xs:
        return lin_m

    pbb = print_obj.bounding_box()
    print_cx = 0.5 * (float(pbb[0]) + float(pbb[2])) / scale_inv
    print_cy = 0.5 * (float(pbb[1]) + float(pbb[3])) / scale_inv
    model_cx = 0.5 * (min(xs) + max(xs))
    model_cy = 0.5 * (min(ys) + max(ys))
    model_min_z = min(zs)

    lin_m[0][3] = print_cx - model_cx
    lin_m[1][3] = print_cy - model_cy
    lin_m[2][3] = -model_min_z
    return lin_m


@dataclass
class ModifierBox:
    """Oriented bounding box of a stamp area in PrintObject coordinates (mm)."""

    name: str
    center: tuple[float, float, float]
    axis_u: tuple[float, float, float]
    axis_v: tuple[float, float, float]
    axis_n: tuple[float, float, float]
    size_u: float
    size_v: float
    size_n: float
    z_min: float
    z_max: float
    placement: str  # "bottom" | "top" | "side"
    text_override: str | None = None
    wall_t_offset: float | None = None  # exact signed surface offset along axis_n for side walls


def analyze_modifier_box(
    name: str,
    local_min: tuple[float, float, float],
    local_max: tuple[float, float, float],
    vol_matrix: Sequence[Sequence[float]],
    obj_trafo: Sequence[Sequence[float]],
    obj_z_max: float,
    placement_mode: str = "auto",
    placement_override: str | None = None,
    text_override: str | None = None,
) -> ModifierBox:
    """Compute a Modifier's oriented bounding box and auto-detect placement (bottom/top/side)."""
    world_m = _mat4_mul(obj_trafo, vol_matrix)
    lc = (
        0.5 * (local_min[0] + local_max[0]),
        0.5 * (local_min[1] + local_max[1]),
        0.5 * (local_min[2] + local_max[2]),
    )
    ls = (
        max(1e-4, local_max[0] - local_min[0]),
        max(1e-4, local_max[1] - local_min[1]),
        max(1e-4, local_max[2] - local_min[2]),
    )

    center = _mat4_point(world_m, lc)
    zs: list[float] = []
    for ix in (local_min[0], local_max[0]):
        for iy in (local_min[1], local_max[1]):
            for iz in (local_min[2], local_max[2]):
                zs.append(_mat4_point(world_m, (ix, iy, iz))[2])
    z_min, z_max = min(zs), max(zs)

    vx = _mat4_vec(world_m, (ls[0], 0.0, 0.0))
    vy = _mat4_vec(world_m, (0.0, ls[1], 0.0))
    vz = _mat4_vec(world_m, (0.0, 0.0, ls[2]))

    def _norm(v: tuple[float, float, float]) -> tuple[tuple[float, float, float], float]:
        ln = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
        if ln < 1e-9:
            return ((1.0, 0.0, 0.0), 0.0)
        return ((v[0] / ln, v[1] / ln, v[2] / ln), ln)

    ux, sx = _norm(vx)
    uy, sy = _norm(vy)
    uz, sz = _norm(vz)

    effective_mode = placement_override or placement_mode
    if effective_mode == "auto":
        dims = [(sx, ux), (sy, uy), (sz, uz)]
        thinnest_axis = min(dims, key=lambda item: item[0])[1]
        if z_min <= 0.65:
            effective_mode = "bottom"
        elif obj_z_max > 0.5 and (obj_z_max - z_max) <= 0.65 and z_min >= obj_z_max * 0.5:
            effective_mode = "top"
        elif abs(thinnest_axis[2]) < 0.45:
            effective_mode = "side"
        else:
            effective_mode = "bottom"

    if effective_mode in ("bottom", "top"):
        candidates = [(ux, sx), (uy, sy), (uz, sz)]
        candidates.sort(key=lambda item: abs(item[0][2]))
        (au, su), (av, sv), (_, sn) = candidates[0], candidates[1], candidates[2]
        if sv > su:
            au, su, av, sv = av, sv, au, su
        u2 = (au[0], au[1])
        lu = math.hypot(u2[0], u2[1])
        u2 = (u2[0] / lu, u2[1] / lu) if lu >= 1e-6 else (1.0, 0.0)
        v2 = (-u2[1], u2[0])
        return ModifierBox(
            name=name,
            center=center,
            axis_u=(u2[0], u2[1], 0.0),
            axis_v=(v2[0], v2[1], 0.0),
            axis_n=(0.0, 0.0, 1.0),
            size_u=su,
            size_v=sv,
            size_n=sn,
            z_min=z_min,
            z_max=z_max,
            placement=effective_mode,
            text_override=text_override,
        )

    candidates = [(ux, sx), (uy, sy), (uz, sz)]
    candidates.sort(key=lambda item: abs(item[0][2]), reverse=True)
    (_, sv), (a1, s1), (a2, s2) = candidates[0], candidates[1], candidates[2]
    if s2 > s1:
        a1, s1, a2, s2 = a2, s2, a1, s1
    lu = math.hypot(a1[0], a1[1])
    u_xy = (a1[0] / lu, a1[1] / lu) if lu > 1e-6 else (1.0, 0.0)
    n_xy = (-u_xy[1], u_xy[0])
    return ModifierBox(
        name=name,
        center=center,
        axis_u=(u_xy[0], u_xy[1], 0.0),
        axis_v=(0.0, 0.0, 1.0),
        axis_n=(n_xy[0], n_xy[1], 0.0),
        size_u=s1,
        size_v=sv,
        size_n=s2,
        z_min=z_min,
        z_max=z_max,
        placement="side",
        text_override=text_override,
    )


def orient_side_box_to_wall(box: ModifierBox, contains_xy: Any) -> ModifierBox:
    """Align a side-wall ModifierBox so axis_n points into the wall and axis_u runs along it.

    Checks both horizontal axes of the box against the sliced layer polygon:
    the axis that transitions from air (outside) to solid (inside) is the wall normal.
    Also sets ``axis_u`` so text reads left-to-right when viewed from outside the wall.
    """
    if box.placement != "side":
        return box

    cx, cy = box.center[0], box.center[1]
    u = (box.axis_u[0], box.axis_u[1])
    n = (box.axis_n[0], box.axis_n[1])
    su, sn = box.size_u, box.size_n

    def _probe(axis: tuple[float, float], span: float) -> tuple[bool, bool]:
        # Probe first inside the box ends, then 1.5 mm beyond the box ends so even
        # a modifier barely touching a wall by 0.2 mm still detects air vs. solid.
        for h in (max(0.5, 0.48 * span), 0.5 * span + 1.5):
            p_pos = bool(contains_xy(cx + h * axis[0], cy + h * axis[1]))
            p_neg = bool(contains_xy(cx - h * axis[0], cy - h * axis[1]))
            if p_pos != p_neg:
                return (p_pos, p_neg)
        h = max(0.5, 0.48 * span)
        return (
            bool(contains_xy(cx + h * axis[0], cy + h * axis[1])),
            bool(contains_xy(cx - h * axis[0], cy - h * axis[1])),
        )

    n_pos, n_neg = _probe(n, sn)
    u_pos, u_neg = _probe(u, su)

    # If current N does not straddle air/solid, but U does, swap U and N!
    if (n_pos == n_neg) and (u_pos != u_neg):
        u, n = n, u
        su, sn = sn, su
        n_pos, n_neg = u_pos, u_neg

    # Ensure outward normal points toward air (False), inward into solid (True)
    # Outward vector = (ox, oy). Looking from outside toward the wall with +Z up,
    # "right" along the wall is (-oy, ox) so text reads left-to-right!
    if n_pos != n_neg:
        out_n = n if not n_pos else (-n[0], -n[1])
        text_u = (-out_n[1], out_n[0])
        return ModifierBox(
            name=box.name,
            center=box.center,
            axis_u=(text_u[0], text_u[1], 0.0),
            axis_v=(0.0, 0.0, 1.0),
            axis_n=(out_n[0], out_n[1], 0.0),
            size_u=su,
            size_v=box.size_v,
            size_n=sn,
            z_min=box.z_min,
            z_max=box.z_max,
            placement="side",
            text_override=box.text_override,
        )

    # Box passes completely through a thin wall (both ends in air, center in solid)
    if contains_xy(cx, cy):
        if (not n_pos) and (not n_neg):
            out_n = n
            text_u = (-out_n[1], out_n[0])
            return ModifierBox(
                name=box.name,
                center=box.center,
                axis_u=(text_u[0], text_u[1], 0.0),
                axis_v=(0.0, 0.0, 1.0),
                axis_n=(out_n[0], out_n[1], 0.0),
                size_u=su,
                size_v=box.size_v,
                size_n=sn,
                z_min=box.z_min,
                z_max=box.z_max,
                placement="side",
                text_override=box.text_override,
            )
        if (not u_pos) and (not u_neg):
            out_n = u
            text_u = (-out_n[1], out_n[0])
            return ModifierBox(
                name=box.name,
                center=box.center,
                axis_u=(text_u[0], text_u[1], 0.0),
                axis_v=(0.0, 0.0, 1.0),
                axis_n=(out_n[0], out_n[1], 0.0),
                size_u=sn,
                size_v=box.size_v,
                size_n=su,
                z_min=box.z_min,
                z_max=box.z_max,
                placement="side",
                text_override=box.text_override,
            )
    return box


def find_wall_surface_offset(box: ModifierBox, contains_xy: Any) -> float | None:
    """Locate the signed distance along ``box.axis_n`` (outward normal) where solid meets air.

    Uses binary search between an interior solid point and an exterior air point
    so side-wall engraving cuts to an exact depth (e.g. 1x outer wall line width)
    regardless of how deep the Modifier cube extends into the part.
    """
    cx, cy = box.center[0], box.center[1]
    nx, ny = box.axis_n[0], box.axis_n[1]
    half_n = 0.5 * box.size_n

    # Find an air point on +axis_n side and a solid point inside the box
    air_t: float | None = None
    solid_t: float | None = None
    for t in (half_n + 1.5, half_n, half_n * 0.5, 0.0):
        if not contains_xy(cx + t * nx, cy + t * ny):
            air_t = t
            break
    for t in (0.0, -half_n * 0.4, -half_n * 0.9, -half_n - 1.0, half_n * 0.4):
        if contains_xy(cx + t * nx, cy + t * ny):
            solid_t = t
            break

    if air_t is None or solid_t is None or air_t <= solid_t:
        return None

    lo, hi = solid_t, air_t
    for _ in range(12):
        mid = 0.5 * (lo + hi)
        if contains_xy(cx + mid * nx, cy + mid * ny):
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def expand_modifier_to_penetrated_faces(
    name: str,
    local_min: tuple[float, float, float],
    local_max: tuple[float, float, float],
    vol_matrix: Sequence[Sequence[float]],
    obj_trafo: Sequence[Sequence[float]],
    obj_z_max: float,
    *,
    contains_bottom_xy: Any,
    contains_top_xy: Any,
    contains_mid_xy: Any,
    placement_mode: str = "auto",
    placement_override: str | None = None,
    text_override: str | None = None,
) -> list[ModifierBox]:
    """Expand a Modifier cube into one ModifierBox per external model face it penetrates.

    - If an explicit ``placement_override`` or non-``auto`` ``placement_mode`` is set,
      behaves strictly for that single requested face (still supporting through-wall
      double-sided engraving when ``side`` is forced).
    - In ``auto`` mode, inspects bottom (Z=0), top (Z=obj_z_max), and all 4 horizontal
      side directions of the cube:
      * Passing through a thin vertical wall -> engraves BOTH sides cleanly.
      * Passing through both bottom & top of a thin plate -> engraves BOTH faces.
      * Touching a single wall -> engraves only that one wall.
      * Floating completely inside the solid -> falls back to bottom projection.
    """
    effective = placement_override or placement_mode
    if effective in ("bottom", "top"):
        return [
            analyze_modifier_box(
                name=name,
                local_min=local_min,
                local_max=local_max,
                vol_matrix=vol_matrix,
                obj_trafo=obj_trafo,
                obj_z_max=obj_z_max,
                placement_mode=placement_mode,
                placement_override=effective,
                text_override=text_override,
            )
        ]

    world_m = _mat4_mul(obj_trafo, vol_matrix)
    lc = (
        0.5 * (local_min[0] + local_max[0]),
        0.5 * (local_min[1] + local_max[1]),
        0.5 * (local_min[2] + local_max[2]),
    )
    ls = (
        max(1e-4, local_max[0] - local_min[0]),
        max(1e-4, local_max[1] - local_min[1]),
        max(1e-4, local_max[2] - local_min[2]),
    )
    center = _mat4_point(world_m, lc)
    zs = [
        _mat4_point(world_m, (ix, iy, iz))[2]
        for ix in (local_min[0], local_max[0])
        for iy in (local_min[1], local_max[1])
        for iz in (local_min[2], local_max[2])
    ]
    z_min, z_max = min(zs), max(zs)

    def _norm(v: tuple[float, float, float]) -> tuple[tuple[float, float, float], float]:
        ln = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
        return ((v[0] / ln, v[1] / ln, v[2] / ln), ln) if ln >= 1e-9 else ((1.0, 0.0, 0.0), 0.0)

    ux, sx = _norm(_mat4_vec(world_m, (ls[0], 0.0, 0.0)))
    uy, sy = _norm(_mat4_vec(world_m, (0.0, ls[1], 0.0)))
    uz, sz = _norm(_mat4_vec(world_m, (0.0, 0.0, ls[2])))

    # Separate vertical axis (Z-most) from the two horizontal axes
    axes = [(ux, sx), (uy, sy), (uz, sz)]
    axes.sort(key=lambda item: abs(item[0][2]), reverse=True)
    (_, sv_z), (ha1, hs1), (ha2, hs2) = axes[0], axes[1], axes[2]

    def _xy_unit(v: tuple[float, float, float], fallback: tuple[float, float]) -> tuple[float, float]:
        ln = math.hypot(v[0], v[1])
        return (v[0] / ln, v[1] / ln) if ln >= 1e-6 else fallback

    h1 = _xy_unit(ha1, (1.0, 0.0))
    h2 = _xy_unit(ha2, (-h1[1], h1[0]))

    results: list[ModifierBox] = []

    # 1. Check horizontal faces (bottom and/or top) when in auto mode
    if effective == "auto":
        # Wider horizontal axis as U for bottom/top
        if hs2 > hs1:
            u_bt, su_bt, sv_bt = h2, hs2, hs1
        else:
            u_bt, su_bt, sv_bt = h1, hs1, hs2
        v_bt = (-u_bt[1], u_bt[0])

        if z_min <= 0.65 and z_max >= -0.05 and contains_bottom_xy(center[0], center[1]):
            results.append(
                ModifierBox(
                    name=name,
                    center=center,
                    axis_u=(u_bt[0], u_bt[1], 0.0),
                    axis_v=(v_bt[0], v_bt[1], 0.0),
                    axis_n=(0.0, 0.0, 1.0),
                    size_u=su_bt,
                    size_v=sv_bt,
                    size_n=sv_z,
                    z_min=z_min,
                    z_max=z_max,
                    placement="bottom",
                    text_override=text_override,
                )
            )

        if (
            obj_z_max > 0.5
            and z_max >= (obj_z_max - 0.65)
            and z_min <= (obj_z_max + 0.05)
            and contains_top_xy(center[0], center[1])
        ):
            results.append(
                ModifierBox(
                    name=name,
                    center=center,
                    axis_u=(u_bt[0], u_bt[1], 0.0),
                    axis_v=(v_bt[0], v_bt[1], 0.0),
                    axis_n=(0.0, 0.0, 1.0),
                    size_u=su_bt,
                    size_v=sv_bt,
                    size_n=sv_z,
                    z_min=z_min,
                    z_max=z_max,
                    placement="top",
                    text_override=text_override,
                )
            )

    # 2. Check all 4 horizontal side directions (+h1, -h1, +h2, -h2)
    # Require enough vertical height (>= 2.5 mm) for legible side-wall text unless forced to "side"
    if effective == "side" or sv_z >= 2.5:
        side_candidates = [
            (h1, hs1, hs2),
            ((-h1[0], -h1[1]), hs1, hs2),
            (h2, hs2, hs1),
            ((-h2[0], -h2[1]), hs2, hs1),
        ]
        for out_n, depth_span, width_span in side_candidates:
            # Verify air on +out_n side and solid somewhere inside the modifier along out_n
            half_d = 0.5 * depth_span
            air_t: float | None = None
            for t in (half_d + 1.2, half_d + 0.1, half_d * 0.6):
                if not contains_mid_xy(center[0] + t * out_n[0], center[1] + t * out_n[1]):
                    air_t = t
                    break
            if air_t is None:
                continue

            solid_t: float | None = None
            for frac in (0.0, -0.35, -0.75, -0.95, 0.35):
                t = frac * half_d
                if t < air_t and contains_mid_xy(center[0] + t * out_n[0], center[1] + t * out_n[1]):
                    solid_t = t
                    break
            if solid_t is None:
                continue

            # Binary search exact wall surface between solid_t and air_t
            lo, hi = solid_t, air_t
            for _ in range(12):
                mid = 0.5 * (lo + hi)
                if contains_mid_xy(center[0] + mid * out_n[0], center[1] + mid * out_n[1]):
                    lo = mid
                else:
                    hi = mid
            t_wall = 0.5 * (lo + hi)

            # Wall surface must actually lie within the modifier's depth span (with 0.35 mm tolerance)
            if not (-half_d - 0.35 <= t_wall <= half_d + 0.35):
                continue

            text_u = (-out_n[1], out_n[0])
            results.append(
                ModifierBox(
                    name=name,
                    center=center,
                    axis_u=(text_u[0], text_u[1], 0.0),
                    axis_v=(0.0, 0.0, 1.0),
                    axis_n=(out_n[0], out_n[1], 0.0),
                    size_u=width_span,
                    size_v=sv_z,
                    size_n=depth_span,
                    z_min=z_min,
                    z_max=z_max,
                    placement="side",
                    text_override=text_override,
                    wall_t_offset=t_wall,
                )
            )

    if results:
        return results

    # Fallback when modifier sits completely inside solid without touching an outer face
    return [
        analyze_modifier_box(
            name=name,
            local_min=local_min,
            local_max=local_max,
            vol_matrix=vol_matrix,
            obj_trafo=obj_trafo,
            obj_z_max=obj_z_max,
            placement_mode=placement_mode,
            placement_override=placement_override,
            text_override=text_override,
        )
    ]


def resolve_wall_line_width_mm(ctx: Any, fallback: float = 0.42) -> float:
    """Resolve outer wall line width in mm from SlicingPipelineContext."""
    nozzle = 0.4
    try:
        raw_n = ctx.config_value("nozzle_diameter")
        if raw_n is not None:
            first = split_serialized_config_strings(raw_n)[0]
            val = float(first.strip())
            if val > 0.05:
                nozzle = val
    except Exception:
        pass

    for key in ("outer_wall_line_width", "line_width"):
        try:
            raw = ctx.config_value(key)
            if raw is None:
                continue
            s = str(raw).strip()
            if not s or s == "0":
                continue
            if s.endswith("%"):
                pct = float(s[:-1].strip())
                if pct > 10.0:
                    return nozzle * (pct / 100.0)
            else:
                val = float(s)
                if val > 0.05:
                    return val
        except Exception:
            pass
    return fallback


def map_2d_polygon_to_print_xy(
    poly_2d: Sequence[tuple[float, float]],
    box: ModifierBox,
) -> list[tuple[float, float]]:
    """Map local 2D stamp coordinates (u, v) in mm to PrintObject XY coordinates in mm."""
    cx, cy = box.center[0], box.center[1]
    ux, uy = box.axis_u[0], box.axis_u[1]
    vx, vy = box.axis_v[0], box.axis_v[1]
    return [(cx + u * ux + v * vx, cy + u * uy + v * vy) for (u, v) in poly_2d]


def find_auto_stamp_box(
    bbox_xy_mm: tuple[float, float, float, float],
    contains_xy: Any,
    text: str,
    *,
    char_height_mm: float = 5.0,
    min_char_height_mm: float = 3.5,
    letter_spacing: float = 0.38,
    margin_pct: float = 12.0,
    edge_clearance_mm: float = 1.6,
) -> ModifierBox | None:
    """Find the best flat bottom-layer rectangle inside an object footprint for Auto-Stamp.

    ``contains_xy(x_mm, y_mm) -> bool`` tests whether a point lies inside the
    layer-0 solid footprint. Tries the footprint center first, then a coarse
    interior grid, testing both 0 deg and 90 deg orientations and smoothly
    scaling down to ``min_char_height_mm`` if the part is narrow.
    """
    min_x, min_y, max_x, max_y = bbox_xy_mm
    span_x = max_x - min_x
    span_y = max_y - min_y
    if span_x < 6.0 or span_y < 6.0:
        return None

    def _rect_fits(
        cx: float, cy: float, w: float, h: float, axis_u: tuple[float, float]
    ) -> bool:
        ux, uy = axis_u
        vx, vy = -uy, ux
        hw = 0.5 * w + edge_clearance_mm
        hh = 0.5 * h + edge_clearance_mm
        # Check 4 corners + 4 edge midpoints + center
        for su in (-1.0, 0.0, 1.0):
            for sv in (-1.0, 0.0, 1.0):
                px = cx + su * hw * ux + sv * hh * vx
                py = cy + su * hw * uy + sv * hh * vy
                if not contains_xy(px, py):
                    return False
        return True

    # Prefer aligning text along the longer footprint axis first
    orientations = (
        [(1.0, 0.0), (0.0, 1.0)] if span_x >= span_y else [(0.0, 1.0), (1.0, 0.0)]
    )

    # Candidate centers: exact center first, then 5x5 interior grid sorted by distance to center
    cx0 = 0.5 * (min_x + max_x)
    cy0 = 0.5 * (min_y + max_y)
    centers: list[tuple[float, float]] = [(cx0, cy0)]
    grid_pts: list[tuple[float, float]] = []
    for ix in range(1, 6):
        fx = ix / 6.0
        for iy in range(1, 6):
            fy = iy / 6.0
            px = min_x + fx * span_x
            py = min_y + fy * span_y
            if abs(px - cx0) > 1e-3 or abs(py - cy0) > 1e-3:
                grid_pts.append((px, py))
    grid_pts.sort(key=lambda pt: (pt[0] - cx0) ** 2 + (pt[1] - cy0) ** 2)
    centers.extend(grid_pts)

    # Try target char height first, then step down to min_char_height_mm
    heights = [char_height_mm]
    if char_height_mm > min_char_height_mm + 0.1:
        mid = 0.5 * (char_height_mm + min_char_height_mm)
        heights.extend([mid, min_char_height_mm])

    for ch_h in heights:
        w, h = estimate_stamp_box_size(
            text, ch_h, letter_spacing=letter_spacing, margin_pct=margin_pct
        )
        for axis_u in orientations:
            for cx, cy in centers:
                if _rect_fits(cx, cy, w, h, axis_u):
                    ux, uy = axis_u
                    vx, vy = -uy, ux
                    return ModifierBox(
                        name="FCODE_AUTO",
                        center=(cx, cy, 0.1),
                        axis_u=(ux, uy, 0.0),
                        axis_v=(vx, vy, 0.0),
                        axis_n=(0.0, 0.0, 1.0),
                        size_u=w,
                        size_v=h,
                        size_n=0.4,
                        z_min=0.0,
                        z_max=0.4,
                        placement="bottom",
                        text_override=None,
                    )
    return None


# ---------------------------------------------------------------------------
# OrcaSlicer Slicing Pipeline Helpers
# ---------------------------------------------------------------------------


def _resolve_filament_notes_for_extruder(ctx: Any, extruder_1based: int) -> str | None:
    raw = ctx.config_value("filament_notes")
    entries = split_serialized_config_strings(raw)
    if not entries:
        return None
    idx = max(0, extruder_1based - 1)
    if idx < len(entries):
        return entries[idx]
    return entries[0]


def _resolve_candidate_extruders(region: Any, print_object: Any, model_obj: Any = None) -> list[int]:
    candidates: list[int] = []

    def _add(val: Any) -> None:
        if val is None:
            return
        try:
            parsed = int(str(val).strip())
            if parsed >= 1 and parsed not in candidates:
                candidates.append(parsed)
        except Exception:
            pass

    if print_object is not None:
        for key in ("extruder", "solid_infill_filament", "wall_filament"):
            try:
                _add(print_object.config_value(key))
            except Exception:
                pass
    if model_obj is not None:
        try:
            _add(model_obj.config_value("extruder"))
        except Exception:
            pass
        try:
            for vol in model_obj.volumes():
                if vol.is_model_part():
                    _add(vol.extruder_id())
        except Exception:
            pass
    if region is not None:
        for key in ("solid_infill_filament", "wall_filament", "sparse_infill_filament", "extruder"):
            try:
                _add(region.config_value(key))
            except Exception:
                pass

    if not candidates:
        candidates.append(1)
    return candidates


def _resolve_region_filament_code(
    ctx: Any,
    region: Any,
    print_object: Any,
    model_obj: Any,
    notes_key: str,
) -> str | None:
    for extruder in _resolve_candidate_extruders(region, print_object, model_obj):
        notes = _resolve_filament_notes_for_extruder(ctx, extruder)
        code = parse_filament_code(notes, notes_key)
        if code:
            return code
    return None


def _to_scaled_expolygon(poly_mm: Sequence[tuple[float, float]], scale_inv: float) -> Any:
    pts = [
        orca.host.Point(int(round(x * scale_inv)), int(round(y * scale_inv)))
        for (x, y) in poly_mm
    ]
    poly = orca.host.Polygon()
    for pt in pts:
        poly.append(pt)
    if poly.is_clockwise():
        poly.make_counter_clockwise()
    return orca.host.ExPolygon(poly, [])


def _box_rect_xy_mm(box: ModifierBox, expand_mm: float = 0.0) -> list[tuple[float, float]]:
    hw = 0.5 * box.size_u + expand_mm
    hh = 0.5 * box.size_v + expand_mm
    local_rect = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
    return map_2d_polygon_to_print_xy(local_rect, box)


def _subtract_cutouts_from_region(layer_region: Any, cutouts: Sequence[Any]) -> bool:
    if not cutouts:
        return False
    surfaces = list(layer_region.slices.surfaces)
    if not surfaces:
        return False

    new_surfaces: list[Any] = []
    changed = False
    for surf in surfaces:
        stype = surf.surface_type
        current_exps = [surf.expolygon]
        for cutout in cutouts:
            next_exps: list[Any] = []
            for exp in current_exps:
                diff_res = exp.diff_ex(cutout)
                if len(diff_res) != 1 or diff_res[0].area() != exp.area():
                    changed = True
                next_exps.extend(diff_res)
            current_exps = next_exps
            if not current_exps:
                break
        for exp in current_exps:
            new_surfaces.append(orca.host.Surface(stype, exp))

    if changed:
        layer_region.slices.set(new_surfaces)
    return changed


def _apply_contrast_infill_angle(
    layer_region: Any,
    rect_exp: Any,
    angle_rad: float,
) -> bool:
    """Split bottom fill_surfaces along ``rect_exp`` and assign ``bridge_angle`` inside."""
    surfaces = list(layer_region.fill_surfaces.surfaces)
    if not surfaces:
        return False

    new_surfaces: list[Any] = []
    changed = False
    for surf in surfaces:
        exp = surf.expolygon
        inside = exp.intersection_ex(rect_exp)
        if not inside:
            new_surfaces.append(surf)
            continue
        changed = True
        outside = exp.diff_ex(rect_exp)
        for o_exp in outside:
            s_out = orca.host.Surface(surf.surface_type, o_exp)
            s_out.thickness = surf.thickness
            s_out.bridge_angle = surf.bridge_angle
            new_surfaces.append(s_out)
        for i_exp in inside:
            s_in = orca.host.Surface(surf.surface_type, i_exp)
            s_in.thickness = surf.thickness
            s_in.bridge_angle = angle_rad
            new_surfaces.append(s_in)

    if changed:
        layer_region.fill_surfaces.set(new_surfaces)
    return changed


def _select_target_layers(
    layers: Sequence[Any],
    box: ModifierBox,
    cfg: dict[str, Any],
) -> list[int]:
    if not layers:
        return []

    depth_mode = cfg["depth_mode"]
    depth_layers = int(cfg["depth_layers"])
    depth_mm = float(cfg["depth_mm"])

    if box.placement == "side":
        return [
            i
            for i, layer in enumerate(layers)
            if (box.z_min - 0.05) <= float(layer.slice_z) <= (box.z_max + 0.05)
        ]

    if box.placement == "bottom":
        if depth_mode == "layers":
            return list(range(min(depth_layers, len(layers))))
        z_limit = depth_mm + 0.01
        chosen = [i for i, layer in enumerate(layers) if float(layer.slice_z) <= z_limit]
        return chosen or [0]

    overlapping = [
        i
        for i, layer in enumerate(layers)
        if float(layer.print_z) >= (box.z_min - 0.05)
        and float(layer.slice_z) <= (box.z_max + 0.05)
    ]
    if not overlapping:
        overlapping = [len(layers) - 1]
    if depth_mode == "layers":
        return overlapping[-depth_layers:]
    z_top = float(layers[overlapping[-1]].print_z)
    z_floor = z_top - depth_mm - 0.01
    chosen = [i for i in overlapping if float(layers[i].print_z) >= z_floor]
    return chosen or [overlapping[-1]]


def _build_config_ui_html() -> str:
    """Return the custom HTML configuration UI with live SVG preview and single-source defaults."""
    defaults_json = json.dumps(DEFAULT_CONFIG).replace("<", "\\u003c")
    glyphs_json = json.dumps(FONT_GLYPHS).replace("<", "\\u003c")
    template = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0;
    padding: 16px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    font-size: 13px;
    color: var(--orca-text-primary, #e6e6e6);
    background: var(--orca-bg-primary, #1f2228);
  }
  h2 { margin: 0 0 4px 0; font-size: 16px; font-weight: 600; }
  .sub { margin: 0 0 12px 0; font-size: 12px; color: var(--orca-text-secondary, #9aa4b2); }
  .preview-card {
    margin-bottom: 14px;
    padding: 10px 12px;
    border-radius: 8px;
    border: 1px solid var(--orca-border, #3a404c);
    background: var(--orca-bg-secondary, #252a33);
  }
  .preview-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 6px;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--orca-text-secondary, #9aa4b2);
  }
  #previewSvg {
    width: 100%;
    height: 76px;
    border-radius: 6px;
    background: #1a2138;
    display: block;
  }
  .grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px 14px;
  }
  .field { display: flex; flex-direction: column; gap: 4px; }
  .field.full { grid-column: 1 / -1; }
  label { font-size: 12px; font-weight: 500; color: var(--orca-text-secondary, #b5bec9); }
  input[type="text"], input[type="number"], select {
    padding: 6px 8px;
    border-radius: 6px;
    border: 1px solid var(--orca-border, #3a404c);
    background: var(--orca-bg-secondary, #2a2f38);
    color: var(--orca-text-primary, #f0f0f0);
    font-size: 13px;
  }
  .check-row { display: flex; align-items: center; gap: 8px; padding: 3px 0; }
  details {
    margin-top: 12px;
    padding: 10px 12px;
    border-radius: 8px;
    border: 1px solid var(--orca-border, #3a404c);
    background: rgba(255,255,255,0.02);
  }
  summary {
    cursor: pointer;
    font-weight: 600;
    font-size: 12px;
    color: var(--orca-text-secondary, #b5bec9);
  }
  details[open] summary { margin-bottom: 10px; }
  .hint {
    margin-top: 12px;
    padding: 8px 10px;
    border-radius: 6px;
    background: rgba(0, 174, 102, 0.10);
    border: 1px solid rgba(0, 174, 102, 0.30);
    font-size: 12px;
    line-height: 1.45;
  }
  .actions { margin-top: 14px; display: flex; gap: 8px; justify-content: flex-end; }
  button {
    padding: 7px 14px;
    border-radius: 6px;
    border: 1px solid var(--orca-border, #3a404c);
    background: var(--orca-bg-secondary, #2f3540);
    color: var(--orca-text-primary, #f0f0f0);
    cursor: pointer;
    font-size: 13px;
  }
  button.primary {
    background: var(--orca-accent, #00ae66);
    border-color: var(--orca-accent, #00ae66);
    color: #fff;
    font-weight: 600;
  }
  .status { margin-right: auto; align-self: center; font-size: 12px; color: var(--orca-accent, #00ae66); }
</style>
</head>
<body>
  <h2>Filament Code Stamp</h2>
  <p class="sub">Zero-click first-layer filament traceability from <code>Filament Notes</code> (e.g. <code>FCode="SPEHS"</code>).</p>

  <div class="preview-card">
    <div class="preview-head">
      <span>Bottom-Layer Preview (as read when part is flipped)</span>
      <span id="previewMeta">SPEHS</span>
    </div>
    <svg id="previewSvg" viewBox="0 0 320 76" preserveAspectRatio="xMidYMid meet"></svg>
  </div>

  <div class="grid">
    <div class="field full">
      <div class="check-row">
        <input id="enabled" type="checkbox">
        <label for="enabled">Enable automatic filament code engraving during slicing</label>
      </div>
    </div>

    <div class="field">
      <label for="auto_stamp">Auto-Stamp Mode</label>
      <select id="auto_stamp">
        <option value="bottom">Auto bottom (no modifier needed — recommended)</option>
        <option value="off">Manual only (requires FCODE modifier)</option>
      </select>
    </div>

    <div class="field">
      <label for="char_height_mm">Auto-Stamp Character Height (mm)</label>
      <input id="char_height_mm" type="number" min="2.5" max="30" step="0.5">
    </div>

    <div class="field">
      <label for="font_style">Font Style</label>
      <select id="font_style">
        <option value="stencil">Stencil (bridged — no detached islands on 1st layer)</option>
        <option value="block">Block Sans (solid — best for top/side walls)</option>
      </select>
    </div>

    <div class="field">
      <label for="depth_layers">Engraving Depth (layers)</label>
      <input id="depth_layers" type="number" min="1" max="20" step="1">
    </div>

    <div class="field">
      <div class="check-row" style="margin-top: 18px;">
        <input id="contrast_infill" type="checkbox">
        <label for="contrast_infill">Contrasting nozzle angle in stamp area</label>
      </div>
    </div>

    <div class="field" id="contrast_angle_wrap">
      <label for="contrast_angle_deg">Stamp Nozzle Angle (deg)</label>
      <input id="contrast_angle_deg" type="number" min="0" max="179" step="15">
    </div>

    <div class="field full">
      <div class="check-row">
        <input id="frame_enabled" type="checkbox">
        <label for="frame_enabled">Engrave thin border frame around the code</label>
      </div>
    </div>
  </div>

  <details>
    <summary>Advanced Settings</summary>
    <div class="grid">
      <div class="field">
        <label for="notes_key">Filament Notes Key</label>
        <input id="notes_key" type="text">
      </div>
      <div class="field">
        <label for="modifier_prefix">Modifier Name Prefix</label>
        <input id="modifier_prefix" type="text">
      </div>
      <div class="field">
        <label for="min_char_height_mm">Min Auto-Stamp Height (mm)</label>
        <input id="min_char_height_mm" type="number" min="2.0" max="15" step="0.5">
      </div>
      <div class="field">
        <label for="placement_mode">Modifier Default Placement</label>
        <select id="placement_mode">
          <option value="auto">Auto (detect from modifier position)</option>
          <option value="bottom">Bottom (1st layer)</option>
          <option value="top">Top surface</option>
          <option value="side">Side wall</option>
        </select>
      </div>
      <div class="field">
        <label for="depth_mode">Depth Mode</label>
        <select id="depth_mode">
          <option value="layers">By layer count</option>
          <option value="mm">By millimeters (mm)</option>
        </select>
      </div>
      <div class="field" id="depth_mm_wrap" style="display:none;">
        <label for="depth_mm">Depth (mm)</label>
        <input id="depth_mm" type="number" min="0.08" max="5.0" step="0.05">
      </div>
      <div class="field">
        <label for="stroke_ratio">Stroke Thickness Ratio (0.08 – 0.35)</label>
        <input id="stroke_ratio" type="number" min="0.08" max="0.35" step="0.01">
      </div>
      <div class="field">
        <label for="min_stroke_mm">Min Groove Width (mm)</label>
        <input id="min_stroke_mm" type="number" min="0.20" max="2.0" step="0.05">
      </div>
      <div class="field">
        <label for="margin_pct">Inner Margin (%)</label>
        <input id="margin_pct" type="number" min="0" max="40" step="1">
      </div>
      <div class="field">
        <label for="letter_spacing">Letter Spacing (0.05 – 1.0)</label>
        <input id="letter_spacing" type="number" min="0.05" max="1.0" step="0.04">
      </div>
      <div class="field">
        <label for="quick_primitive">Quick-Add Primitive (optional)</label>
        <select id="quick_primitive">
          <option value="none">Disabled (only FCODE* modifiers — recommended)</option>
          <option value="torus">Torus (Generic-Torus)</option>
          <option value="disc">Disc (Generic-Disc)</option>
          <option value="cone">Cone (Generic-Cone)</option>
          <option value="text">Text (text_shape)</option>
        </select>
      </div>
      <div class="field">
        <label for="missing_code_behavior">When FCode Is Missing</label>
        <select id="missing_code_behavior">
          <option value="skip">Skip (do not engrave)</option>
          <option value="fallback">Engrave fallback text</option>
        </select>
      </div>
      <div class="field" id="fallback_wrap" style="display:none;">
        <label for="fallback_text">Fallback Text</label>
        <input id="fallback_text" type="text">
      </div>
      <div class="field full">
        <div class="check-row">
          <input id="mirror_bottom" type="checkbox">
          <label for="mirror_bottom">Mirror text on bottom face (readable when flipping the part)</label>
        </div>
      </div>
    </div>
  </details>

  <div class="hint">
    <strong>One-time setup:</strong>
    1) Enable <strong>Filament Code Stamp</strong> in <em>Process (Global) → Others → Slicing pipeline plugins</em> and save your process preset.
    2) Add <code>FCode="SPEHS"</code> to <em>Filament Settings → Notes</em>.
    3) Click <strong>Slice plate</strong> — every part is stamped automatically! To disable on one part, add <code>#nofcode</code> to its name or attach an <code>FCODE:off</code> modifier.
  </div>

  <div class="actions">
    <span class="status" id="status"></span>
    <button type="button" id="restoreBtn">Restore Defaults</button>
    <button type="button" class="primary" id="saveBtn">Save</button>
  </div>

<script>
(function () {
  var DEFAULTS = __DEFAULTS_JSON__;
  var GLYPHS = __GLYPHS_JSON__;

  function el(id) { return document.getElementById(id); }

  function updateVisibility() {
    el("depth_mm_wrap").style.display = el("depth_mode").value === "mm" ? "" : "none";
    el("fallback_wrap").style.display = el("missing_code_behavior").value === "fallback" ? "" : "none";
    el("contrast_angle_wrap").style.opacity = el("contrast_infill").checked ? "1" : "0.45";
  }

  function renderPreview() {
    var svg = el("previewSvg");
    var style = el("font_style").value || "stencil";
    var glyphs = GLYPHS[style] || GLYPHS.stencil;
    var strokeRatio = parseFloat(el("stroke_ratio").value) || 0.15;
    var spacing = parseFloat(el("letter_spacing").value) || 0.38;
    var contrastOn = el("contrast_infill").checked;
    var angleDeg = parseFloat(el("contrast_angle_deg").value) || 0;
    var frameOn = el("frame_enabled").checked;
    var sample = "SPEHS";

    var ns = "http://www.w3.org/2000/svg";
    while (svg.firstChild) svg.removeChild(svg.firstChild);

    // Background 45-deg infill hatch
    var defs = document.createElementNS(ns, "defs");
    var patBg = document.createElementNS(ns, "pattern");
    patBg.setAttribute("id", "bgHatch");
    patBg.setAttribute("width", "6");
    patBg.setAttribute("height", "6");
    patBg.setAttribute("patternUnits", "userSpaceOnUse");
    patBg.setAttribute("patternTransform", "rotate(45)");
    var lBg = document.createElementNS(ns, "line");
    lBg.setAttribute("x1", "0"); lBg.setAttribute("y1", "0");
    lBg.setAttribute("x2", "0"); lBg.setAttribute("y2", "6");
    lBg.setAttribute("stroke", "#2e3d78"); lBg.setAttribute("stroke-width", "2.2");
    patBg.appendChild(lBg);
    defs.appendChild(patBg);

    var patIn = document.createElementNS(ns, "pattern");
    patIn.setAttribute("id", "stampHatch");
    patIn.setAttribute("width", "6");
    patIn.setAttribute("height", "6");
    patIn.setAttribute("patternUnits", "userSpaceOnUse");
    patIn.setAttribute("patternTransform", "rotate(" + (contrastOn ? (90 - angleDeg) : 45) + ")");
    var lIn = document.createElementNS(ns, "line");
    lIn.setAttribute("x1", "0"); lIn.setAttribute("y1", "0");
    lIn.setAttribute("x2", "0"); lIn.setAttribute("y2", "6");
    lIn.setAttribute("stroke", contrastOn ? "#3e57a8" : "#2e3d78");
    lIn.setAttribute("stroke-width", "2.2");
    patIn.appendChild(lIn);
    defs.appendChild(patIn);
    svg.appendChild(defs);

    var bgRect = document.createElementNS(ns, "rect");
    bgRect.setAttribute("x", "0"); bgRect.setAttribute("y", "0");
    bgRect.setAttribute("width", "320"); bgRect.setAttribute("height", "76");
    bgRect.setAttribute("fill", "url(#bgHatch)");
    svg.appendChild(bgRect);

    var boxW = 210, boxH = 54, bx = (320 - boxW) / 2, by = (76 - boxH) / 2;
    var stampRect = document.createElementNS(ns, "rect");
    stampRect.setAttribute("x", bx); stampRect.setAttribute("y", by);
    stampRect.setAttribute("width", boxW); stampRect.setAttribute("height", boxH);
    stampRect.setAttribute("fill", "url(#stampHatch)");
    if (frameOn) {
      stampRect.setAttribute("stroke", "#f0a030");
      stampRect.setAttribute("stroke-width", "2.5");
    }
    svg.appendChild(stampRect);

    var aspect = 0.65;
    var totalNorm = sample.length * aspect + (sample.length - 1) * aspect * spacing;
    var chH = Math.min(34, (boxW - 28) / totalNorm);
    var chW = chH * aspect;
    var adv = chW * (1 + spacing);
    var startX = 160 - 0.5 * (totalNorm * chH);
    var baseY = 38 + 0.5 * chH;
    var sw = Math.max(2.2, chH * strokeRatio);

    for (var i = 0; i < sample.length; i++) {
      var segs = glyphs[sample[i]] || [];
      var ox = startX + i * adv;
      for (var j = 0; j < segs.length; j++) {
        var s = segs[j];
        var line = document.createElementNS(ns, "line");
        line.setAttribute("x1", (ox + s[0][0] * chW).toFixed(1));
        line.setAttribute("y1", (baseY - s[0][1] * chH).toFixed(1));
        line.setAttribute("x2", (ox + s[1][0] * chW).toFixed(1));
        line.setAttribute("y2", (baseY - s[1][1] * chH).toFixed(1));
        line.setAttribute("stroke", "#141820");
        line.setAttribute("stroke-width", sw.toFixed(1));
        line.setAttribute("stroke-linecap", "round");
        svg.appendChild(line);
      }
    }
    el("previewMeta").textContent = sample + " · " + style + (contrastOn ? (" · " + angleDeg + "°") : "");
  }

  function apply(cfg) {
    var c = Object.assign({}, DEFAULTS, cfg || {});
    el("enabled").checked = !!c.enabled;
    el("auto_stamp").value = c.auto_stamp;
    el("char_height_mm").value = c.char_height_mm;
    el("min_char_height_mm").value = c.min_char_height_mm;
    el("notes_key").value = c.notes_key;
    el("modifier_prefix").value = c.modifier_prefix;
    el("quick_primitive").value = c.quick_primitive;
    el("font_style").value = c.font_style;
    el("placement_mode").value = c.placement_mode;
    el("depth_mode").value = c.depth_mode;
    el("depth_layers").value = c.depth_layers;
    el("depth_mm").value = c.depth_mm;
    el("contrast_infill").checked = !!c.contrast_infill;
    el("contrast_angle_deg").value = c.contrast_angle_deg;
    el("frame_enabled").checked = !!c.frame_enabled;
    el("stroke_ratio").value = c.stroke_ratio;
    el("min_stroke_mm").value = c.min_stroke_mm;
    el("margin_pct").value = c.margin_pct;
    el("letter_spacing").value = c.letter_spacing;
    el("missing_code_behavior").value = c.missing_code_behavior;
    el("fallback_text").value = c.fallback_text;
    el("mirror_bottom").checked = !!c.mirror_bottom;
    updateVisibility();
    renderPreview();
  }

  function readForm() {
    return {
      enabled: el("enabled").checked,
      auto_stamp: el("auto_stamp").value,
      char_height_mm: parseFloat(el("char_height_mm").value) || DEFAULTS.char_height_mm,
      min_char_height_mm: parseFloat(el("min_char_height_mm").value) || DEFAULTS.min_char_height_mm,
      notes_key: el("notes_key").value.trim() || DEFAULTS.notes_key,
      modifier_prefix: el("modifier_prefix").value.trim() || DEFAULTS.modifier_prefix,
      quick_primitive: el("quick_primitive").value,
      font_style: el("font_style").value,
      placement_mode: el("placement_mode").value,
      depth_mode: el("depth_mode").value,
      depth_layers: parseInt(el("depth_layers").value, 10) || DEFAULTS.depth_layers,
      depth_mm: parseFloat(el("depth_mm").value) || DEFAULTS.depth_mm,
      contrast_infill: el("contrast_infill").checked,
      contrast_angle_deg: parseFloat(el("contrast_angle_deg").value) || 0.0,
      frame_enabled: el("frame_enabled").checked,
      stroke_ratio: parseFloat(el("stroke_ratio").value) || DEFAULTS.stroke_ratio,
      min_stroke_mm: parseFloat(el("min_stroke_mm").value) || DEFAULTS.min_stroke_mm,
      margin_pct: parseFloat(el("margin_pct").value) || DEFAULTS.margin_pct,
      letter_spacing: parseFloat(el("letter_spacing").value) || DEFAULTS.letter_spacing,
      missing_code_behavior: el("missing_code_behavior").value,
      fallback_text: el("fallback_text").value.trim(),
      mirror_bottom: el("mirror_bottom").checked
    };
  }

  ["font_style", "stroke_ratio", "letter_spacing", "contrast_infill", "contrast_angle_deg", "frame_enabled", "depth_mode", "missing_code_behavior"].forEach(function (id) {
    el(id).addEventListener("change", function () { updateVisibility(); renderPreview(); });
    el(id).addEventListener("input", function () { renderPreview(); });
  });

  el("saveBtn").addEventListener("click", function () {
    if (window.orca && window.orca.saveConfig) {
      window.orca.saveConfig(readForm());
      el("status").textContent = "Saved";
      setTimeout(function () { el("status").textContent = ""; }, 1800);
    }
  });

  el("restoreBtn").addEventListener("click", function () {
    if (window.orca && window.orca.restoreDefaults) {
      window.orca.restoreDefaults();
      el("status").textContent = "Defaults restored";
      setTimeout(function () { el("status").textContent = ""; }, 1800);
    }
  });

  if (window.orca && window.orca.onConfig) {
    window.orca.onConfig(apply);
  } else {
    apply(DEFAULTS);
  }
})();
</script>
</body>
</html>
"""
    return template.replace("__DEFAULTS_JSON__", defaults_json).replace("__GLYPHS_JSON__", glyphs_json)


if orca is not None:

    class FilamentCodeStampCapability(orca.slicing.SlicingPipelineCapabilityBase):
        """Slicing pipeline capability: carves codes at posSlice and sets contrast infill at posPrepareInfill."""

        def __init__(self) -> None:
            super().__init__()
            # Maps PrintObject id -> list of (rect_xy_mm, angle_rad) for posPrepareInfill
            self._contrast_patches: dict[int, list[tuple[list[tuple[float, float]], float]]] = {}

        def get_name(self) -> str:
            return "Filament Code Stamp"

        def has_config_ui(self) -> bool:
            return True

        def get_config_ui(self) -> str:
            return _build_config_ui_html()

        def get_default_config(self) -> dict[str, Any]:
            return dict(DEFAULT_CONFIG)

        def execute(self, ctx: Any) -> Any:
            cfg = merge_config(self.get_config())
            if not cfg["enabled"]:
                return orca.ExecutionResult.success()

            if ctx.step == orca.slicing.Step.posSlice:
                return self._execute_pos_slice(ctx, cfg)
            if ctx.step == orca.slicing.Step.posPrepareInfill:
                return self._execute_pos_prepare_infill(ctx, cfg)
            return orca.ExecutionResult.success()

        def _execute_pos_slice(self, ctx: Any, cfg: dict[str, Any]) -> Any:
            print_obj = ctx.object
            if print_obj is None:
                return orca.ExecutionResult.success()

            obj_id = int(print_obj.id())
            self._contrast_patches.pop(obj_id, None)

            model_obj = print_obj.model_object()
            if model_obj is None:
                return orca.ExecutionResult.success()

            # Allow opting out by putting #nofcode in the object name
            if "#nofcode" in (model_obj.name or "").lower():
                return orca.ExecutionResult.success()

            layers = list(print_obj.layers())
            if not layers:
                return orca.ExecutionResult.success()

            obj_z_max = float(layers[-1].print_z)
            scale_inv = 1.0 / float(orca.slicing.unscale(1))
            obj_trafo = compute_object_to_print_matrix(model_obj, print_obj, scale_inv)

            # Helper to test XY containment on a given layer index
            def _make_layer_contains(layer_index: int) -> Any:
                layer_exps = [
                    surf.expolygon
                    for reg in layers[layer_index].regions()
                    for surf in reg.slices.surfaces
                ]

                def _contains(x_mm: float, y_mm: float) -> bool:
                    if not layer_exps:
                        return False
                    pt = orca.host.Point(
                        int(round(x_mm * scale_inv)), int(round(y_mm * scale_inv))
                    )
                    return any(exp.contains(pt) for exp in layer_exps)

                return _contains

            contains_bottom = _make_layer_contains(0)
            contains_top = _make_layer_contains(len(layers) - 1)

            # 1. Inspect explicit FCODE* (or quick_primitive) Modifier volumes
            modifiers: list[ModifierBox] = []
            disabled_by_modifier = False
            for vol in model_obj.volumes():
                if not vol.is_modifier():
                    continue
                matched, place_override, text_override = parse_modifier_tag(
                    vol.name, cfg["modifier_prefix"], cfg["quick_primitive"]
                )
                if not matched:
                    continue
                if place_override == "off":
                    disabled_by_modifier = True
                    continue
                bbox = vol.bounding_box()
                vol_matrix = compose_trs_matrix(
                    offset=vol.offset(),
                    rotation=vol.rotation(),
                    scale=vol.scaling_factor(),
                    mirror=vol.mirror(),
                )
                # Pick layer closest to the modifier's vertical center for side-wall probing
                world_m = _mat4_mul(obj_trafo, vol_matrix)
                mid_z = _mat4_point(
                    world_m,
                    (
                        0.5 * (bbox.min[0] + bbox.max[0]),
                        0.5 * (bbox.min[1] + bbox.max[1]),
                        0.5 * (bbox.min[2] + bbox.max[2]),
                    ),
                )[2]
                mid_idx = min(
                    range(len(layers)),
                    key=lambda idx: abs(float(layers[idx].slice_z) - mid_z),
                )
                contains_mid = _make_layer_contains(mid_idx)

                modifiers.extend(
                    expand_modifier_to_penetrated_faces(
                        name=vol.name,
                        local_min=bbox.min,
                        local_max=bbox.max,
                        vol_matrix=vol_matrix,
                        obj_trafo=obj_trafo,
                        obj_z_max=obj_z_max,
                        contains_bottom_xy=contains_bottom,
                        contains_top_xy=contains_top,
                        contains_mid_xy=contains_mid,
                        placement_mode=cfg["placement_mode"],
                        placement_override=place_override,
                        text_override=text_override,
                    )
                )

            if disabled_by_modifier:
                return orca.ExecutionResult.success()

            # 2. If no explicit modifier exists and Auto-Stamp is enabled, synthesize one on layer 0
            if not modifiers and cfg["auto_stamp"] == "bottom":
                l0 = layers[0]
                l0_regions = list(l0.regions())
                auto_text: str | None = None
                for reg in l0_regions:
                    auto_text = _resolve_region_filament_code(
                        ctx, reg, print_obj, model_obj, cfg["notes_key"]
                    )
                    if auto_text:
                        break
                if not auto_text and cfg["missing_code_behavior"] == "fallback" and cfg["fallback_text"]:
                    auto_text = cfg["fallback_text"]

                if auto_text:
                    # Collect layer-0 ExPolygons for exact interior containment checks
                    l0_exps: list[Any] = []
                    for reg in l0_regions:
                        for surf in reg.slices.surfaces:
                            l0_exps.append(surf.expolygon)
                    if l0_exps:
                        pbb = print_obj.bounding_box()
                        bbox_mm = (
                            float(pbb[0]) / scale_inv,
                            float(pbb[1]) / scale_inv,
                            float(pbb[2]) / scale_inv,
                            float(pbb[3]) / scale_inv,
                        )

                        def _contains_xy(x_mm: float, y_mm: float) -> bool:
                            pt = orca.host.Point(
                                int(round(x_mm * scale_inv)), int(round(y_mm * scale_inv))
                            )
                            return any(exp.contains(pt) for exp in l0_exps)

                        auto_box = find_auto_stamp_box(
                            bbox_mm,
                            _contains_xy,
                            auto_text,
                            char_height_mm=cfg["char_height_mm"],
                            min_char_height_mm=cfg["min_char_height_mm"],
                            letter_spacing=cfg["letter_spacing"],
                            margin_pct=cfg["margin_pct"],
                        )
                        if auto_box is not None:
                            modifiers.append(auto_box)

            if not modifiers:
                return orca.ExecutionResult.success()

            stamped_count = 0
            modified_layer_indices: set[int] = set()
            contrast_patches: list[tuple[list[tuple[float, float]], float]] = []

            for box in modifiers:
                target_layers = _select_target_layers(layers, box, cfg)
                if not target_layers:
                    continue

                # For side walls, use precomputed wall_t_offset (from multi-face expansion)
                # or resolve it via binary search so depth respects depth_layers * line_width / depth_mm.
                side_wall_t: float | None = box.wall_t_offset
                side_depth_mm: float = float(cfg["depth_mm"])
                if box.placement == "side":
                    if cfg["depth_mode"] == "layers":
                        line_w = resolve_wall_line_width_mm(ctx, fallback=0.42)
                        side_depth_mm = max(0.25, float(cfg["depth_layers"]) * line_w)
                    if side_wall_t is None:
                        mid_layer = layers[target_layers[len(target_layers) // 2]]
                        mid_exps = [
                            surf.expolygon
                            for reg in mid_layer.regions()
                            for surf in reg.slices.surfaces
                        ]
                        if mid_exps:
                            def _mid_contains(x_mm: float, y_mm: float) -> bool:
                                pt = orca.host.Point(
                                    int(round(x_mm * scale_inv)), int(round(y_mm * scale_inv))
                                )
                                return any(exp.contains(pt) for exp in mid_exps)

                            box = orient_side_box_to_wall(box, _mid_contains)
                            side_wall_t = find_wall_surface_offset(box, _mid_contains)

                for layer_idx in target_layers:
                    layer = layers[layer_idx]
                    layer_changed = False

                    for region in layer.regions():
                        text = box.text_override
                        if not text:
                            text = _resolve_region_filament_code(
                                ctx, region, print_obj, model_obj, cfg["notes_key"]
                            )
                        if not text:
                            if cfg["missing_code_behavior"] == "fallback" and cfg["fallback_text"]:
                                text = cfg["fallback_text"]
                            else:
                                continue

                        mirror_x = box.placement == "bottom" and cfg["mirror_bottom"]
                        segments, stroke_w = layout_text_segments(
                            text,
                            box.size_u,
                            box.size_v,
                            font_style=cfg["font_style"],
                            margin_pct=cfg["margin_pct"],
                            letter_spacing=cfg["letter_spacing"],
                            stroke_ratio=cfg["stroke_ratio"],
                            min_stroke_mm=cfg["min_stroke_mm"],
                            mirror_x=mirror_x,
                        )
                        if not segments:
                            continue

                        cutouts: list[Any] = []
                        if box.placement in ("bottom", "top"):
                            for p0, p1 in segments:
                                poly_2d = segment_to_capsule_polygon(p0, p1, stroke_w)
                                poly_xy = map_2d_polygon_to_print_xy(poly_2d, box)
                                cutouts.append(_to_scaled_expolygon(poly_xy, scale_inv))
                            if cfg["frame_enabled"]:
                                frame_w = max(0.45, stroke_w * 0.75)
                                for p0, p1 in build_frame_segments(box.size_u, box.size_v, inset_mm=frame_w * 0.8):
                                    poly_2d = segment_to_capsule_polygon(p0, p1, frame_w)
                                    poly_xy = map_2d_polygon_to_print_xy(poly_2d, box)
                                    cutouts.append(_to_scaled_expolygon(poly_xy, scale_inv))
                        else:
                            local_v = float(layer.slice_z) - box.center[2]
                            intervals = slice_segments_at_y(segments, stroke_w, local_v)
                            if side_wall_t is not None:
                                n_in = side_wall_t - side_depth_mm
                                n_out = side_wall_t + 0.35
                            else:
                                half_n = min(0.5 * box.size_n, side_depth_mm)
                                n_in = -half_n
                                n_out = half_n
                            cx, cy = box.center[0], box.center[1]
                            ux, uy = box.axis_u[0], box.axis_u[1]
                            nx, ny = box.axis_n[0], box.axis_n[1]
                            for u_lo, u_hi in intervals:
                                rect_xy = [
                                    (cx + u_lo * ux + n_in * nx, cy + u_lo * uy + n_in * ny),
                                    (cx + u_hi * ux + n_in * nx, cy + u_hi * uy + n_in * ny),
                                    (cx + u_hi * ux + n_out * nx, cy + u_hi * uy + n_out * ny),
                                    (cx + u_lo * ux + n_out * nx, cy + u_lo * uy + n_out * ny),
                                ]
                                cutouts.append(_to_scaled_expolygon(rect_xy, scale_inv))

                        if _subtract_cutouts_from_region(region, cutouts):
                            layer_changed = True
                            stamped_count += 1

                    if layer_changed:
                        modified_layer_indices.add(layer_idx)

                if box.placement == "bottom" and cfg["contrast_infill"] and 0 in modified_layer_indices:
                    base_angle = math.atan2(box.axis_u[1], box.axis_u[0])
                    target_angle = (base_angle + math.radians(cfg["contrast_angle_deg"])) % math.pi
                    contrast_patches.append((_box_rect_xy_mm(box, expand_mm=0.4), target_angle))

            for layer_idx in modified_layer_indices:
                layers[layer_idx].make_slices()

            if contrast_patches:
                self._contrast_patches[obj_id] = contrast_patches

            if stamped_count:
                logger.info(
                    "Filament Code Stamp: engraved %d region(s) across %d layer(s) on '%s'.",
                    stamped_count,
                    len(modified_layer_indices),
                    model_obj.name,
                )
            return orca.ExecutionResult.success()

        def _execute_pos_prepare_infill(self, ctx: Any, cfg: dict[str, Any]) -> Any:
            if not cfg["contrast_infill"]:
                return orca.ExecutionResult.success()
            print_obj = ctx.object
            if print_obj is None:
                return orca.ExecutionResult.success()

            patches = self._contrast_patches.pop(int(print_obj.id()), None)
            if not patches:
                return orca.ExecutionResult.success()

            layers = list(print_obj.layers())
            if not layers:
                return orca.ExecutionResult.success()

            scale_inv = 1.0 / float(orca.slicing.unscale(1))
            layer0 = layers[0]
            for rect_xy_mm, angle_rad in patches:
                rect_exp = _to_scaled_expolygon(rect_xy_mm, scale_inv)
                for region in layer0.regions():
                    _apply_contrast_infill_angle(region, rect_exp, angle_rad)

            return orca.ExecutionResult.success()


    _SCRIPT_BASE = getattr(getattr(orca, "script", None), "ScriptPluginCapabilityBase", None)
    if _SCRIPT_BASE is not None:

        class SetupCheckCapability(_SCRIPT_BASE):
            """Diagnostic script: verifies Filament Notes FCode entries and active project state."""

            def get_name(self) -> str:
                return "FCode: Setup Check"

            def execute(self) -> Any:
                lines: list[str] = [f"Filament Code Stamp v{PLUGIN_VERSION} — Setup Check", ""]
                try:
                    bundle = orca.host.preset_bundle()
                    fils = list(bundle.current_filament_presets()) if bundle is not None else []
                    if fils:
                        lines.append("Active Filament Slots:")
                        for idx, preset in enumerate(fils, start=1):
                            pname = getattr(preset, "name", f"Slot {idx}")
                            notes = ""
                            if hasattr(preset, "config_value"):
                                notes = str(preset.config_value("filament_notes") or "")
                            code = parse_filament_code(notes, "FCode")
                            status = f'FCode="{code}"' if code else "(no FCode in Notes)"
                            lines.append(f"  Slot {idx}: {pname} -> {status}")
                    else:
                        lines.append("No active filament presets detected.")
                except Exception as exc:
                    lines.append(f"Could not inspect presets: {exc}")

                lines.append("")
                lines.append("Remember: enable 'Filament Code Stamp' in Process (Global) -> Others -> Slicing Pipeline Plugin and save your process preset.")
                msg = "\n".join(lines)
                ui = getattr(getattr(orca, "host", None), "ui", None)
                if ui is not None and hasattr(ui, "message_box"):
                    try:
                        ui.message_box("Filament Code Stamp — Setup Check", msg)
                    except Exception:
                        pass
                return orca.ExecutionResult.success(msg)


        class AddFCodeStampCapability(_SCRIPT_BASE):
            """One-click script action to attach a ready FCODE Modifier (OrcaSlicer 2.6+ with orca.host.tools)."""

            def get_name(self) -> str:
                return "Add FCODE Stamp"

            def execute(self) -> Any:
                tools = getattr(getattr(orca, "host", None), "tools", None)
                if tools is None:
                    msg = (
                        "Auto-Stamp is enabled by default — you do not need to add a Modifier for bottom-layer stamps!\n\n"
                        "For custom placement on OrcaSlicer 2.5.x, right-click your model -> Add Modifier -> Load... "
                        "and pick stamps/FCODE.stl (one-click insertion activates automatically on OrcaSlicer 2.6+)."
                    )
                    ui = getattr(getattr(orca, "host", None), "ui", None)
                    if ui is not None and hasattr(ui, "message_box"):
                        try:
                            ui.message_box("Filament Code Stamp", msg)
                        except Exception:
                            pass
                    return orca.ExecutionResult.success(msg)

                try:
                    pos_xy: tuple[float, float] | None = None
                    model = orca.host.model()
                    if model is not None and model.object_count() > 0:
                        for obj in model.objects():
                            if obj.printable and obj.instance_count() > 0:
                                bb = obj.instance(0).bounding_box()
                                pos_xy = (float(bb.center[0]), float(bb.center[1]))
                                break

                    add_args: dict[str, Any] = {
                        "type": "modifier",
                        "shape": "cube",
                        "size": [24.0, 6.0, 0.6],
                    }
                    if pos_xy is not None:
                        add_args["position"] = [pos_xy[0], pos_xy[1], 0.3]

                    res = tools.call("part_add", add_args)
                    obj_idx = res.get("object")
                    part_idx = res.get("part")
                    if obj_idx is not None and part_idx is not None:
                        tools.call(
                            "object_rename",
                            {"object": obj_idx, "part": part_idx, "name": "FCODE"},
                        )
                    return orca.ExecutionResult.success(
                        "Added FCODE Modifier (24 x 6 x 0.6 mm) at Z = 0."
                    )
                except Exception as exc:
                    err_status = getattr(getattr(orca, "PluginResult", None), "Failed", None)
                    if err_status is not None:
                        return orca.ExecutionResult.failure(
                            err_status,
                            f"Select a single object in Prepare view first ({exc})",
                        )
                    return orca.ExecutionResult.success(f"Could not add FCODE Modifier: {exc}")


        class AddFCodeToAllObjectsCapability(_SCRIPT_BASE):
            """Batch-attach movable FCODE Modifiers to every object on the plate (OrcaSlicer 2.6+)."""

            def get_name(self) -> str:
                return "FCode: Add Stamp to All Objects"

            def execute(self) -> Any:
                tools = getattr(getattr(orca, "host", None), "tools", None)
                if tools is None:
                    msg = (
                        "Auto-Stamp is already active on OrcaSlicer 2.5.x — every object on the plate "
                        "is stamped automatically on layer 1 without adding modifiers.\n\n"
                        "Batch-creating movable FCODE Modifier cubes on all objects activates "
                        "automatically once you upgrade to OrcaSlicer 2.6+ (with orca.host.tools)."
                    )
                    ui = getattr(getattr(orca, "host", None), "ui", None)
                    if ui is not None and hasattr(ui, "message_box"):
                        try:
                            ui.message_box("Filament Code Stamp", msg)
                        except Exception:
                            pass
                    return orca.ExecutionResult.success(msg)

                try:
                    model = orca.host.model()
                    if model is None or model.object_count() == 0:
                        return orca.ExecutionResult.success("No objects on the build plate.")

                    added = 0
                    skipped = 0
                    for idx, obj in enumerate(model.objects()):
                        if not obj.printable or obj.instance_count() == 0:
                            continue
                        if "#nofcode" in (obj.name or "").lower():
                            skipped += 1
                            continue
                        has_fcode = any(
                            v.is_modifier() and parse_modifier_tag(v.name, "FCODE")[0]
                            for v in obj.volumes()
                        )
                        if has_fcode:
                            skipped += 1
                            continue

                        bb = obj.instance(0).bounding_box()
                        cx, cy = float(bb.center[0]), float(bb.center[1])
                        res = tools.call(
                            "part_add",
                            {
                                "object": idx,
                                "type": "modifier",
                                "shape": "cube",
                                "size": [24.0, 6.0, 0.6],
                                "position": [cx, cy, 0.3],
                            },
                        )
                        part_idx = res.get("part")
                        if part_idx is not None:
                            tools.call(
                                "object_rename",
                                {"object": idx, "part": part_idx, "name": "FCODE"},
                            )
                        added += 1

                    return orca.ExecutionResult.success(
                        f"Added FCODE Modifier to {added} object(s) ({skipped} skipped)."
                    )
                except Exception as exc:
                    err_status = getattr(getattr(orca, "PluginResult", None), "Failed", None)
                    if err_status is not None:
                        return orca.ExecutionResult.failure(
                            err_status, f"Batch add failed: {exc}"
                        )
                    return orca.ExecutionResult.success(f"Batch add failed: {exc}")
    else:
        SetupCheckCapability = None
        AddFCodeStampCapability = None
        AddFCodeToAllObjectsCapability = None


    @orca.plugin
    class FilamentCodeStampPlugin(orca.base):
        """OrcaSlicer plugin entry point."""

        def register_capabilities(self) -> None:
            orca.register_capability(FilamentCodeStampCapability)
            if SetupCheckCapability is not None:
                orca.register_capability(SetupCheckCapability)
            if AddFCodeStampCapability is not None:
                orca.register_capability(AddFCodeStampCapability)
            if AddFCodeToAllObjectsCapability is not None:
                orca.register_capability(AddFCodeToAllObjectsCapability)
