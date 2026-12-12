"""Pure-Python 3D transform math, multi-face wall detection, and Auto-Stamp placement.

Implemented without ``numpy`` so OrcaSlicer's CPython audit hook never triggers
file-open permission popups during plugin loading or slicing.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from .fonts import estimate_stamp_box_size

ContainsFn = Callable[[float, float], bool]
Vec3 = tuple[float, float, float]


def mat4_mul(a: Sequence[Sequence[float]], b: Sequence[Sequence[float]]) -> list[list[float]]:
    """Multiply two 4x4 affine matrices."""
    out = [[0.0] * 4 for _ in range(4)]
    for i in range(4):
        for j in range(4):
            out[i][j] = sum(float(a[i][k]) * float(b[k][j]) for k in range(4))
    return out


def mat4_point(m: Sequence[Sequence[float]], p: Vec3) -> Vec3:
    """Transform a 3D point by a 4x4 affine matrix."""
    x, y, z = p
    return (
        float(m[0][0]) * x + float(m[0][1]) * y + float(m[0][2]) * z + float(m[0][3]),
        float(m[1][0]) * x + float(m[1][1]) * y + float(m[1][2]) * z + float(m[1][3]),
        float(m[2][0]) * x + float(m[2][1]) * y + float(m[2][2]) * z + float(m[2][3]),
    )


def mat4_vec(m: Sequence[Sequence[float]], v: Vec3) -> Vec3:
    """Transform a 3D direction vector (ignoring translation) by a 4x4 affine matrix."""
    x, y, z = v
    return (
        float(m[0][0]) * x + float(m[0][1]) * y + float(m[0][2]) * z,
        float(m[1][0]) * x + float(m[1][1]) * y + float(m[1][2]) * z,
        float(m[2][0]) * x + float(m[2][1]) * y + float(m[2][2]) * z,
    )


def compose_trs_matrix(
    offset: Vec3 = (0.0, 0.0, 0.0),
    rotation: Vec3 = (0.0, 0.0, 0.0),
    scale: Vec3 = (1.0, 1.0, 1.0),
    mirror: Vec3 = (1.0, 1.0, 1.0),
) -> list[list[float]]:
    """Build a 4x4 matrix matching libslic3r ``Geometry::Transformation`` (``T * Rz * Ry * Rx * S``)."""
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
    """Compute the ``ModelObject -> PrintObject`` 4x4 matrix without calling numpy-backed ``.trafo()``.

    Uses ``instance(0)`` because all instances of a ``PrintObject`` share one sliced
    geometry frame in libslic3r.
    """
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
        m_part = mat4_mul(lin_m, vm)
        vbb = vol.bounding_box()
        for ix in (vbb.min[0], vbb.max[0]):
            for iy in (vbb.min[1], vbb.max[1]):
                for iz in (vbb.min[2], vbb.max[2]):
                    px, py, pz = mat4_point(m_part, (ix, iy, iz))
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

    lin_m[0][3] = print_cx - model_cx
    lin_m[1][3] = print_cy - model_cy
    lin_m[2][3] = -min(zs)
    return lin_m


@dataclass(frozen=True)
class ModifierBox:
    """Immutable oriented bounding box of a stamp area in PrintObject coordinates (mm)."""

    name: str
    center: Vec3
    axis_u: Vec3  # unit vector along text horizontal axis
    axis_v: Vec3  # unit vector along text vertical axis
    axis_n: Vec3  # unit vector along outward depth normal
    size_u: float
    size_v: float
    size_n: float
    z_min: float
    z_max: float
    placement: str  # "bottom" | "top" | "side"
    text_override: str | None = None
    wall_t_offset: float | None = None
    inlay_extruder: int | None = None  # non-None when modifier has an explicit different filament slot


def _norm_vec3(v: Vec3) -> tuple[Vec3, float]:
    ln = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if ln < 1e-9:
        return ((1.0, 0.0, 0.0), 0.0)
    return ((v[0] / ln, v[1] / ln, v[2] / ln), ln)


def _xy_unit(v: Vec3, fallback: tuple[float, float]) -> tuple[float, float]:
    ln = math.hypot(v[0], v[1])
    return (v[0] / ln, v[1] / ln) if ln >= 1e-6 else fallback


def _decompose_world_box(
    local_min: Vec3,
    local_max: Vec3,
    vol_matrix: Sequence[Sequence[float]],
    obj_trafo: Sequence[Sequence[float]],
) -> tuple[Vec3, float, float, list[tuple[Vec3, float]]]:
    """Return ``(center, z_min, z_max, [(unit_axis, extent), ...])`` in PrintObject mm."""
    world_m = mat4_mul(obj_trafo, vol_matrix)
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
    center = mat4_point(world_m, lc)
    zs = [
        mat4_point(world_m, (ix, iy, iz))[2]
        for ix in (local_min[0], local_max[0])
        for iy in (local_min[1], local_max[1])
        for iz in (local_min[2], local_max[2])
    ]
    axes = [
        _norm_vec3(mat4_vec(world_m, (ls[0], 0.0, 0.0))),
        _norm_vec3(mat4_vec(world_m, (0.0, ls[1], 0.0))),
        _norm_vec3(mat4_vec(world_m, (0.0, 0.0, ls[2]))),
    ]
    return (center, min(zs), max(zs), axes)


def _bisect_wall_surface(
    center_xy: tuple[float, float],
    out_n: tuple[float, float],
    solid_t: float,
    air_t: float,
    contains_xy: ContainsFn,
    steps: int = 12,
) -> float:
    """Binary-search exact wall surface offset along ``out_n`` between solid and air."""
    cx, cy = center_xy
    nx, ny = out_n
    lo, hi = solid_t, air_t
    for _ in range(steps):
        mid = 0.5 * (lo + hi)
        if contains_xy(cx + mid * nx, cy + mid * ny):
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def analyze_modifier_box(
    name: str,
    local_min: Vec3,
    local_max: Vec3,
    vol_matrix: Sequence[Sequence[float]],
    obj_trafo: Sequence[Sequence[float]],
    obj_z_max: float,
    placement_mode: str = "auto",
    placement_override: str | None = None,
    text_override: str | None = None,
) -> ModifierBox:
    """Compute a single ModifierBox for explicit bottom/top/side placement or fallback."""
    center, z_min, z_max, axes = _decompose_world_box(local_min, local_max, vol_matrix, obj_trafo)

    effective_mode = placement_override or placement_mode
    if effective_mode == "auto":
        thinnest_axis = min(axes, key=lambda item: item[1])[0]
        if z_min <= 0.65:
            effective_mode = "bottom"
        elif obj_z_max > 0.5 and (obj_z_max - z_max) <= 0.65 and z_min >= obj_z_max * 0.5:
            effective_mode = "top"
        elif abs(thinnest_axis[2]) < 0.45:
            effective_mode = "side"
        else:
            effective_mode = "bottom"

    if effective_mode in ("bottom", "top"):
        by_z = sorted(axes, key=lambda item: abs(item[0][2]))
        (au, su), (av, sv), (_, sn) = by_z[0], by_z[1], by_z[2]
        if sv > su:
            au, su, av, sv = av, sv, au, su
        u2 = _xy_unit(au, (1.0, 0.0))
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

    by_z_desc = sorted(axes, key=lambda item: abs(item[0][2]), reverse=True)
    (_, sv), (a1, s1), (a2, s2) = by_z_desc[0], by_z_desc[1], by_z_desc[2]
    if s2 > s1:
        a1, s1, a2, s2 = a2, s2, a1, s1
    u_xy = _xy_unit(a1, (1.0, 0.0))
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


def orient_side_box_to_wall(box: ModifierBox, contains_xy: ContainsFn) -> ModifierBox:
    """Align a side-wall ModifierBox so ``axis_n`` points out into air and ``axis_u`` reads L-to-R."""
    if box.placement != "side":
        return box

    cx, cy = box.center[0], box.center[1]
    u = (box.axis_u[0], box.axis_u[1])
    n = (box.axis_n[0], box.axis_n[1])
    su, sn = box.size_u, box.size_n

    def _probe(axis: tuple[float, float], span: float) -> tuple[bool, bool]:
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

    if (n_pos == n_neg) and (u_pos != u_neg):
        u, n = n, u
        su, sn = sn, su
        n_pos, n_neg = u_pos, u_neg

    def _with_out_normal(out_n: tuple[float, float], width_u: float, depth_n: float) -> ModifierBox:
        text_u = (-out_n[1], out_n[0])
        return replace(
            box,
            axis_u=(text_u[0], text_u[1], 0.0),
            axis_n=(out_n[0], out_n[1], 0.0),
            size_u=width_u,
            size_n=depth_n,
        )

    if n_pos != n_neg:
        out_n = n if not n_pos else (-n[0], -n[1])
        return _with_out_normal(out_n, su, sn)

    if contains_xy(cx, cy):
        if (not n_pos) and (not n_neg):
            return _with_out_normal(n, su, sn)
        if (not u_pos) and (not u_neg):
            return _with_out_normal(u, sn, su)

    return box


def find_wall_surface_offset(box: ModifierBox, contains_xy: ContainsFn) -> float | None:
    """Locate the signed distance along ``box.axis_n`` (outward normal) where solid meets air."""
    cx, cy = box.center[0], box.center[1]
    nx, ny = box.axis_n[0], box.axis_n[1]
    half_n = 0.5 * box.size_n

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
    return _bisect_wall_surface((cx, cy), (nx, ny), solid_t, air_t, contains_xy)


def expand_modifier_to_penetrated_faces(
    name: str,
    local_min: Vec3,
    local_max: Vec3,
    vol_matrix: Sequence[Sequence[float]],
    obj_trafo: Sequence[Sequence[float]],
    obj_z_max: float,
    *,
    contains_bottom_xy: ContainsFn,
    contains_top_xy: ContainsFn,
    contains_mid_xy: ContainsFn,
    contains_above_top_xy: ContainsFn | None = None,
    placement_mode: str = "auto",
    placement_override: str | None = None,
    text_override: str | None = None,
) -> list[ModifierBox]:
    """Expand a Modifier cube into one ModifierBox per external model face it penetrates.

    Handles bottom (Z=0), top (both global ``obj_z_max`` and lower stepped top
    surfaces via ``contains_above_top_xy``), and all 4 horizontal side directions.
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

    center, z_min, z_max, axes = _decompose_world_box(local_min, local_max, vol_matrix, obj_trafo)
    axes_by_z = sorted(axes, key=lambda item: abs(item[0][2]), reverse=True)
    (_, sv_z), (ha1, hs1), (ha2, hs2) = axes_by_z[0], axes_by_z[1], axes_by_z[2]
    h1 = _xy_unit(ha1, (1.0, 0.0))
    h2 = _xy_unit(ha2, (-h1[1], h1[0]))

    results: list[ModifierBox] = []

    if effective == "auto":
        u_bt, su_bt, sv_bt = (h2, hs2, hs1) if hs2 > hs1 else (h1, hs1, hs2)
        v_bt = (-u_bt[1], u_bt[0])

        # Bottom face (Z = 0)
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

        # Top face: either global top (obj_z_max) or a lower stepped shelf (solid inside, air above)
        at_global_top = (
            obj_z_max > 0.5
            and z_max >= (obj_z_max - 0.65)
            and z_min <= (obj_z_max + 0.05)
            and contains_top_xy(center[0], center[1])
        )
        at_stepped_top = (
            contains_above_top_xy is not None
            and z_min > 0.65
            and contains_mid_xy(center[0], center[1])
            and not contains_above_top_xy(center[0], center[1])
        )
        if at_global_top or at_stepped_top:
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

    # All 4 horizontal side directions (+h1, -h1, +h2, -h2)
    if effective == "side" or sv_z >= 2.5:
        side_candidates = [
            (h1, hs1, hs2),
            ((-h1[0], -h1[1]), hs1, hs2),
            (h2, hs2, hs1),
            ((-h2[0], -h2[1]), hs2, hs1),
        ]
        for out_n, depth_span, width_span in side_candidates:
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

            t_wall = _bisect_wall_surface(
                (center[0], center[1]), out_n, solid_t, air_t, contains_mid_xy
            )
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

    # Safe fallback: only project to bottom if the modifier is near the bed;
    # a modifier floating high up inside a stepped part should not silently stamp layer 0.
    if z_min <= 0.65 or (obj_z_max <= 4.0 and z_min <= obj_z_max * 0.55):
        return [
            analyze_modifier_box(
                name=name,
                local_min=local_min,
                local_max=local_max,
                vol_matrix=vol_matrix,
                obj_trafo=obj_trafo,
                obj_z_max=obj_z_max,
                placement_mode="bottom",
                text_override=text_override,
            )
        ]
    return []


