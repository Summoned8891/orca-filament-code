"""OrcaSlicer slicing pipeline & script capability bindings.

Hooks into:
- ``Step.posSlice``: carves filament code stencils into layer slices.
- ``Step.posPrepareInfill``: splits layer-0 ``fill_surfaces`` to apply a
  contrasting nozzle travel direction (``Surface.bridge_angle``) inside the
  stamp rectangle.
- Script capabilities: ``FCode: Setup Check``, ``Add FCODE Stamp``, and
  ``FCode: Add Stamp to All Objects`` (with automatic 2.6+ ``orca.host.tools``
  detection).
"""

from __future__ import annotations

import contextlib
import logging
import math
import re
from collections.abc import Sequence
from typing import Any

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
    build_frame_segments,
    layout_text_segments,
    segment_to_capsule_polygon,
    slice_segments_at_y,
)
from .geometry import (
    ModifierBox,
    compose_trs_matrix,
    compute_object_to_print_matrix,
    expand_modifier_to_penetrated_faces,
    find_auto_stamp_box,
    find_wall_surface_offset,
    map_2d_polygon_to_print_xy,
    mat4_mul,
    mat4_point,
    orient_side_box_to_wall,
)
from .ui import build_config_ui_html

logger = logging.getLogger("filament_code_stamp")

# Shared runtime snapshot of the latest merged config for companion script capabilities
_LAST_ACTIVE_CONFIG: dict[str, Any] = dict(DEFAULT_CONFIG)


# ---------------------------------------------------------------------------
# OrcaSlicer Config & Geometry Helpers
# ---------------------------------------------------------------------------


def resolve_wall_line_width_mm(ctx: Any, fallback: float = 0.42) -> float:
    """Resolve outer wall line width in mm from SlicingPipelineContext.

    Handles both semicolon- and comma-delimited ``nozzle_diameter`` values
    (e.g. ``"0.6,0.6"`` on multi-extruder printers) as well as percentage widths.
    """
    nozzle = 0.4
    try:
        raw_n = ctx.config_value("nozzle_diameter")
        if raw_n is not None:
            tokens = [t.strip() for t in re.split(r"[;,]+", str(raw_n)) if t.strip()]
            if tokens:
                val = float(tokens[0])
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


def resolve_filament_notes_for_extruder(ctx: Any, extruder_1based: int) -> str | None:
    """Read ``filament_notes`` for a 1-based extruder index. Returns ``None`` if out of range."""
    raw = ctx.config_value("filament_notes")
    entries = split_serialized_config_strings(raw)
    if not entries:
        return None
    idx = extruder_1based - 1
    if 0 <= idx < len(entries):
        return entries[idx]
    return None


def resolve_candidate_extruders(
    region: Any,
    print_object: Any,
    model_obj: Any = None,
) -> list[int]:
    """Return ordered unique 1-based extruder candidates for a LayerRegion.

    - On multi-material objects (``materials_count() > 1``), checks the region's
      own filament settings first so each color region gets its own FCode.
    - On single-material objects, prioritizes the parent object / model-part
      extruder so a Z=0 Modifier with ``extruder=0`` (default) does not fall
      back to slot 1 when the object prints on slot 3.
    """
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

    def _collect_region() -> None:
        if region is None:
            return
        for key in ("solid_infill_filament", "wall_filament", "sparse_infill_filament", "extruder"):
            with contextlib.suppress(Exception):
                _add(region.config_value(key))

    def _collect_object() -> None:
        if print_object is not None:
            for key in ("extruder", "solid_infill_filament", "wall_filament"):
                with contextlib.suppress(Exception):
                    _add(print_object.config_value(key))
        if model_obj is not None:
            with contextlib.suppress(Exception):
                _add(model_obj.config_value("extruder"))
            try:
                for vol in model_obj.volumes():
                    if vol.is_model_part():
                        _add(vol.extruder_id())
            except Exception:
                pass

    is_multi_material = False
    if model_obj is not None:
        with contextlib.suppress(Exception):
            is_multi_material = int(model_obj.materials_count()) > 1

    if is_multi_material:
        _collect_region()
        _collect_object()
    else:
        _collect_object()
        _collect_region()

    if not candidates:
        candidates.append(1)
    return candidates


def resolve_region_filament_code(
    ctx: Any,
    region: Any,
    print_object: Any,
    model_obj: Any,
    notes_key: str,
) -> str | None:
    """Resolve the FCode string for a LayerRegion across candidate extruders."""
    for extruder in resolve_candidate_extruders(region, print_object, model_obj):
        notes = resolve_filament_notes_for_extruder(ctx, extruder)
        code = parse_filament_code(notes, notes_key)
        if code:
            return code
    return None


