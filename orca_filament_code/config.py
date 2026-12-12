"""Configuration defaults, safe validation, and Filament Notes / Modifier tag parsers.

All functions in this module are pure Python with zero OrcaSlicer runtime
dependencies so they can be unit-tested offline on any platform.
"""

from __future__ import annotations

import math
import re
from typing import Any

PLUGIN_VERSION = "0.5.3"

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "auto_stamp": "off",  # "off" | "bottom" (can also be overridden per filament via FCodeAuto=bottom/off)
    "char_height_mm": 5.0,  # target character height for Auto-Stamp (mm)
    "min_char_height_mm": 3.5,  # minimum height before Auto-Stamp skips tiny parts
    "notes_key": "FCode",
    "modifier_prefix": "FCODE",
    "quick_primitive": "none",  # "none" | "torus" | "disc" | "cone" | "text"
    "font_style": "stencil",  # registered key in fonts.FONT_GLYPHS
    "stroke_ratio": 0.15,  # fraction of character height
    "min_stroke_mm": 0.45,  # minimum groove width in mm (keeps 0.4mm nozzle legible)
    "depth_mode": "layers",  # "layers" | "mm"
    "depth_layers": 1,
    "depth_mm": 0.25,
    "contrast_infill": True,  # auto-rotate first-layer infill inside stamp rectangle
    "contrast_angle_deg": 0.0,  # infill angle in degrees (0 deg contrasts well with 45 deg bottom)
    "frame_enabled": False,  # optional engraved border groove around the text
    "placement_mode": "auto",  # "auto" | "bottom" | "top" | "side"
    "margin_pct": 12.0,  # inner padding inside modifier bounds (%)
    "letter_spacing": 0.38,  # fraction of glyph width (0.65 * char_height)
    "mirror_bottom": True,
    "missing_code_behavior": "skip",  # "skip" | "fallback"
    "fallback_text": "NO_CODE",
}

_QUICK_PRIMITIVE_PATTERNS: dict[str, str] = {
    "torus": r"^generic[\s_\-]?torus(?:[\s_\-]?\d+)?$",
    "disc": r"^generic[\s_\-]?disc(?:[\s_\-]?\d+)?$",
    "cone": r"^generic[\s_\-]?cone(?:[\s_\-]?\d+)?$",
    "text": r"^(?:text[\s_\-]?shape|text)(?:[\s_\-]?\d+)?$",
}


def _safe_float(value: Any, default: float, lo: float, hi: float) -> float:
    """Parse a finite float within [lo, hi], falling back to ``default`` on invalid input."""
    try:
        parsed = float(value)
        if not math.isfinite(parsed):
            return default
        return max(lo, min(hi, parsed))
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int, lo: int, hi: int) -> int:
    """Parse an integer within [lo, hi], falling back to ``default`` on invalid input."""
    try:
        if isinstance(value, bool):
            return default
        parsed = int(round(float(value)))
        return max(lo, min(hi, parsed))
    except (TypeError, ValueError):
        return default


def merge_config(
    raw: dict[str, Any] | None,
    valid_fonts: set[str] | None = None,
) -> dict[str, Any]:
    """Merge stored capability config with defaults and safely clamp all values.

    Malformed or out-of-range fields fall back to their default value rather
    than raising an exception during slicing.
    """
    cfg = dict(DEFAULT_CONFIG)
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in cfg and value is not None:
                cfg[key] = value

    allowed_fonts = valid_fonts if valid_fonts else {"stencil", "block"}
    cfg["enabled"] = bool(cfg["enabled"])
    cfg["auto_stamp"] = "bottom" if str(cfg["auto_stamp"]).lower() == "bottom" else "off"
    cfg["char_height_mm"] = _safe_float(cfg["char_height_mm"], 5.0, 2.5, 30.0)
    cfg["min_char_height_mm"] = _safe_float(
        cfg["min_char_height_mm"], 3.5, 2.0, cfg["char_height_mm"]
    )
    cfg["notes_key"] = str(cfg["notes_key"]).strip() or "FCode"
    cfg["modifier_prefix"] = str(cfg["modifier_prefix"]).strip() or "FCODE"
    qp = str(cfg["quick_primitive"]).lower()
    cfg["quick_primitive"] = qp if qp in {"none", "torus", "disc", "cone", "text"} else "none"
    font_key = str(cfg["font_style"]).lower()
    cfg["font_style"] = font_key if font_key in allowed_fonts else "stencil"
    cfg["stroke_ratio"] = _safe_float(cfg["stroke_ratio"], 0.15, 0.08, 0.35)
    cfg["min_stroke_mm"] = _safe_float(cfg["min_stroke_mm"], 0.45, 0.20, 2.0)
    cfg["depth_mode"] = "mm" if str(cfg["depth_mode"]).lower() == "mm" else "layers"
    cfg["depth_layers"] = _safe_int(cfg["depth_layers"], 1, 1, 20)
    cfg["depth_mm"] = _safe_float(cfg["depth_mm"], 0.25, 0.08, 5.0)
    cfg["contrast_infill"] = bool(cfg["contrast_infill"])
    cfg["contrast_angle_deg"] = _safe_float(cfg["contrast_angle_deg"], 0.0, -360.0, 360.0) % 180.0
    cfg["frame_enabled"] = bool(cfg["frame_enabled"])
    mode = str(cfg["placement_mode"]).lower()
    cfg["placement_mode"] = mode if mode in {"auto", "bottom", "top", "side"} else "auto"
    cfg["margin_pct"] = _safe_float(cfg["margin_pct"], 12.0, 0.0, 40.0)
    cfg["letter_spacing"] = _safe_float(cfg["letter_spacing"], 0.38, 0.05, 1.0)
    cfg["mirror_bottom"] = bool(cfg["mirror_bottom"])
    cfg["missing_code_behavior"] = (
        "fallback" if str(cfg["missing_code_behavior"]).lower() == "fallback" else "skip"
    )
    cfg["fallback_text"] = str(cfg["fallback_text"]).strip()
    return cfg


