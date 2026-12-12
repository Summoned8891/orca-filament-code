"""End-to-end tests for the OrcaSlicer pipeline capabilities using a lightweight fake `orca` module.

Covers P0/P1 invariants without requiring a live OrcaSlicer process:
- Full posSlice -> posPrepareInfill flow + repeated posPrepareInfill (contrast persistence)
- Exception safety inside execute() (never aborts slicing)
- Multi-material vs single-material extruder resolution & out-of-range notes
- Stepped top shelf detection & raft-safe slice_z layer selection
- Malformed config resilience (NaN / strings / out-of-range)
- Version consistency across config.py, pyproject.toml, and PEP 723 header
"""

from __future__ import annotations

import os
import re
import types
import unittest
from dataclasses import dataclass

import orca_filament_code as ofc

# ---------------------------------------------------------------------------
# Minimal Fake OrcaSlicer Runtime for Offline Pipeline Testing
# ---------------------------------------------------------------------------


@dataclass
class _FakePoint:
    x: int
    y: int


class _FakePolygon:
    def __init__(self) -> None:
        self.points: list[_FakePoint] = []

    def append(self, pt: _FakePoint) -> None:
        self.points.append(pt)

    def is_clockwise(self) -> bool:
        return False

    def make_counter_clockwise(self) -> None:
        pass


class _FakeExPolygon:
    def __init__(self, poly: _FakePolygon, holes: list | None = None, *, area_val: int = 1000) -> None:
        self.contour = poly
        self.holes = holes or []
        self._area = area_val
        self.diff_calls = 0

    def area(self) -> int:
        return self._area

    def contains(self, pt: _FakePoint) -> bool:
        # Plate footprint: [-25, 25] x [-35, 35] mm in scaled units (1e6)
        x_mm = pt.x / 1_000_000.0
        y_mm = pt.y / 1_000_000.0
        return -25.0 <= x_mm <= 25.0 and -35.0 <= y_mm <= 35.0

    def diff_ex(self, other: _FakeExPolygon) -> list[_FakeExPolygon]:
        self.diff_calls += 1
        return [_FakeExPolygon(self.contour, self.holes, area_val=max(1, self._area - 10))]

    def intersection_ex(self, other: _FakeExPolygon) -> list[_FakeExPolygon]:
        return [_FakeExPolygon(other.contour, [], area_val=200)]

    def union_ex(self, other: _FakeExPolygon) -> list[_FakeExPolygon]:
        return [_FakeExPolygon(self.contour, self.holes, area_val=self._area + other._area)]


class _FakeSurface:
    def __init__(self, surface_type: str, expolygon: _FakeExPolygon) -> None:
        self.surface_type = surface_type
        self.expolygon = expolygon
        self.thickness = 0.2
        self.bridge_angle = -1.0
        self.extra_perimeters = 0


class _FakeSurfaceCollection:
    def __init__(self, surfaces: list[_FakeSurface]) -> None:
        self.surfaces = list(surfaces)

    def set(self, surfaces: list[_FakeSurface]) -> None:
        self.surfaces = list(surfaces)


class _FakeRegion:
    def __init__(self, extruder: str = "1", solid_filament: str = "1") -> None:
        self._cfg = {"extruder": extruder, "solid_infill_filament": solid_filament}
        base_exp = _FakeExPolygon(_FakePolygon(), area_val=50000)
        self.slices = _FakeSurfaceCollection([_FakeSurface("stBottom", base_exp)])
        self.fill_surfaces = _FakeSurfaceCollection([_FakeSurface("stBottom", base_exp)])

    def config_value(self, key: str):
        return self._cfg.get(key)


class _FakeLayer:
    def __init__(self, slice_z: float, print_z: float, height: float = 0.2, region: _FakeRegion | None = None) -> None:
        self.slice_z = slice_z
        self.print_z = print_z
        self.height = height
        self._regions = [region or _FakeRegion()]
        self.make_slices_calls = 0

    def regions(self):
        return self._regions

    def make_slices(self) -> None:
        self.make_slices_calls += 1


class _FakeBBox:
    def __init__(self, mn, mx) -> None:
        self.min = mn
        self.max = mx
        self.center = tuple(0.5 * (a + b) for a, b in zip(mn, mx, strict=False))


class _FakeVolume:
    def __init__(self, name: str, *, is_mod: bool = False, extruder: int = 1, mn=(-25.0, -35.0, -1.5), mx=(25.0, 35.0, 1.5)) -> None:
        self.name = name
        self._is_mod = is_mod
        self._extruder = extruder
        self._bb = _FakeBBox(mn, mx)

    def is_model_part(self) -> bool:
        return not self._is_mod

    def is_modifier(self) -> bool:
        return self._is_mod

    def extruder_id(self) -> int:
        return self._extruder

    def bounding_box(self) -> _FakeBBox:
        return self._bb

    def offset(self):
        return (0.0, 0.0, 0.0)

    def rotation(self):
        return (0.0, 0.0, 0.0)

    def scaling_factor(self):
        return (1.0, 1.0, 1.0)

    def mirror(self):
        return (1.0, 1.0, 1.0)