def select_target_layers(
    layers: Sequence[Any],
    box: ModifierBox,
    cfg: dict[str, Any],
) -> list[int]:
    """Return sorted layer indices to engrave for a ModifierBox (raft-safe via ``slice_z``)."""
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

    # Top placement: use object-local slice_z so rafts do not shift Z bounds
    overlapping = [
        i
        for i, layer in enumerate(layers)
        if (box.z_min - 0.05) <= float(layer.slice_z) <= (box.z_max + 0.05)
    ]
    if not overlapping:
        overlapping = [len(layers) - 1]
    if depth_mode == "layers":
        return overlapping[-depth_layers:]
    z_top = float(layers[overlapping[-1]].slice_z) + 0.5 * float(layers[overlapping[-1]].height)
    z_floor = z_top - depth_mm - 0.01
    chosen = [
        i
        for i in overlapping
        if (float(layers[i].slice_z) + 0.5 * float(layers[i].height)) >= z_floor
    ]
    return chosen or [overlapping[-1]]


def _to_scaled_expolygon(orca_mod: Any, poly_mm: Sequence[tuple[float, float]], scale_inv: float) -> Any:
    pts = [
        orca_mod.host.Point(int(round(x * scale_inv)), int(round(y * scale_inv)))
        for (x, y) in poly_mm
    ]
    poly = orca_mod.host.Polygon()
    for pt in pts:
        poly.append(pt)
    if poly.is_clockwise():
        poly.make_counter_clockwise()
    return orca_mod.host.ExPolygon(poly, [])


def _box_rect_xy_mm(box: ModifierBox, expand_mm: float = 0.0) -> list[tuple[float, float]]:
    hw = 0.5 * box.size_u + expand_mm
    hh = 0.5 * box.size_v + expand_mm
    return map_2d_polygon_to_print_xy([(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)], box)


def _subtract_cutouts_from_region(
    orca_mod: Any, layer_region: Any, cutouts: Sequence[Any]
) -> bool:
    """Subtract ExPolygon cutouts from ``LayerRegion.slices`` while preserving Surface metadata."""
    if not cutouts:
        return False
    surfaces = list(layer_region.slices.surfaces)
    if not surfaces:
        return False

    new_surfaces: list[Any] = []
    changed = False
    for surf in surfaces:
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
            s_new = orca_mod.host.Surface(surf.surface_type, exp)
            s_new.thickness = getattr(surf, "thickness", -1.0)
            s_new.bridge_angle = getattr(surf, "bridge_angle", -1.0)
            s_new.extra_perimeters = getattr(surf, "extra_perimeters", 0)
            new_surfaces.append(s_new)

    if changed:
        layer_region.slices.set(new_surfaces)
    return changed


def _union_expolygons(exps: Sequence[Any]) -> list[Any]:
    """Merge touching or overlapping ExPolygons into clean disjoint ExPolygons."""
    merged: list[Any] = []
    for item in exps:
        if item.area() <= 0:
            continue
        if not merged or not hasattr(item, "union_ex"):
            merged.append(item)
            continue
        pending = [item]
        next_merged: list[Any] = []
        for existing in merged:
            absorbed = False
            new_pending: list[Any] = []
            for cand in pending:
                u = existing.union_ex(cand)
                if len(u) == 1:
                    existing = u[0]
                    absorbed = True
                else:
                    new_pending.append(cand)
            if absorbed:
                new_pending.append(existing)
            else:
                next_merged.append(existing)
            pending = new_pending
        next_merged.extend(pending)
        merged = next_merged
    return merged


def _merge_surfaces_into_region(
    orca_mod: Any,
    target_region: Any,
    extra_surfaces: Sequence[Any],
) -> None:
    """Append surfaces to ``target_region.slices`` and union touching ExPolygons to avoid seams."""
    if not extra_surfaces:
        return
    all_surfs = list(target_region.slices.surfaces) + list(extra_surfaces)
    grouped: dict[Any, list[Any]] = {}
    meta_by_type: dict[Any, Any] = {}
    for surf in all_surfs:
        st = surf.surface_type
        grouped.setdefault(st, []).append(surf.expolygon)
        if st not in meta_by_type:
            meta_by_type[st] = surf

    merged_surfaces: list[Any] = []
    for st, exps in grouped.items():
        ref = meta_by_type[st]
        for exp in _union_expolygons(exps):
            s_new = orca_mod.host.Surface(st, exp)
            s_new.thickness = getattr(ref, "thickness", -1.0)
            s_new.bridge_angle = getattr(ref, "bridge_angle", -1.0)
            s_new.extra_perimeters = getattr(ref, "extra_perimeters", 0)
            merged_surfaces.append(s_new)
    target_region.slices.set(merged_surfaces)


def _find_inlay_and_host_regions(
    layer_regions: Sequence[Any],
    inlay_extruder: int,
) -> tuple[Any | None, Any | None]:
    """Locate the inlay (modifier filament) and host (parent filament) LayerRegions."""
    inlay_reg = None
    host_reg = None
    for reg in layer_regions:
        reg_ext: int | None = None
        for key in ("extruder", "wall_filament", "solid_infill_filament"):
            with contextlib.suppress(Exception):
                val = reg.config_value(key)
                if val is not None:
                    parsed = int(str(val).strip())
                    if parsed >= 1:
                        reg_ext = parsed
                        break
        if reg_ext == inlay_extruder and inlay_reg is None:
            inlay_reg = reg
        elif host_reg is None:
            host_reg = reg
    return inlay_reg, host_reg