def split_serialized_config_strings(raw: Any) -> list[str]:
    """Parse OrcaSlicer's serialized ``ConfigOptionStrings`` value into a list of strings.

    In OrcaSlicer, ``config_value("filament_notes")`` returns a single semicolon-delimited
    string where entries containing quotes/semicolons/newlines are wrapped in double quotes
    with C-style escapes (``\\"``, ``\\\\``, ``\\n``).
    """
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
                escape_map = {'"': '"', "\\": "\\", "n": "\n", "r": "\r", "t": "\t"}
                buf.append(escape_map.get(nxt, nxt))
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
    """Extract a filament code from OrcaSlicer ``filament_notes``.

    Supports: ``FCode="SPEHS"``, ``FCode='SPEHS'``, ``FCode=SPEHS``, ``FCode: SPEHS``
    (case-insensitive, anywhere inside multiline notes).
    """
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


def parse_auto_stamp_override(notes: str | None) -> str | None:
    """Extract an optional per-filament Auto-Stamp override from ``filament_notes``.

    Supports ``FCodeAuto=bottom``, ``FCodeAuto=on``, ``FCodeAuto=1``, ``FCodeAuto=true``
    (returns ``"bottom"``) and ``FCodeAuto=off``, ``FCodeAuto=0``, ``FCodeAuto=false``
    (returns ``"off"``). Returns ``None`` when absent.
    """
    if not notes:
        return None
    normalized = str(notes).replace('\\"', '"').replace("\\n", "\n")
    match = re.search(
        r'(?<![A-Za-z0-9_])FCodeAuto\s*[:=]\s*["\']?(bottom|on|off|true|false|1|0)["\']?',
        normalized,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    val = match.group(1).lower()
    if val in ("bottom", "on", "true", "1"):
        return "bottom"
    if val in ("off", "false", "0"):
        return "off"
    return None


def parse_modifier_tag(
    volume_name: str,
    prefix: str = "FCODE",
    quick_primitive: str = "none",
) -> tuple[bool, str | None, str | None]:
    """Check if a ModelVolume name matches the stamp modifier naming convention.

    Automatically strips mesh extensions (``.stl``, ``.3mf``, ``.obj``, ``.step``,
    ``.stp``) and preserves hyphens/dots in literal text overrides (e.g.
    ``FCODE:bottom:REV-2`` -> ``(True, "bottom", "REV-2")``).
    """
    name = (volume_name or "").strip()
    if not name:
        return (False, None, None)
    name = re.sub(r"\.(?:stl|3mf|obj|step|stp)$", "", name, flags=re.IGNORECASE)

    qp_pattern = _QUICK_PRIMITIVE_PATTERNS.get((quick_primitive or "none").lower())
    if qp_pattern and re.match(qp_pattern, name, flags=re.IGNORECASE):
        return (True, None, None)

    clean_prefix = re.escape(prefix.strip())
    match = re.match(rf"^{clean_prefix}(?:$|[\s_\-:]+(.*)$)", name, flags=re.IGNORECASE)
    if not match:
        return (False, None, None)
    rest = (match.group(1) or "").strip()
    if not rest:
        return (True, None, None)

    # Split placement keyword from optional literal text override while preserving '-' in text
    head_match = re.match(
        r"^(bottom|top|side|auto|off)(?:$|[:\s_]+(.*)$)", rest, flags=re.IGNORECASE
    )
    if head_match:
        placement_override = head_match.group(1).lower()
        tail = (head_match.group(2) or "").strip()
        text_override = tail if (tail and placement_override != "off") else None
        return (True, placement_override, text_override)

    return (True, None, None)
