# Changelog

## 0.4.0 — 2026-12-12
- **Multi-face engraving:** An `FCODE` Modifier now automatically engraves **every external surface it penetrates** (e.g. both sides of a thin vertical wall, both bottom and top of a thin plate, or two adjacent walls at a corner), always keeping exact shallow depth and proper left-to-right reading orientation on each face.
- **Batch stamp action (OrcaSlicer 2.6+):** Added `FCode: Add Stamp to All Objects` script capability to attach movable `FCODE` Modifiers to every object on the build plate in one click (with clean Auto-Stamp guidance on OrcaSlicer 2.5.x).

## 0.3.3 — 2026-12-12
- Exact side-wall engraving depth (`depth_layers * outer_wall_line_width` or `depth_mm`) via binary search of the actual wall surface, eliminating over-deep pockets and bridging artifacts.
- Through-wall support for modifiers crossing a thin vertical wall.

## 0.3.0 — 2026-12-12
- **Zero-click Auto-Stamp** on layer 0 (`auto_stamp = "bottom"` by default), avoiding center holes and skipping tiny parts; opt out per object via `#nofcode` or `FCODE:off`.
- **Automatic contrasting first-layer nozzle angle** at `Step.posPrepareInfill` via `Surface.bridge_angle` (no manual `Infill direction` setup required).
- Optional engraved border frame (`frame_enabled`), live SVG preview in Config UI, Basic/Advanced layout, single-source defaults, `FCode: Setup Check` diagnostic action, and diacritic transliteration.

## 0.2.0 — 2026-12-12
- Pure-Python 4x4 transform math (removed `numpy` dependency — zero external packages, zero file-open permission prompts).
- Full parser for OrcaSlicer's serialized multi-extruder `filament_notes`.
- Ready-to-use STL templates (`stamps/FCODE.stl`, `FCODE_small.stl`, `FCODE_side.stl`).

## 0.1.0 — 2026-12-12
- Initial release with `Step.posSlice` carving, built-in Stencil & Block vector fonts, and native Config UI.