def _return_footprint_to_host(
    orca_mod: Any,
    inlay_region: Any,
    host_region: Any,
    footprint_exp: Any,
) -> bool:
    """Return any inlay-region slices inside ``footprint_exp`` back to ``host_region`` (seam-free)."""
    inlay_surfaces = list(inlay_region.slices.surfaces)
    if not inlay_surfaces:
        return False

    keep_inlay: list[Any] = []
    returned_bg: list[Any] = []
    changed = False

    for surf in inlay_surfaces:
        base_exp = surf.expolygon
        inside = [e for e in base_exp.intersection_ex(footprint_exp) if e.area() > 0]
        if not inside:
            keep_inlay.append(surf)
            continue
        changed = True
        for exp in inside:
            s_bg = orca_mod.host.Surface(surf.surface_type, exp)
            s_bg.thickness = getattr(surf, "thickness", -1.0)
            s_bg.bridge_angle = getattr(surf, "bridge_angle", -1.0)
            s_bg.extra_perimeters = getattr(surf, "extra_perimeters", 0)
            returned_bg.append(s_bg)
        for exp in base_exp.diff_ex(footprint_exp):
            if exp.area() > 0:
                s_keep = orca_mod.host.Surface(surf.surface_type, exp)
                s_keep.thickness = getattr(surf, "thickness", -1.0)
                s_keep.bridge_angle = getattr(surf, "bridge_angle", -1.0)
                s_keep.extra_perimeters = getattr(surf, "extra_perimeters", 0)
                keep_inlay.append(s_keep)

    if not changed:
        return False

    inlay_region.slices.set(keep_inlay)
    _merge_surfaces_into_region(orca_mod, host_region, returned_bg)
    return True


def _apply_inlay_split(
    orca_mod: Any,
    inlay_region: Any,
    host_region: Any,
    cutouts: Sequence[Any],
    footprint_exp: Any | None = None,
) -> bool:
    """Turn a secondary-filament Modifier region into a flush, seam-free two-color text inlay.

    1. Unions overlapping stroke capsules into clean disjoint letter polygons.
    2. Keeps ``inlay_region`` = ``(B ∩ merged_cutouts)`` (plus any parts outside ``footprint_exp``).
    3. Unions ``(B \\ merged_cutouts)`` seamlessly back into ``host_region`` (no perimeter seams).
    """
    if not cutouts:
        return False
    inlay_surfaces = list(inlay_region.slices.surfaces)
    if not inlay_surfaces:
        return False

    merged_cutouts = _union_expolygons(cutouts)
    if not merged_cutouts:
        return False

    keep_inlay: list[Any] = []
    bg_surfaces: list[Any] = []
    changed = False

    for surf in inlay_surfaces:
        base_exp = surf.expolygon
        if footprint_exp is not None:
            work_exps = [e for e in base_exp.intersection_ex(footprint_exp) if e.area() > 0]
            outside_exps = [e for e in base_exp.diff_ex(footprint_exp) if e.area() > 0]
            if not work_exps:
                keep_inlay.append(surf)
                continue
            for exp in outside_exps:
                s_out = orca_mod.host.Surface(surf.surface_type, exp)
                s_out.thickness = getattr(surf, "thickness", -1.0)
                s_out.bridge_angle = getattr(surf, "bridge_angle", -1.0)
                s_out.extra_perimeters = getattr(surf, "extra_perimeters", 0)
                keep_inlay.append(s_out)
        else:
            work_exps = [base_exp]

        # Intersect modifier footprint with unioned letter strokes
        raw_letters: list[Any] = []
        for w_exp in work_exps:
            for cutout in merged_cutouts:
                for hit in w_exp.intersection_ex(cutout):
                    if hit.area() > 0:
                        raw_letters.append(hit)

        for exp in _union_expolygons(raw_letters):
            s_let = orca_mod.host.Surface(surf.surface_type, exp)
            s_let.thickness = getattr(surf, "thickness", -1.0)
            s_let.bridge_angle = getattr(surf, "bridge_angle", -1.0)
            s_let.extra_perimeters = getattr(surf, "extra_perimeters", 0)
            keep_inlay.append(s_let)
            changed = True

        # Subtract unioned letter strokes to recover surrounding background for host_region
        bg_exps = list(work_exps)
        for cutout in merged_cutouts:
            next_bg: list[Any] = []
            for exp in bg_exps:
                next_bg.extend(exp.diff_ex(cutout))
            bg_exps = next_bg
            if not bg_exps:
                break
        for exp in bg_exps:
            if exp.area() > 0:
                s_bg = orca_mod.host.Surface(surf.surface_type, exp)
                s_bg.thickness = getattr(surf, "thickness", -1.0)
                s_bg.bridge_angle = getattr(surf, "bridge_angle", -1.0)
                s_bg.extra_perimeters = getattr(surf, "extra_perimeters", 0)
                bg_surfaces.append(s_bg)

    if not changed:
        return False

    inlay_region.slices.set(keep_inlay)
    _merge_surfaces_into_region(orca_mod, host_region, bg_surfaces)
    return True


