"""Unit tests for Filament Code Stamp (offline, no OrcaSlicer runtime required)."""

from __future__ import annotations

import math
import unittest

import filament_code_stamp as fcs
from orca_filament_code.geometry import mat4_point


def _identity4() -> list[list[float]]:
    return [
        [1.0, 0.0, 0.0, 0.0],
        [0.0, 1.0, 0.0, 0.0],
        [0.0, 0.0, 1.0, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ]


def _translate4(x: float, y: float, z: float) -> list[list[float]]:
    return [
        [1.0, 0.0, 0.0, x],
        [0.0, 1.0, 0.0, y],
        [0.0, 0.0, 1.0, z],
        [0.0, 0.0, 0.0, 1.0],
    ]


class TestParseFilamentCode(unittest.TestCase):
    def test_double_quoted(self) -> None:
        self.assertEqual(fcs.parse_filament_code('FCode="SPEHS"'), "SPEHS")

    def test_single_quoted_multiline(self) -> None:
        notes = "Sunlu High Speed PETG\\nFCode='SPEHS-BK'\\nDry at 65C"
        self.assertEqual(fcs.parse_filament_code(notes), "SPEHS-BK")

    def test_unquoted_and_case_insensitive(self) -> None:
        self.assertEqual(fcs.parse_filament_code("fcode = PLA_MATTE; speed=200"), "PLA_MATTE")
        self.assertEqual(fcs.parse_filament_code("FCode: PETG01"), "PETG01")

    def test_missing_or_empty(self) -> None:
        self.assertIsNone(fcs.parse_filament_code(""))
        self.assertIsNone(fcs.parse_filament_code(None))
        self.assertIsNone(fcs.parse_filament_code("OtherKey=123"))
        self.assertIsNone(fcs.parse_filament_code('MyFCode="NOPE"'))

    def test_serialized_multi_extruder_filament_notes(self) -> None:
        raw = (
            '"Slot 1 Basic";"Slot 2 Basic";'
            '"SUNLU PETG HS Matte; flow 0,95.\\nFCODE=\\"SPEHS\\"";""'
        )
        entries = fcs.split_serialized_config_strings(raw)
        self.assertEqual(len(entries), 4)
        self.assertIsNone(fcs.parse_filament_code(entries[0]))
        self.assertEqual(fcs.parse_filament_code(entries[2]), "SPEHS")


class TestModifierTagParsing(unittest.TestCase):
    def test_basic_prefix(self) -> None:
        self.assertEqual(fcs.parse_modifier_tag("FCODE"), (True, None, None))
        self.assertEqual(fcs.parse_modifier_tag("fcode_01"), (True, None, None))
        self.assertEqual(fcs.parse_modifier_tag("Cube"), (False, None, None))

    def test_placement_and_text_override(self) -> None:
        self.assertEqual(fcs.parse_modifier_tag("FCODE:bottom"), (True, "bottom", None))
        self.assertEqual(fcs.parse_modifier_tag("FCODE:top"), (True, "top", None))
        self.assertEqual(fcs.parse_modifier_tag("FCODE:side:REV2"), (True, "side", "REV2"))
        self.assertEqual(fcs.parse_modifier_tag("FCODE.stl"), (True, None, None))
        self.assertEqual(fcs.parse_modifier_tag("FCODE_small.stl"), (True, None, None))
        self.assertEqual(fcs.parse_modifier_tag("FCODE_side.stl"), (True, "side", None))

    def test_quick_add_primitive(self) -> None:
        self.assertEqual(fcs.parse_modifier_tag("Generic-Torus", "FCODE", "torus"), (True, None, None))
        self.assertEqual(fcs.parse_modifier_tag("Generic-Torus", "FCODE", "none"), (False, None, None))
        self.assertEqual(fcs.parse_modifier_tag("Generic-Disc", "FCODE", "disc"), (True, None, None))
        self.assertEqual(fcs.parse_modifier_tag("text_shape", "FCODE", "text"), (True, None, None))
        self.assertEqual(fcs.parse_modifier_tag("FCODE:off"), (True, "off", None))

    def test_transliterate_and_frame(self) -> None:
        self.assertEqual(fcs.transliterate_text("Łódź-Ś1"), "LODZ-S1")
        frame = fcs.build_frame_segments(24.0, 6.0, inset_mm=0.5)
        self.assertEqual(len(frame), 4)

    def test_config_ui_html_injects_defaults(self) -> None:
        html = fcs.build_config_ui_html()
        self.assertNotIn("__DEFAULTS_JSON__", html)
        self.assertNotIn("__GLYPHS_JSON__", html)
        self.assertNotIn("__FONT_OPTIONS__", html)
        self.assertIn('"auto_stamp": "off"', html)
        self.assertEqual(fcs.parse_auto_stamp_override('FCode="SPEHS" FCodeAuto=bottom'), "bottom")
        self.assertEqual(fcs.parse_auto_stamp_override('FCodeAuto=off'), "off")
        self.assertIsNone(fcs.parse_auto_stamp_override('FCode="SPEHS"'))


class TestAutoStampPlacement(unittest.TestCase):
    def test_places_in_center_of_flat_plate(self) -> None:
        # 50 x 70 mm plate centered at (0, 0)
        box = fcs.find_auto_stamp_box(
            (-25.0, -35.0, 25.0, 35.0),
            lambda x, y: -25.0 <= x <= 25.0 and -35.0 <= y <= 35.0,
            "SPEHS",
            char_height_mm=5.0,
        )
        self.assertIsNotNone(box)
        assert box is not None
        self.assertEqual(box.placement, "bottom")
        self.assertAlmostEqual(box.center[0], 0.0, places=3)
        self.assertAlmostEqual(box.center[1], 0.0, places=3)

    def test_avoids_center_hole(self) -> None:
        # 60 x 60 mm plate with a 20 mm diameter center hole
        def _contains(x: float, y: float) -> bool:
            if not (-30.0 <= x <= 30.0 and -30.0 <= y <= 30.0):
                return False
            return (x * x + y * y) >= 10.0 * 10.0

        box = fcs.find_auto_stamp_box(
            (-30.0, -30.0, 30.0, 30.0), _contains, "SPEHS", char_height_mm=4.5
        )
        self.assertIsNotNone(box)
        assert box is not None
        # Center of stamp must have moved outside the hole
        self.assertGreater(math.hypot(box.center[0], box.center[1]), 10.0)

    def test_skips_tiny_part(self) -> None:
        box = fcs.find_auto_stamp_box(
            (-2.0, -2.0, 2.0, 2.0),
            lambda x, y: -2.0 <= x <= 2.0 and -2.0 <= y <= 2.0,
            "SPEHS",
            char_height_mm=5.0,
            min_char_height_mm=3.5,
        )
        self.assertIsNone(box)


class TestFontAndLayout(unittest.TestCase):
    def test_all_alphanumeric_glyphs_present_in_both_styles(self) -> None:
        chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_./+#:"
        for style in ("stencil", "block"):
            for ch in chars:
                self.assertIn(ch, fcs.FONT_GLYPHS[style], f"Missing {ch} in {style}")
                self.assertGreater(len(fcs.FONT_GLYPHS[style][ch]), 0)

    def test_layout_fits_inside_box_and_mirrors(self) -> None:
        segs, sw = fcs.layout_text_segments(
            "SPEHS", 24.0, 6.0, font_style="stencil", margin_pct=10.0, mirror_x=False
        )
        segs_m, sw_m = fcs.layout_text_segments(
            "SPEHS", 24.0, 6.0, font_style="stencil", margin_pct=10.0, mirror_x=True
        )
        self.assertGreater(len(segs), 10)
        self.assertAlmostEqual(sw, sw_m)
        # Verify all segment endpoints stay within box bounds
        for (x0, y0), (x1, y1) in segs:
            self.assertLessEqual(abs(x0), 12.0)
            self.assertLessEqual(abs(x1), 12.0)
            self.assertLessEqual(abs(y0), 3.0)
            self.assertLessEqual(abs(y1), 3.0)
        # Verify mirroring negates X
        self.assertAlmostEqual(segs[0][0][0], -segs_m[0][0][0])

    def test_capsule_polygon_ccw_area(self) -> None:
        pts = fcs.segment_to_capsule_polygon((0.0, 0.0), (5.0, 0.0), 0.6)
        self.assertGreaterEqual(len(pts), 8)
        # Signed shoelace area must be positive (CCW)
        area2 = sum(
            pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
            for i in range(len(pts))
        )
        self.assertGreater(area2, 0.0)

    def test_side_wall_horizontal_slicing(self) -> None:
        segs, sw = fcs.layout_text_segments("H", 10.0, 8.0, font_style="stencil", margin_pct=10.0)
        # Mid-height should merge across the crossbar of 'H' into 1 interval
        mid = fcs.slice_segments_at_y(segs, sw, 0.0)
        self.assertEqual(len(mid), 1)
        # Near top should yield 2 separate intervals (left and right vertical stems)
        top = fcs.slice_segments_at_y(segs, sw, 2.0)
        self.assertEqual(len(top), 2)


class TestModifierBoxAnalysis(unittest.TestCase):
    def test_auto_detect_bottom(self) -> None:
        box = fcs.analyze_modifier_box(
            name="FCODE",
            local_min=(-12.0, -3.0, -0.2),
            local_max=(12.0, 3.0, 0.2),
            vol_matrix=_translate4(10.0, 5.0, 0.2),
            obj_trafo=_identity4(),
            obj_z_max=20.0,
        )
        self.assertEqual(box.placement, "bottom")
        self.assertAlmostEqual(box.size_u, 24.0)
        self.assertAlmostEqual(box.size_v, 6.0)
        self.assertAlmostEqual(box.z_min, 0.0)

    def test_auto_detect_top(self) -> None:
        box = fcs.analyze_modifier_box(
            name="FCODE",
            local_min=(-12.0, -3.0, -0.2),
            local_max=(12.0, 3.0, 0.2),
            vol_matrix=_translate4(0.0, 0.0, 19.8),
            obj_trafo=_identity4(),
            obj_z_max=20.0,
        )
        self.assertEqual(box.placement, "top")

    def test_auto_detect_side(self) -> None:
        box = fcs.analyze_modifier_box(
            name="FCODE",
            local_min=(-12.0, -0.3, -3.0),
            local_max=(12.0, 0.3, 3.0),
            vol_matrix=_translate4(0.0, 10.0, 10.0),
            obj_trafo=_identity4(),
            obj_z_max=20.0,
        )
        self.assertEqual(box.placement, "side")
        self.assertAlmostEqual(box.size_u, 24.0)
        self.assertAlmostEqual(box.size_v, 6.0)
        self.assertAlmostEqual(box.size_n, 0.6)

    def test_orient_side_box_to_wall_swaps_when_deeper_than_wide(self) -> None:
        # Box placed on front wall Y = -5 (solid for Y >= -5, air for Y < -5)
        # Box is wider in Y (depth = 10) than X (width along wall = 8)
        box = fcs.analyze_modifier_box(
            name="FCODE:side",
            local_min=(-4.0, -5.0, -4.0),
            local_max=(4.0, 5.0, 4.0),
            vol_matrix=_translate4(0.0, -5.0, 10.0),
            obj_trafo=_identity4(),
            obj_z_max=20.0,
            placement_override="side",
        )
        # Before wall orientation, analyze_modifier_box picked Y as U because 10 > 8
        oriented = fcs.orient_side_box_to_wall(box, lambda x, y: y >= -5.0)
        # Outward normal must point to -Y (air), so text reads along +X
        self.assertAlmostEqual(oriented.axis_n[1], -1.0, places=5)
        self.assertAlmostEqual(oriented.axis_u[0], 1.0, places=5)
        self.assertAlmostEqual(oriented.size_u, 8.0, places=5)

    def test_orient_side_box_barely_touching_wall(self) -> None:
        # Thin 0.6 mm modifier sitting mostly outside wall Y = 0 (only 0.2 mm inside)
        box = fcs.analyze_modifier_box(
            name="FCODE:side",
            local_min=(-12.0, -0.3, -3.0),
            local_max=(12.0, 0.3, 3.0),
            vol_matrix=_translate4(0.0, -0.1, 10.0),
            obj_trafo=_identity4(),
            obj_z_max=20.0,
            placement_override="side",
        )
        oriented = fcs.orient_side_box_to_wall(box, lambda x, y: y >= 0.0)
        self.assertAlmostEqual(oriented.axis_n[1], -1.0, places=5)
        self.assertAlmostEqual(oriented.axis_u[0], 1.0, places=5)
        self.assertAlmostEqual(oriented.size_u, 24.0, places=5)

    def test_find_wall_surface_offset_exact_depth(self) -> None:
        # Deep 20 mm cube straddling wall Y = -5.0 (solid for Y >= -5.0, air for Y < -5.0)
        box = fcs.analyze_modifier_box(
            name="FCODE:side",
            local_min=(-12.0, -10.0, -3.0),
            local_max=(12.0, 10.0, 3.0),
            vol_matrix=_translate4(0.0, -2.0, 10.0),
            obj_trafo=_identity4(),
            obj_z_max=20.0,
            placement_override="side",
        )
        oriented = fcs.orient_side_box_to_wall(box, lambda x, y: y >= -5.0)
        t_wall = fcs.find_wall_surface_offset(oriented, lambda x, y: y >= -5.0)
        self.assertIsNotNone(t_wall)
        assert t_wall is not None
        # Center is at Y = -2.0, outward normal is -Y, wall is at Y = -5.0 -> distance = +3.0 mm
        self.assertAlmostEqual(t_wall, 3.0, delta=0.02)

    def test_side_box_passing_through_thin_wall(self) -> None:
        # 20 mm deep box passing completely through a 3 mm thin wall (Y in [-1.5, 1.5])
        box = fcs.analyze_modifier_box(
            name="FCODE:side",
            local_min=(-12.0, -10.0, -3.0),
            local_max=(12.0, 10.0, 3.0),
            vol_matrix=_translate4(0.0, 0.0, 10.0),
            obj_trafo=_identity4(),
            obj_z_max=20.0,
            placement_override="side",
        )
        def contains(x, y):
            return -1.5 <= y <= 1.5
        oriented = fcs.orient_side_box_to_wall(box, contains)
        t_wall = fcs.find_wall_surface_offset(oriented, contains)
        self.assertIsNotNone(t_wall)
        assert t_wall is not None
        self.assertAlmostEqual(t_wall, 1.5, delta=0.02)

    def test_rotation_in_xy_plane(self) -> None:
        angle = math.radians(90.0)
        rot_z = [
            [math.cos(angle), -math.sin(angle), 0.0, 0.0],
            [math.sin(angle), math.cos(angle), 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.2],
            [0.0, 0.0, 0.0, 1.0],
        ]
        box = fcs.analyze_modifier_box(
            name="FCODE",
            local_min=(-12.0, -3.0, -0.2),
            local_max=(12.0, 3.0, 0.2),
            vol_matrix=rot_z,
            obj_trafo=_identity4(),
            obj_z_max=20.0,
        )
        self.assertEqual(box.placement, "bottom")
        # Local X (length 24) rotated 90 deg -> world +Y
        self.assertAlmostEqual(box.axis_u[0], 0.0, places=5)
        self.assertAlmostEqual(box.axis_u[1], 1.0, places=5)

    def test_compose_trs_matrix_pure_python(self) -> None:
        m = fcs.compose_trs_matrix(
            offset=(10.0, 20.0, 0.2),
            rotation=(0.0, 0.0, math.radians(90.0)),
            scale=(2.0, 3.0, 1.0),
            mirror=(1.0, 1.0, 1.0),
        )
        # Local (1, 0, 0) scaled by 2 -> (2, 0, 0), rotated +90 deg -> (0, 2, 0), +offset -> (10, 22, 0.2)
        p = mat4_point(m, (1.0, 0.0, 0.0))
        self.assertAlmostEqual(p[0], 10.0, places=5)
        self.assertAlmostEqual(p[1], 22.0, places=5)
        self.assertAlmostEqual(p[2], 0.2, places=5)

    def test_bottom_stamp_always_targets_layer_zero(self) -> None:
        class _FakeLayer:
            def __init__(self, slice_z: float, print_z: float, height: float = 0.2) -> None:
                self.slice_z = slice_z
                self.print_z = print_z
                self.height = height

        layers = [_FakeLayer(0.1 + 0.2 * i, 0.2 * (i + 1)) for i in range(15)]
        # Modifier left at default mid-height Z = 1.5 mm (not manually dragged to Z = 0)
        box = fcs.analyze_modifier_box(
            name="FCODE.stl",
            local_min=(-12.0, -3.0, -0.3),
            local_max=(12.0, 3.0, 0.3),
            vol_matrix=_translate4(0.0, 0.0, 1.5),
            obj_trafo=_identity4(),
            obj_z_max=3.0,
        )
        self.assertEqual(box.placement, "bottom")
        cfg = fcs.merge_config({"depth_mode": "layers", "depth_layers": 1})
        self.assertEqual(fcs.select_target_layers(layers, box, cfg), [0])
        cfg2 = fcs.merge_config({"depth_mode": "layers", "depth_layers": 2})
        self.assertEqual(fcs.select_target_layers(layers, box, cfg2), [0, 1])


class TestMultiFaceExpansion(unittest.TestCase):
    def test_through_thin_vertical_wall_engraves_both_sides(self) -> None:
        def contains(x, y):
            return -30.0 <= x <= 30.0 and -1.5 <= y <= 1.5
        faces = fcs.expand_modifier_to_penetrated_faces(
            name="FCODE",
            local_min=(-10.0, -5.0, -3.0),
            local_max=(10.0, 5.0, 3.0),
            vol_matrix=_translate4(0.0, 0.0, 10.0),
            obj_trafo=_identity4(),
            obj_z_max=20.0,
            contains_bottom_xy=contains,
            contains_top_xy=contains,
            contains_mid_xy=contains,
        )
        side_faces = [f for f in faces if f.placement == "side"]
        self.assertEqual(len(side_faces), 2)
        normals_y = sorted(round(f.axis_n[1], 3) for f in side_faces)
        self.assertEqual(normals_y, [-1.0, 1.0])
        for f in side_faces:
            self.assertIsNotNone(f.wall_t_offset)
            assert f.wall_t_offset is not None
            self.assertAlmostEqual(f.wall_t_offset, 1.5, delta=0.03)

    def test_through_thin_plate_engraves_bottom_and_top(self) -> None:
        def contains(x, y):
            return -25.0 <= x <= 25.0 and -35.0 <= y <= 35.0
        faces = fcs.expand_modifier_to_penetrated_faces(
            name="FCODE",
            local_min=(-10.0, -3.0, -2.0),
            local_max=(10.0, 3.0, 2.0),
            vol_matrix=_translate4(0.0, 0.0, 1.5),
            obj_trafo=_identity4(),
            obj_z_max=3.0,
            contains_bottom_xy=contains,
            contains_top_xy=contains,
            contains_mid_xy=contains,
        )
        placements = {f.placement for f in faces}
        self.assertEqual(placements, {"bottom", "top"})

    def test_single_side_wall_only_engraves_one_side(self) -> None:
        def contains(x, y):
            return -30.0 <= x <= 30.0 and -10.0 <= y <= 30.0
        faces = fcs.expand_modifier_to_penetrated_faces(
            name="FCODE",
            local_min=(-10.0, -3.0, -3.0),
            local_max=(10.0, 3.0, 3.0),
            vol_matrix=_translate4(0.0, -9.0, 10.0),
            obj_trafo=_identity4(),
            obj_z_max=20.0,
            contains_bottom_xy=contains,
            contains_top_xy=contains,
            contains_mid_xy=contains,
        )
        self.assertEqual(len(faces), 1)
        self.assertEqual(faces[0].placement, "side")
        self.assertAlmostEqual(faces[0].axis_n[1], -1.0, places=3)


if __name__ == "__main__":
    unittest.main()