class _FakeInstance:
    def rotation(self):
        return (0.0, 0.0, 0.0)

    def scaling_factor(self):
        return (1.0, 1.0, 1.0)

    def mirror(self):
        return (1.0, 1.0, 1.0)


class _FakeModelObject:
    def __init__(self, name: str, volumes: list[_FakeVolume], *, materials: int = 1, extruder: str = "1") -> None:
        self.name = name
        self._volumes = volumes
        self._materials = materials
        self._extruder = extruder

    def instance_count(self) -> int:
        return 1

    def instance(self, idx: int):
        return _FakeInstance()

    def volumes(self):
        return self._volumes

    def materials_count(self) -> int:
        return self._materials

    def config_value(self, key: str):
        return self._extruder if key == "extruder" else None


class _FakePrintObject:
    def __init__(self, obj_id: int, model_obj: _FakeModelObject, layers: list[_FakeLayer]) -> None:
        self._id = obj_id
        self._model_obj = model_obj
        self._layers = layers

    def id(self) -> int:
        return self._id

    def model_object(self):
        return self._model_obj

    def layers(self):
        return self._layers

    def bounding_box(self):
        return (-25_000_000, -35_000_000, 25_000_000, 35_000_000)

    def config_value(self, key: str):
        return self._model_obj.config_value(key)


def _make_fake_orca():
    orca = types.SimpleNamespace()
    orca.ExecutionResult = types.SimpleNamespace(
        success=lambda msg="": ("success", msg),
        failure=lambda status, msg="": ("failure", status, msg),
    )
    orca.PluginResult = types.SimpleNamespace(Failed="Failed")

    class _BaseCap:
        def __init__(self) -> None:
            self._stored_cfg: dict = {}

        def get_config(self) -> dict:
            return dict(self._stored_cfg)

    orca.slicing = types.SimpleNamespace(
        SlicingPipelineCapabilityBase=_BaseCap,
        Step=types.SimpleNamespace(posSlice="posSlice", posPrepareInfill="posPrepareInfill"),
        unscale=lambda v: v * 1e-6,
    )
    orca.script = types.SimpleNamespace(ScriptPluginCapabilityBase=object)
    orca.host = types.SimpleNamespace(
        Point=_FakePoint,
        Polygon=_FakePolygon,
        ExPolygon=_FakeExPolygon,
        Surface=_FakeSurface,
    )
    return orca


class _FakeCtx:
    def __init__(self, step: str, print_obj: _FakePrintObject | None, cfg: dict[str, str]) -> None:
        self.step = step
        self.object = print_obj
        self._cfg = cfg

    def config_value(self, key: str):
        return self._cfg.get(key)


# ---------------------------------------------------------------------------
# End-to-End & Regression Tests
# ---------------------------------------------------------------------------