def _apply_contrast_infill_angle(
    orca_mod: Any, layer_region: Any, rect_exp: Any, angle_rad: float
) -> bool:
    """Split ``fill_surfaces`` along ``rect_exp`` and assign ``bridge_angle`` inside."""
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
        for o_exp in exp.diff_ex(rect_exp):
            s_out = orca_mod.host.Surface(surf.surface_type, o_exp)
            s_out.thickness = surf.thickness
            s_out.bridge_angle = surf.bridge_angle
            new_surfaces.append(s_out)
        for i_exp in inside:
            s_in = orca_mod.host.Surface(surf.surface_type, i_exp)
            s_in.thickness = surf.thickness
            s_in.bridge_angle = angle_rad
            new_surfaces.append(s_in)

    if changed:
        layer_region.fill_surfaces.set(new_surfaces)
    return changed


def _show_ui_message(orca_mod: Any, title: str, msg: str) -> None:
    ui = getattr(getattr(orca_mod, "host", None), "ui", None)
    if ui is not None and hasattr(ui, "message_box"):
        with contextlib.suppress(Exception):
            ui.message_box(title, msg)


def _make_failure_result(orca_mod: Any, msg: str) -> Any:
    err_status = getattr(getattr(orca_mod, "PluginResult", None), "Failed", None)
    if err_status is not None:
        return orca_mod.ExecutionResult.failure(err_status, msg)
    return orca_mod.ExecutionResult.success(msg)


# ---------------------------------------------------------------------------
# OrcaSlicer Capability Factory (works with live `orca` or unit-test mock)
# ---------------------------------------------------------------------------