def map_2d_polygon_to_print_xy(
    poly_2d: Sequence[tuple[float, float]],
    box: ModifierBox,
) -> list[tuple[float, float]]:
    """Map local 2D stamp coordinates ``(u, v)`` in mm to PrintObject XY coordinates in mm."""
    cx, cy = box.center[0], box.center[1]
    ux, uy = box.axis_u[0], box.axis_u[1]
    vx, vy = box.axis_v[0], box.axis_v[1]
    return [(cx + u * ux + v * vx, cy + u * uy + v * vy) for (u, v) in poly_2d]


def find_auto_stamp_box(
    bbox_xy_mm: tuple[float, float, float, float],
    contains_xy: ContainsFn,
    text: str,
    *,
    char_height_mm: float = 5.0,
    min_char_height_mm: float = 3.5,
    letter_spacing: float = 0.38,
    margin_pct: float = 12.0,
    edge_clearance_mm: float = 1.6,
) -> ModifierBox | None:
    """Find the best flat bottom-layer rectangle inside an object footprint for Auto-Stamp."""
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
        # Dense 5x3 grid check prevents straddling small internal holes or slots
        for su in (-1.0, -0.5, 0.0, 0.5, 1.0):
            for sv in (-1.0, 0.0, 1.0):
                px = cx + su * hw * ux + sv * hh * vx
                py = cy + su * hw * uy + sv * hh * vy
                if not contains_xy(px, py):
                    return False
        return True

    orientations = (
        [(1.0, 0.0), (0.0, 1.0)] if span_x >= span_y else [(0.0, 1.0), (1.0, 0.0)]
    )
    cx0 = 0.5 * (min_x + max_x)
    cy0 = 0.5 * (min_y + max_y)
    centers: list[tuple[float, float]] = [(cx0, cy0)]
    grid_pts = [
        (min_x + (ix / 6.0) * span_x, min_y + (iy / 6.0) * span_y)
        for ix in range(1, 6)
        for iy in range(1, 6)
        if abs((min_x + (ix / 6.0) * span_x) - cx0) > 1e-3
        or abs((min_y + (iy / 6.0) * span_y) - cy0) > 1e-3
    ]
    grid_pts.sort(key=lambda pt: (pt[0] - cx0) ** 2 + (pt[1] - cy0) ** 2)
    centers.extend(grid_pts)

    heights = [char_height_mm]
    if char_height_mm > min_char_height_mm + 0.1:
        heights.extend([0.5 * (char_height_mm + min_char_height_mm), min_char_height_mm])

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
                    )
    return None