class TestPipelineEndToEnd(unittest.TestCase):
    def test_default_auto_stamp_is_off_unless_enabled_or_note_override(self) -> None:
        fake_orca = _make_fake_orca()
        cap_cls, _, _, _ = ofc.build_capabilities(fake_orca)
        cap = cap_cls()

        model_obj = _FakeModelObject("SamplePlate", [_FakeVolume("SamplePlate", extruder=2)], extruder="2")
        layers = [_FakeLayer(0.1 + 0.2 * i, 0.2 * (i + 1)) for i in range(3)]
        print_obj = _FakePrintObject(40, model_obj, layers)

        # Default config has auto_stamp="off": no FCODE modifier -> nothing carved
        res = cap.execute(_FakeCtx("posSlice", print_obj, {"filament_notes": '"";"FCode=\\"SPEHS\\""'}))
        self.assertEqual(res[0], "success")
        self.assertEqual(layers[0].make_slices_calls, 0)

        # Per-filament override FCodeAuto=bottom in Filament Notes enables auto-stamp
        res_note = cap.execute(
            _FakeCtx("posSlice", print_obj, {"filament_notes": '"";"FCode=\\"SPEHS\\" FCodeAuto=bottom"'})
        )
        self.assertEqual(res_note[0], "success")
        self.assertEqual(layers[0].make_slices_calls, 1)

    def test_auto_stamp_and_repeated_pos_prepare_infill_preserves_contrast(self) -> None:
        fake_orca = _make_fake_orca()
        cap_cls, _, _, _ = ofc.build_capabilities(fake_orca)
        cap = cap_cls()
        cap._stored_cfg = {"auto_stamp": "bottom"}

        model_obj = _FakeModelObject("SamplePlate", [_FakeVolume("SamplePlate", extruder=2)], extruder="2")
        layers = [_FakeLayer(0.1 + 0.2 * i, 0.2 * (i + 1)) for i in range(5)]
        print_obj = _FakePrintObject(42, model_obj, layers)
        ctx_cfg = {"filament_notes": '"";"FCode=\\"SPEHS\\""'}

        # 1. posSlice carves layer 0 and caches contrast patch
        res1 = cap.execute(_FakeCtx("posSlice", print_obj, ctx_cfg))
        self.assertEqual(res1[0], "success")
        self.assertEqual(layers[0].make_slices_calls, 1)

        # 2. First posPrepareInfill applies contrast bridge_angle
        res2 = cap.execute(_FakeCtx("posPrepareInfill", print_obj, ctx_cfg))
        self.assertEqual(res2[0], "success")
        angles_first = [s.bridge_angle for s in layers[0].regions()[0].fill_surfaces.surfaces]
        self.assertTrue(any(a >= 0.0 for a in angles_first))

        # 3. Second posPrepareInfill (partial re-slice without posSlice) MUST still apply contrast (P0-1)
        layers[0].regions()[0].fill_surfaces = _FakeSurfaceCollection(
            [_FakeSurface("stBottom", _FakeExPolygon(_FakePolygon(), area_val=50000))]
        )
        res3 = cap.execute(_FakeCtx("posPrepareInfill", print_obj, ctx_cfg))
        self.assertEqual(res3[0], "success")
        angles_second = [s.bridge_angle for s in layers[0].regions()[0].fill_surfaces.surfaces]
        self.assertTrue(any(a >= 0.0 for a in angles_second))

    def test_nofcode_and_fcode_off_skip_engraving(self) -> None:
        fake_orca = _make_fake_orca()
        cap_cls, _, _, _ = ofc.build_capabilities(fake_orca)
        cap = cap_cls()

        # #nofcode in object name
        m1 = _FakeModelObject("Bracket #nofcode", [_FakeVolume("Bracket")])
        l1 = [_FakeLayer(0.1, 0.2)]
        cap.execute(_FakeCtx("posSlice", _FakePrintObject(1, m1, l1), {"filament_notes": 'FCode="SPEHS"'}))
        self.assertEqual(l1[0].make_slices_calls, 0)

        # FCODE:off modifier
        m2 = _FakeModelObject("Bracket", [_FakeVolume("Bracket"), _FakeVolume("FCODE:off", is_mod=True)])
        l2 = [_FakeLayer(0.1, 0.2)]
        cap.execute(_FakeCtx("posSlice", _FakePrintObject(2, m2, l2), {"filament_notes": 'FCode="SPEHS"'}))
        self.assertEqual(l2[0].make_slices_calls, 0)

    def test_execute_catches_unexpected_exceptions_without_aborting_slice(self) -> None:
        fake_orca = _make_fake_orca()
        cap_cls, _, _, _ = ofc.build_capabilities(fake_orca)
        cap = cap_cls()

        class _BrokenCtx:
            step = "posSlice"

            @property
            def object(self):
                raise RuntimeError("Simulated C++ binding error")

        res = cap.execute(_BrokenCtx())
        self.assertEqual(res[0], "success")

    def test_two_color_inlay_when_fcode_modifier_uses_different_filament(self) -> None:
        fake_orca = _make_fake_orca()
        cap_cls, _, _, _ = ofc.build_capabilities(fake_orca)
        cap = cap_cls()

        # Parent object prints in slot 3 (FCode="SPEHS"), FCODE modifier assigned to slot 1 (inlay color)
        mod_vol = _FakeVolume("FCODE", is_mod=True, extruder=1, mn=(-12.0, -3.0, -1.5), mx=(12.0, 3.0, -1.1))
        model_obj = _FakeModelObject(
            "SamplePlate",
            [_FakeVolume("SamplePlate", extruder=3), mod_vol],
            materials=2,
            extruder="3",
        )
        host_reg_l0 = _FakeRegion(extruder="3", solid_filament="3")
        inlay_reg_l0 = _FakeRegion(extruder="1", solid_filament="1")
        l0 = _FakeLayer(0.1, 0.2, region=host_reg_l0)
        l0._regions = [host_reg_l0, inlay_reg_l0]

        # Layer 1 is NOT a target layer (depth_layers=1) — its inlay slice must return to host_reg
        host_reg_l1 = _FakeRegion(extruder="3", solid_filament="3")
        inlay_reg_l1 = _FakeRegion(extruder="1", solid_filament="1")
        l1 = _FakeLayer(0.3, 0.4, region=host_reg_l1)
        l1._regions = [host_reg_l1, inlay_reg_l1]

        print_obj = _FakePrintObject(77, model_obj, [l0, l1])
        ctx_cfg = {"filament_notes": '"FCode=\\"WHITE\\"";"";"FCode=\\"SPEHS\\""'}

        res = cap.execute(_FakeCtx("posSlice", print_obj, ctx_cfg))
        self.assertEqual(res[0], "success")
        self.assertEqual(l0.make_slices_calls, 1)
        self.assertEqual(l1.make_slices_calls, 1)
        # Layer 0 inlay region (slot 1) contains unioned letter surfaces
        self.assertGreaterEqual(len(inlay_reg_l0.slices.surfaces), 1)
        # Layer 0 host region (slot 3) merged background seamlessly via union_ex (no seam split)
        self.assertEqual(len(host_reg_l0.slices.surfaces), 1)
        # Layer 1 host region absorbed the returned inlay footprint
        self.assertEqual(len(host_reg_l1.slices.surfaces), 1)