def build_capabilities(orca_mod: Any) -> tuple[type, type | None, type | None, type | None]:
    """Construct capability classes bound to the given ``orca`` module (real or mocked)."""

    class FilamentCodeStampCapability(orca_mod.slicing.SlicingPipelineCapabilityBase):
        """Slicing pipeline capability: carves codes at posSlice and sets contrast infill at posPrepareInfill."""

        def __init__(self) -> None:
            super().__init__()
            # Maps PrintObject id -> list of (rect_xy_mm, angle_rad) kept across re-infill passes
            self._contrast_patches: dict[int, list[tuple[list[tuple[float, float]], float]]] = {}

        def get_name(self) -> str:
            return "Filament Code Stamp"

        def has_config_ui(self) -> bool:
            return True

        def get_config_ui(self) -> str:
            return build_config_ui_html()

        def get_default_config(self) -> dict[str, Any]:
            return dict(DEFAULT_CONFIG)

        def execute(self, ctx: Any) -> Any:
            try:
                cfg = merge_config(self.get_config(), valid_fonts=set(FONT_GLYPHS))
                _LAST_ACTIVE_CONFIG.update(cfg)
                if not cfg["enabled"]:
                    return orca_mod.ExecutionResult.success()

                if ctx.step == orca_mod.slicing.Step.posSlice:
                    return self._execute_pos_slice(ctx, cfg)
                if ctx.step == orca_mod.slicing.Step.posPrepareInfill:
                    return self._execute_pos_prepare_infill(ctx, cfg)
                return orca_mod.ExecutionResult.success()
            except Exception:
                logger.exception("Filament Code Stamp: unexpected error during slicing step.")
                return orca_mod.ExecutionResult.success()

        def _execute_pos_slice(self, ctx: Any, cfg: dict[str, Any]) -> Any:
            print_obj = ctx.object
            if print_obj is None:
                return orca_mod.ExecutionResult.success()

            obj_id = int(print_obj.id())
            self._contrast_patches.pop(obj_id, None)

            model_obj = print_obj.model_object()
            if model_obj is None or "#nofcode" in (model_obj.name or "").lower():
                return orca_mod.ExecutionResult.success()

            layers = list(print_obj.layers())
            if not layers:
                return orca_mod.ExecutionResult.success()

            # Use object-local slice_z so rafts never offset top/bottom detection
            obj_z_max = float(layers[-1].slice_z) + 0.5 * float(layers[-1].height)
            scale_inv = 1.0 / float(orca_mod.slicing.unscale(1))
            obj_trafo = compute_object_to_print_matrix(model_obj, print_obj, scale_inv)

            def _make_layer_contains(layer_index: int) -> Any:
                layer_exps = [
                    surf.expolygon
                    for reg in layers[layer_index].regions()
                    for surf in reg.slices.surfaces
                ]

                def _contains(x_mm: float, y_mm: float) -> bool:
                    if not layer_exps:
                        return False
                    pt = orca_mod.host.Point(
                        int(round(x_mm * scale_inv)), int(round(y_mm * scale_inv))
                    )
                    return any(exp.contains(pt) for exp in layer_exps)

                return _contains

            contains_bottom = _make_layer_contains(0)
            contains_top = _make_layer_contains(len(layers) - 1)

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
                world_m = mat4_mul(obj_trafo, vol_matrix)
                mid_z = mat4_point(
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

                # Probe one layer above the modifier's top to detect stepped top shelves
                top_z = max(
                    mat4_point(world_m, (ix, iy, iz))[2]
                    for ix in (bbox.min[0], bbox.max[0])
                    for iy in (bbox.min[1], bbox.max[1])
                    for iz in (bbox.min[2], bbox.max[2])
                )
                above_indices = [
                    idx for idx, lyr in enumerate(layers) if float(lyr.slice_z) > top_z + 0.05
                ]
                contains_above_top = (
                    _make_layer_contains(above_indices[0]) if above_indices else None
                )

                expanded = expand_modifier_to_penetrated_faces(
                    name=vol.name,
                    local_min=bbox.min,
                    local_max=bbox.max,
                    vol_matrix=vol_matrix,
                    obj_trafo=obj_trafo,
                    obj_z_max=obj_z_max,
                    contains_bottom_xy=contains_bottom,
                    contains_top_xy=contains_top,
                    contains_mid_xy=contains_mid,
                    contains_above_top_xy=contains_above_top,
                    placement_mode=cfg["placement_mode"],
                    placement_override=place_override,
                    text_override=text_override,
                )
                # Detect if the user assigned a distinct filament slot to the FCODE modifier
                # (e.g. object = slot 3, FCODE modifier = slot 1 -> flush two-color text inlay!)
                mod_extruder = 0
                with contextlib.suppress(Exception):
                    mod_extruder = int(vol.extruder_id())
                obj_extruders = resolve_candidate_extruders(None, print_obj, model_obj)
                primary_obj_ext = obj_extruders[0] if obj_extruders else 1
                inlay_ext = mod_extruder if (mod_extruder >= 1 and mod_extruder != primary_obj_ext) else None
                if inlay_ext is not None:
                    from dataclasses import replace as _dc_replace

                    expanded = [_dc_replace(b, inlay_extruder=inlay_ext) for b in expanded]
                modifiers.extend(expanded)

            if disabled_by_modifier:
                return orca_mod.ExecutionResult.success()

            # Optional Auto-Stamp on layer 0 when no explicit FCODE modifier is present.
            # Off by default; can be enabled globally in Config UI or per filament via
            # `FCodeAuto=bottom` (or disabled per filament via `FCodeAuto=off`) in Notes.
            if not modifiers:
                l0_regions = list(layers[0].regions())
                auto_mode = cfg["auto_stamp"]
                for reg in l0_regions:
                    for ext in resolve_candidate_extruders(reg, print_obj, model_obj):
                        note_auto = parse_auto_stamp_override(
                            resolve_filament_notes_for_extruder(ctx, ext)
                        )
                        if note_auto is not None:
                            auto_mode = note_auto
                            break
                    if auto_mode != cfg["auto_stamp"]:
                        break

                if auto_mode == "bottom":
                    auto_text: str | None = None
                    for reg in l0_regions:
                        auto_text = resolve_region_filament_code(
                            ctx, reg, print_obj, model_obj, cfg["notes_key"]
                        )
                        if auto_text:
                            break
                    if not auto_text and cfg["missing_code_behavior"] == "fallback" and cfg["fallback_text"]:
                        auto_text = cfg["fallback_text"]

                    if auto_text:
                        pbb = print_obj.bounding_box()
                        bbox_mm = (
                            float(pbb[0]) / scale_inv,
                            float(pbb[1]) / scale_inv,
                            float(pbb[2]) / scale_inv,
                            float(pbb[3]) / scale_inv,
                        )
                        auto_box = find_auto_stamp_box(
                            bbox_mm,
                            contains_bottom,
                            auto_text,
                            char_height_mm=cfg["char_height_mm"],
                            min_char_height_mm=cfg["min_char_height_mm"],
                            letter_spacing=cfg["letter_spacing"],
                            margin_pct=cfg["margin_pct"],
                        )
                        if auto_box is not None:
                            modifiers.append(auto_box)

            if not modifiers:
                return orca_mod.ExecutionResult.success()

            stamped_count = 0
            modified_layer_indices: set[int] = set()
            contrast_patches: list[tuple[list[tuple[float, float]], float]] = []
            line_w = resolve_wall_line_width_mm(ctx, fallback=0.42)
            # Track inlay modifiers so non-letter / interior layers return cleanly to host filament
            inlay_letter_layers: dict[int, set[int]] = {}
            inlay_footprints: dict[int, list[Any]] = {}

            for box in modifiers:
                target_layers = select_target_layers(layers, box, cfg)
                if not target_layers:
                    continue

                mod_footprint_exp: Any | None = None
                if box.inlay_extruder is not None:
                    # XY footprint of this modifier box (expanded slightly for boundary safety)
                    if box.placement in ("bottom", "top"):
                        fp_poly = _box_rect_xy_mm(box, expand_mm=0.25)
                    else:
                        hu = 0.5 * box.size_u + 0.25
                        hn = 0.5 * box.size_n + 0.25
                        cx, cy = box.center[0], box.center[1]
                        ux, uy = box.axis_u[0], box.axis_u[1]
                        nx, ny = box.axis_n[0], box.axis_n[1]
                        fp_poly = [
                            (cx - hu * ux - hn * nx, cy - hu * uy - hn * ny),
                            (cx + hu * ux - hn * nx, cy + hu * uy - hn * ny),
                            (cx + hu * ux + hn * nx, cy + hu * uy + hn * ny),
                            (cx - hu * ux + hn * nx, cy - hu * uy + hn * ny),
                        ]
                    mod_footprint_exp = _to_scaled_expolygon(orca_mod, fp_poly, scale_inv)
                    inlay_footprints.setdefault(box.inlay_extruder, []).append(mod_footprint_exp)

                side_wall_t: float | None = box.wall_t_offset
                side_depth_mm: float = float(cfg["depth_mm"])
                if box.placement == "side":
                    if cfg["depth_mode"] == "layers":
                        side_depth_mm = max(0.25, float(cfg["depth_layers"]) * line_w)
                    if side_wall_t is None:
                        mid_idx = target_layers[len(target_layers) // 2]
                        mid_contains = _make_layer_contains(mid_idx)
                        box = orient_side_box_to_wall(box, mid_contains)
                        side_wall_t = find_wall_surface_offset(box, mid_contains)

                for layer_idx in target_layers:
                    layer = layers[layer_idx]
                    layer_changed = False
                    layer_regions = list(layer.regions())

                    # Two-color flush inlay mode: when the FCODE modifier uses a different filament
                    # slot than the parent object, keep only unioned, printable-width letters in
                    # inlay_reg and union the surrounding background back into host_reg.
                    if box.inlay_extruder is not None and len(layer_regions) >= 2:
                        inlay_reg, host_reg = _find_inlay_and_host_regions(
                            layer_regions, box.inlay_extruder
                        )
                        if inlay_reg is not None and host_reg is not None:
                            text = box.text_override
                            if not text:
                                # Always identify the parent object's filament (not the inlay color!)
                                text = resolve_region_filament_code(
                                    ctx, host_reg, print_obj, model_obj, cfg["notes_key"]
                                )
                            if not text and cfg["missing_code_behavior"] == "fallback" and cfg["fallback_text"]:
                                text = cfg["fallback_text"]
                            if text:
                                mirror_x = box.placement == "bottom" and cfg["mirror_bottom"]
                                # Positive inlay strokes need >= ~1.55x line width so OrcaSlicer's
                                # wall generator does not drop thin positive letter islands.
                                inlay_min_stroke = max(float(cfg["min_stroke_mm"]), 1.55 * line_w)
                                segments, stroke_w = layout_text_segments(
                                    text,
                                    box.size_u,
                                    box.size_v,
                                    font_style=cfg["font_style"],
                                    margin_pct=cfg["margin_pct"],
                                    letter_spacing=cfg["letter_spacing"],
                                    stroke_ratio=cfg["stroke_ratio"],
                                    min_stroke_mm=inlay_min_stroke,
                                    mirror_x=mirror_x,
                                )
                                cutouts: list[Any] = []
                                if segments and box.placement in ("bottom", "top"):
                                    for p0, p1 in segments:
                                        poly_2d = segment_to_capsule_polygon(p0, p1, stroke_w)
                                        poly_xy = map_2d_polygon_to_print_xy(poly_2d, box)
                                        cutouts.append(_to_scaled_expolygon(orca_mod, poly_xy, scale_inv))
                                elif segments:
                                    local_v = float(layer.slice_z) - box.center[2]
                                    intervals = slice_segments_at_y(segments, stroke_w, local_v)
                                    # Side-wall positive inlay needs >= 2 wall loops deep (~0.86 mm)
                                    inlay_side_depth = max(side_depth_mm, 2.05 * line_w)
                                    n_in = (
                                        (side_wall_t - inlay_side_depth)
                                        if side_wall_t is not None
                                        else -min(0.5 * box.size_n, inlay_side_depth)
                                    )
                                    n_out = (
                                        (side_wall_t + 0.35)
                                        if side_wall_t is not None
                                        else min(0.5 * box.size_n, inlay_side_depth)
                                    )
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
                                        cutouts.append(_to_scaled_expolygon(orca_mod, rect_xy, scale_inv))
                                if cutouts and _apply_inlay_split(
                                    orca_mod, inlay_reg, host_reg, cutouts, mod_footprint_exp
                                ):
                                    layer_changed = True
                                    stamped_count += 1
                                    modified_layer_indices.add(layer_idx)
                                    inlay_letter_layers.setdefault(box.inlay_extruder, set()).add(layer_idx)
                                    continue
                                if not cutouts and mod_footprint_exp is not None:
                                    # Margin layer with no letters (e.g. above/below side-wall text):
                                    # return modifier area to host filament so no stray color stripe prints
                                    if _return_footprint_to_host(
                                        orca_mod, inlay_reg, host_reg, mod_footprint_exp
                                    ):
                                        modified_layer_indices.add(layer_idx)
                                    continue

                    for region in layer_regions:
                        text = box.text_override
                        if not text:
                            text = resolve_region_filament_code(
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
                                cutouts.append(_to_scaled_expolygon(orca_mod, poly_xy, scale_inv))
                            if cfg["frame_enabled"]:
                                frame_w = max(0.45, stroke_w * 0.75)
                                for p0, p1 in build_frame_segments(
                                    box.size_u, box.size_v, inset_mm=frame_w * 0.8
                                ):
                                    poly_2d = segment_to_capsule_polygon(p0, p1, frame_w)
                                    poly_xy = map_2d_polygon_to_print_xy(poly_2d, box)
                                    cutouts.append(
                                        _to_scaled_expolygon(orca_mod, poly_xy, scale_inv)
                                    )
                        else:
                            local_v = float(layer.slice_z) - box.center[2]
                            intervals = slice_segments_at_y(segments, stroke_w, local_v)
                            if side_wall_t is not None:
                                n_in = side_wall_t - side_depth_mm
                                n_out = side_wall_t + 0.35
                            else:
                                half_n = min(0.5 * box.size_n, side_depth_mm)
                                n_in, n_out = -half_n, half_n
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
                                cutouts.append(_to_scaled_expolygon(orca_mod, rect_xy, scale_inv))

                        if _subtract_cutouts_from_region(orca_mod, region, cutouts):
                            layer_changed = True
                            stamped_count += 1

                    if layer_changed:
                        modified_layer_indices.add(layer_idx)

                if box.placement == "bottom" and cfg["contrast_infill"] and 0 in modified_layer_indices:
                    base_angle = math.atan2(box.axis_u[1], box.axis_u[0])
                    target_angle = (base_angle + math.radians(cfg["contrast_angle_deg"])) % math.pi
                    contrast_patches.append((_box_rect_xy_mm(box, expand_mm=0.4), target_angle))

            # Clean up non-letter layers overlapped by two-color inlay modifiers so interior
            # layers above/below the stamp return seamlessly to the host filament (zero wasted swaps).
            for inlay_ext, fp_list in inlay_footprints.items():
                letter_layers = inlay_letter_layers.get(inlay_ext, set())
                merged_fps = _union_expolygons(fp_list)
                for l_idx, layer in enumerate(layers):
                    if l_idx in letter_layers:
                        continue
                    l_regs = list(layer.regions())
                    if len(l_regs) < 2:
                        continue
                    inlay_reg, host_reg = _find_inlay_and_host_regions(l_regs, inlay_ext)
                    if inlay_reg is None or host_reg is None or not list(inlay_reg.slices.surfaces):
                        continue
                    for fp in merged_fps:
                        if _return_footprint_to_host(orca_mod, inlay_reg, host_reg, fp):
                            modified_layer_indices.add(l_idx)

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
            return orca_mod.ExecutionResult.success()

        def _execute_pos_prepare_infill(self, ctx: Any, cfg: dict[str, Any]) -> Any:
            if not cfg["contrast_infill"]:
                return orca_mod.ExecutionResult.success()
            print_obj = ctx.object
            if print_obj is None:
                return orca_mod.ExecutionResult.success()

            # Use .get() rather than .pop() so partial re-slices (e.g. changing infill %) keep contrast
            patches = self._contrast_patches.get(int(print_obj.id()))
            if not patches:
                return orca_mod.ExecutionResult.success()

            layers = list(print_obj.layers())
            if not layers:
                return orca_mod.ExecutionResult.success()

            scale_inv = 1.0 / float(orca_mod.slicing.unscale(1))
            layer0 = layers[0]
            for rect_xy_mm, angle_rad in patches:
                rect_exp = _to_scaled_expolygon(orca_mod, rect_xy_mm, scale_inv)
                for region in layer0.regions():
                    _apply_contrast_infill_angle(orca_mod, region, rect_exp, angle_rad)

            return orca_mod.ExecutionResult.success()

    script_base = getattr(getattr(orca_mod, "script", None), "ScriptPluginCapabilityBase", None)
    if script_base is None:
        return (FilamentCodeStampCapability, None, None, None)

    class SetupCheckCapability(script_base):
        """Diagnostic script verifying Filament Notes FCode entries across active slots."""

        def get_name(self) -> str:
            return "FCode: Setup Check"

        def execute(self) -> Any:
            notes_key = str(_LAST_ACTIVE_CONFIG.get("notes_key", "FCode"))
            lines: list[str] = [
                f"Filament Code Stamp v{PLUGIN_VERSION} — Setup Check",
                f"Notes key: {notes_key} | Auto-Stamp: {_LAST_ACTIVE_CONFIG.get('auto_stamp', 'bottom')}",
                "",
            ]
            try:
                bundle = orca_mod.host.preset_bundle()
                fils = list(bundle.current_filament_presets()) if bundle is not None else []
                if fils:
                    lines.append("Active Filament Slots:")
                    for idx, preset in enumerate(fils, start=1):
                        pname = getattr(preset, "name", f"Slot {idx}")
                        notes = ""
                        if hasattr(preset, "config_value"):
                            notes = str(preset.config_value("filament_notes") or "")
                        code = parse_filament_code(notes, notes_key)
                        status = f'{notes_key}="{code}"' if code else f"(no {notes_key} in Notes)"
                        lines.append(f"  Slot {idx}: {pname} -> {status}")
                else:
                    lines.append("No active filament presets detected.")
            except Exception as exc:
                lines.append(f"Could not inspect presets: {exc}")

            lines.append("")
            lines.append(
                "Tip: enable 'Filament Code Stamp' in Process (Global) -> Others -> "
                "Slicing Pipeline Plugin and save your process preset."
            )
            msg = "\n".join(lines)
            _show_ui_message(orca_mod, "Filament Code Stamp — Setup Check", msg)
            return orca_mod.ExecutionResult.success(msg)

    class AddFCodeStampCapability(script_base):
        """One-click action to attach a movable FCODE Modifier at Z=0 (OrcaSlicer 2.6+)."""

        def get_name(self) -> str:
            return "Add FCODE Stamp"

        def execute(self) -> Any:
            tools = getattr(getattr(orca_mod, "host", None), "tools", None)
            prefix = str(_LAST_ACTIVE_CONFIG.get("modifier_prefix", "FCODE"))
            if tools is None:
                msg = (
                    "Auto-Stamp is enabled by default — you do not need to add a Modifier for bottom stamps.\n\n"
                    f"For custom placement on OrcaSlicer 2.5.x, right-click your model -> Add Modifier -> Cube "
                    f"and rename it to {prefix} (one-click insertion activates automatically on OrcaSlicer 2.6+)."
                )
                _show_ui_message(orca_mod, "Filament Code Stamp", msg)
                return orca_mod.ExecutionResult.success(msg)

            try:
                add_args: dict[str, Any] = {
                    "type": "modifier",
                    "shape": "cube",
                    "size": [24.0, 6.0, 0.6],
                }
                res = tools.call("part_add", add_args)
                obj_idx = res.get("object")
                part_idx = res.get("part")
                if obj_idx is not None and part_idx is not None:
                    tools.call(
                        "object_rename",
                        {"object": obj_idx, "part": part_idx, "name": prefix},
                    )
                return orca_mod.ExecutionResult.success(
                    f"Added {prefix} Modifier (24 x 6 x 0.6 mm)."
                )
            except Exception as exc:
                return _make_failure_result(
                    orca_mod, f"Select a single object in Prepare view first ({exc})"
                )

    class AddFCodeToAllObjectsCapability(script_base):
        """Batch-attach movable FCODE Modifiers to every object on the plate (OrcaSlicer 2.6+)."""

        def get_name(self) -> str:
            return "FCode: Add Stamp to All Objects"

        def execute(self) -> Any:
            tools = getattr(getattr(orca_mod, "host", None), "tools", None)
            prefix = str(_LAST_ACTIVE_CONFIG.get("modifier_prefix", "FCODE"))
            if tools is None:
                msg = (
                    "Auto-Stamp is already active on OrcaSlicer 2.5.x — every object on the plate "
                    "is stamped automatically on layer 1.\n\n"
                    f"Batch-creating movable {prefix} Modifier cubes activates automatically on OrcaSlicer 2.6+."
                )
                _show_ui_message(orca_mod, "Filament Code Stamp", msg)
                return orca_mod.ExecutionResult.success(msg)

            try:
                model = orca_mod.host.model()
                if model is None or model.object_count() == 0:
                    return orca_mod.ExecutionResult.success("No objects on the build plate.")

                added, skipped = 0, 0
                for idx, obj in enumerate(model.objects()):
                    if not obj.printable or obj.instance_count() == 0:
                        continue
                    if "#nofcode" in (obj.name or "").lower():
                        skipped += 1
                        continue
                    has_fcode = any(
                        v.is_modifier() and parse_modifier_tag(v.name, prefix)[0]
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
                            {"object": idx, "part": part_idx, "name": prefix},
                        )
                    added += 1

                return orca_mod.ExecutionResult.success(
                    f"Added {prefix} Modifier to {added} object(s) ({skipped} skipped)."
                )
            except Exception as exc:
                return _make_failure_result(orca_mod, f"Batch add failed: {exc}")

    return (
        FilamentCodeStampCapability,
        SetupCheckCapability,
        AddFCodeStampCapability,
        AddFCodeToAllObjectsCapability,
    )


def register_plugin_with_orca(orca_mod: Any) -> None:
    """Register all plugin capabilities with OrcaSlicer."""
    caps = build_capabilities(orca_mod)
    for cap_cls in caps:
        if cap_cls is not None:
            orca_mod.register_capability(cap_cls)
