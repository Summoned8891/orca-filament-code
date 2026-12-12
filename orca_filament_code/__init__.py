"""Filament Code Stamp — OrcaSlicer 2.5+ Python plugin package.

This package entry point is imported directly when installed as a ``.whl``
package (via Orca Cloud / Plugin Hub or *Plugins -> Install plugin*).
"""

from __future__ import annotations

from .config import (
    DEFAULT_CONFIG,
    PLUGIN_VERSION,
    merge_config,
    parse_auto_stamp_override,
    parse_filament_code,
    parse_modifier_tag,
    split_serialized_config_strings,
)
from .fonts import (
    FONT_GLYPHS,
    FONT_LABELS,
    GLYPH_ASPECT,
    build_frame_segments,
    estimate_stamp_box_size,
    layout_text_segments,
    register_font,
    segment_to_capsule_polygon,
    slice_segments_at_y,
    transliterate_text,
)
from .geometry import (
    ModifierBox,
    analyze_modifier_box,
    compose_trs_matrix,
    compute_object_to_print_matrix,
    expand_modifier_to_penetrated_faces,
    find_auto_stamp_box,
    find_wall_surface_offset,
    map_2d_polygon_to_print_xy,
    orient_side_box_to_wall,
)
from .pipeline import (
    build_capabilities,
    register_plugin_with_orca,
    resolve_candidate_extruders,
    resolve_filament_notes_for_extruder,
    resolve_region_filament_code,
    resolve_wall_line_width_mm,
    select_target_layers,
)
from .ui import build_config_ui_html

__version__ = PLUGIN_VERSION

__all__ = [
    "DEFAULT_CONFIG",
    "FONT_GLYPHS",
    "FONT_LABELS",
    "GLYPH_ASPECT",
    "ModifierBox",
    "PLUGIN_VERSION",
    "__version__",
    "analyze_modifier_box",
    "build_capabilities",
    "build_config_ui_html",
    "build_frame_segments",
    "compose_trs_matrix",
    "compute_object_to_print_matrix",
    "estimate_stamp_box_size",
    "expand_modifier_to_penetrated_faces",
    "find_auto_stamp_box",
    "find_wall_surface_offset",
    "layout_text_segments",
    "map_2d_polygon_to_print_xy",
    "merge_config",
    "orient_side_box_to_wall",
    "parse_auto_stamp_override",
    "parse_filament_code",
    "parse_modifier_tag",
    "register_font",
    "register_plugin_with_orca",
    "resolve_candidate_extruders",
    "resolve_filament_notes_for_extruder",
    "resolve_region_filament_code",
    "resolve_wall_line_width_mm",
    "segment_to_capsule_polygon",
    "select_target_layers",
    "slice_segments_at_y",
    "split_serialized_config_strings",
    "transliterate_text",
]

try:
    import orca as _orca  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    _orca = None

if _orca is not None:

    @_orca.plugin
    class FilamentCodeStampPlugin(_orca.base):
        """OrcaSlicer wheel plugin entry point."""

        def register_capabilities(self) -> None:
            register_plugin_with_orca(_orca)