class TestAuditRegressions(unittest.TestCase):
    def test_merge_config_resilient_to_garbage_and_nan(self) -> None:
        cfg = ofc.merge_config(
            {
                "char_height_mm": "not-a-number",
                "depth_layers": "2.7",
                "margin_pct": 0.0,
                "stroke_ratio": float("nan"),
                "min_stroke_mm": -5.0,
            }
        )
        self.assertEqual(cfg["char_height_mm"], 5.0)
        self.assertEqual(cfg["depth_layers"], 3)
        self.assertEqual(cfg["margin_pct"], 0.0)
        self.assertEqual(cfg["stroke_ratio"], 0.15)
        self.assertEqual(cfg["min_stroke_mm"], 0.20)

    def test_resolve_wall_line_width_handles_comma_separated_nozzles(self) -> None:
        ctx = _FakeCtx("posSlice", None, {"nozzle_diameter": "0.6,0.6", "outer_wall_line_width": "105%"})
        self.assertAlmostEqual(ofc.resolve_wall_line_width_mm(ctx), 0.63, places=4)

    def test_out_of_range_extruder_returns_none_not_slot_one(self) -> None:
        ctx = _FakeCtx("posSlice", None, {"filament_notes": '"FCode=\\"SLOT1\\""'})
        self.assertEqual(ofc.resolve_filament_notes_for_extruder(ctx, 1), 'FCode="SLOT1"')
        self.assertIsNone(ofc.resolve_filament_notes_for_extruder(ctx, 3))

    def test_multi_material_prefers_region_extruder(self) -> None:
        m = _FakeModelObject("Multi", [_FakeVolume("Multi", extruder=1)], materials=2, extruder="1")
        p = _FakePrintObject(10, m, [])
        reg = _FakeRegion(extruder="2", solid_filament="2")
        cands = ofc.resolve_candidate_extruders(reg, p, m)
        self.assertEqual(cands[0], 2)

    def test_parse_modifier_tag_preserves_hyphens_in_text_override(self) -> None:
        self.assertEqual(ofc.parse_modifier_tag("FCODE:bottom:REV-2"), (True, "bottom", "REV-2"))
        self.assertEqual(ofc.parse_modifier_tag("FCODE:top:V1.2-BETA"), (True, "top", "V1.2-BETA"))

    def test_stepped_top_shelf_detected_as_top_not_bottom(self) -> None:
        # Stepped part: total height 20 mm, lower shelf ends at Z = 8 mm (air above Z = 8.2)
        ident = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
        trans = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 7.8], [0, 0, 0, 1]]
        faces = ofc.expand_modifier_to_penetrated_faces(
            name="FCODE",
            local_min=(-10.0, -3.0, -0.3),
            local_max=(10.0, 3.0, 0.3),
            vol_matrix=trans,
            obj_trafo=ident,
            obj_z_max=20.0,
            contains_bottom_xy=lambda x, y: True,
            contains_top_xy=lambda x, y: False,
            contains_mid_xy=lambda x, y: True,
            contains_above_top_xy=lambda x, y: False,
        )
        self.assertEqual([f.placement for f in faces], ["top"])

    def test_version_consistency_across_repo(self) -> None:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "filament_code_stamp.py"), encoding="utf-8") as f:
            py_text = f.read()
        with open(os.path.join(root, "pyproject.toml"), encoding="utf-8") as f:
            toml_text = f.read()
        m_py = re.search(r'^#\s*version\s*=\s*"([^"]+)"', py_text, flags=re.MULTILINE)
        m_toml = re.search(r'^version\s*=\s*"([^"]+)"', toml_text, flags=re.MULTILINE)
        self.assertIsNotNone(m_py)
        self.assertIsNotNone(m_toml)
        assert m_py and m_toml
        self.assertEqual(ofc.PLUGIN_VERSION, m_py.group(1))
        self.assertEqual(ofc.PLUGIN_VERSION, m_toml.group(1))


if __name__ == "__main__":
    unittest.main()
