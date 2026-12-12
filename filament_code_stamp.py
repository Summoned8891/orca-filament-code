# /// script
# requires-python = ">=3.11"
#
# [tool.orcaslicer.plugin]
# name = "Filament Code Stamp"
# version = "0.5.1"
# description = "Automatically engraves filament identification codes (from Filament Notes, e.g. FCode=\"SPEHS\") onto the first layer with contrasting nozzle direction — zero per-model setup required."
# author = "3Desky"
# license = "MIT"
# homepage = "https://github.com/Summoned8891/orca-filament-code"
# ///
"""Local .py entry wrapper for Filament Code Stamp.

Delegates all implementation to the modular ``orca_filament_code`` package so
contributors work with clean, focused modules while local development installs
(``install_local.bat``) continue to work seamlessly.
"""

from __future__ import annotations

from orca_filament_code import (  # noqa: F401
    DEFAULT_CONFIG,
    FONT_GLYPHS,
    FONT_LABELS,
    PLUGIN_VERSION,
    ModifierBox,
    analyze_modifier_box,
    build_capabilities,
    build_config_ui_html,
    build_frame_segments,
    compose_trs_matrix,
    compute_object_to_print_matrix,
    estimate_stamp_box_size,
    expand_modifier_to_penetrated_faces,
    find_auto_stamp_box,
    find_wall_surface_offset,
    layout_text_segments,
    map_2d_polygon_to_print_xy,
    merge_config,
    orient_side_box_to_wall,
    parse_filament_code,
    parse_modifier_tag,
    register_font,
    register_plugin_with_orca,
    resolve_candidate_extruders,
    resolve_filament_notes_for_extruder,
    resolve_region_filament_code,
    resolve_wall_line_width_mm,
    segment_to_capsule_polygon,
    select_target_layers,
    slice_segments_at_y,
    split_serialized_config_strings,
    transliterate_text,
)

try:
    import orca as _orca  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    _orca = None

if _orca is not None:

    @_orca.plugin
    class FilamentCodeStampPlugin(_orca.base):
        """OrcaSlicer local .py entry point."""

        def register_capabilities(self) -> None:
            register_plugin_with_orca(_orca)
