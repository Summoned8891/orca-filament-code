# Changelog

## 0.5.3 — 2026-12-12
- **Manual-first default (`auto_stamp = "off"`):** Auto-Stamp is now disabled by default so models are only engraved where you explicitly place an `FCODE` Modifier (can still be enabled globally in Config UI).
- **Per-filament Auto-Stamp override in Filament Notes:** Added `FCodeAuto=bottom` / `FCodeAuto=on` / `FCodeAuto=off` support in `filament_notes` so you can enable automatic bottom-layer stamping selectively for specific filament profiles.
- **Documentation &amp; 2.6+ preview:** Added a simulated GIF (`assets/orca_26_preview.gif`) and side-by-side comparison explaining how the upcoming OrcaSlicer 2.6+ `orca.host.tools` API simplifies placement to a single click.

## 0.5.2 — 2026-12-12
- **Two-color flush filament inlay fixes:**
  - Union overlapping stroke capsules (`ExPolygon.union_ex`) into clean disjoint letter polygons before slicing so OrcaSlicer never drops self-overlapping positive islands.
  - Enforce printable minimum stroke width (`>= 1.55 × wall_line_width`, ~`0.65 mm`) for positive inlay letters and `>= 2.05 × wall_line_width` (~`0.86 mm`, 2 wall loops deep) for side-wall inlay so letters print cleanly in both Classic and Arachne wall generators.
  - Union returned modifier background seamlessly back into `host_region.slices`, eliminating visible perimeter seams around the modifier box.
  - Return non-letter margin layers and interior layers overlapped by the modifier box back to the host filament (scoped to the modifier's XY footprint) so there are zero stray color blocks or wasted filament swaps.
  - Prioritize explicit `extruder` over `wall_filament`/`solid_infill_filament` when matching inlay regions.

## 0.5.1 — 2026-12-12
- **Two-color flush filament inlay:** Assigning a different filament slot to an `FCODE` Modifier (e.g. object on slot 3 `SPEHS`, Modifier on slot 1 white) now automatically prints the `SPEHS` letters flush in the Modifier's filament while keeping the surrounding area in the parent object's filament.
- **Updated Plugin Hub icon (`assets/listing.png`):** Redesigned to accurately show flat, debossed/recessed stencil letters carved *into* the first layer (no raised plaque).

## 0.5.0 — 2026-12-12
- **Modular package architecture:** Split the monolithic script into clean, well-documented modules under `orca_filament_code/` (`config.py`, `fonts.py`, `geometry.py`, `ui.py`, `pipeline.py`) with a thin `filament_code_stamp.py` local entry wrapper.
- **Reliability & bug fixes (from joint code audit):**
  - Preserved contrasting first-layer infill patches across partial re-slices (`.get()` instead of `.pop()` in `Step.posPrepareInfill`).
  - Added defensive `try/except` around `execute()` and safe per-field fallbacks in `merge_config()` so malformed config or geometry never aborts slicing.
  - Fixed multi-material extruder resolution and prevented out-of-range extruder indices from falling back to slot 1 notes.
  - Added stepped top-shelf detection (`contains_above_top_xy`) and switched top/bottom Z bounds to object-local `slice_z` for raft compatibility.
  - Fixed Config UI saving `margin_pct = 0`, comma-separated `nozzle_diameter` parsing (`"0.6,0.6"`), hyphenated text overrides (`FCODE:bottom:REV-2`), dynamic font `<select>` options via `register_font()`, bridged stencil `#`, and `Setup Check` reading `notes_key` from active config.
- **Community & CI hardening:** Added mocked end-to-end `execute()` tests (39 tests total), `ruff` linting, Windows+Linux CI matrix, least-privilege GitHub Actions permissions, SPDX `pyproject.toml` (zero setuptools warnings), `stamps.zip` in releases, `CONTRIBUTING.md`, and GitHub Issue/PR templates.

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
