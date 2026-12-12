<p align="center">
  <img src="assets/listing.png" alt="Filament Code Stamp Icon" width="140" />
</p>

<h1 align="center">Filament Code Stamp for OrcaSlicer</h1>

<p align="center">
  <strong>Automatic multi-face filament traceability for OrcaSlicer 2.5+</strong><br/>
  Engraves your active filament's identification code (from <code>Filament Notes</code>, e.g. <code>FCode="SPEHS"</code>) directly during slicing — with automatic contrasting nozzle direction and two-color flush inlay support.
</p>

<p align="center">
  <a href="https://github.com/Summoned8891/orca-filament-code/actions/workflows/ci.yml"><img src="https://github.com/Summoned8891/orca-filament-code/actions/workflows/ci.yml/badge.svg" alt="CI Status" /></a>
  <img src="https://img.shields.io/badge/OrcaSlicer-2.5%2B-00ae66?style=flat" alt="OrcaSlicer 2.5+" />
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/Dependencies-Zero-00ae66?style=flat" alt="Zero Dependencies" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat" alt="MIT License" /></a>
</p>

---

<p align="center">
  <img src="assets/demo_workflow.gif" alt="Filament Code Stamp workflow animation" width="820" />
</p>

## Why Filament Code Stamp?

When printing batches of parts across multiple spools, brands, or material formulations (e.g. Sunlu HS PETG vs. PETG Basic vs. Matte PLA), it is impossible to tell which filament was used weeks later.

**Filament Code Stamp** solves this automatically inside OrcaSlicer:
- Set `FCode="SPEHS"` **once** in each filament profile's **Notes**.
- Every time you slice — even when switching spools or slots in an AMS / multi-filament box — the active filament's code is carved cleanly into the model at `Step.posSlice` (before walls and infill are generated), with a contrasting first-layer infill direction applied automatically at `Step.posPrepareInfill`.

---

## Key Features

- **Explicit `FCODE` Modifier placement (default) &amp; `.3mf` persistence:** Nothing is stamped unexpectedly on parts you want spotless. Right-click any model → **Add Modifier → Cube**, rename it to `FCODE`, and place it on any **bottom**, **top**, or **vertical side wall**. In `auto` mode, the plugin engraves **every external surface the Modifier penetrates** at exact shallow depth (`depth_layers × outer_wall_line_width` on side walls) — and your placement stays saved inside `.3mf` projects.
- **Optional Auto-Stamp (global or per-filament):** Want automatic bottom-layer stamping on every part without adding a Modifier? Enable `Auto-Stamp → Auto bottom` in **Plugins → Config**, or enable it **per filament** by adding `FCodeAuto=bottom` to that filament's **Notes** (opt out per part with `#nofcode` or `FCODE:off`).
- **Automatic contrasting first-layer nozzle direction:** Splits layer-0 `fill_surfaces` at `Step.posPrepareInfill` and assigns a contrasting `bridge_angle` (e.g. `0°` against a `45°` bottom) inside the stamp rectangle automatically — zero manual `Infill direction` setup required.
- **Two-color flush filament inlay (AMS / multi-extruder):** Want the code printed in a second color instead of a recessed gap? Assign a different filament slot to your `FCODE` Modifier (e.g. model on slot 3, `FCODE` Modifier on slot 1) — the plugin automatically prints only the letters in the Modifier's filament while keeping the surrounding background in the model's filament (and still reads `FCode` from the model's filament!).
- **Multi-face Modifier engraving:** Automatically detects bottom, top (including stepped shelves), and all 4 vertical side-wall faces with proper left-to-right reading orientation on each face.
- **Built-in Stencil &amp; Block vector fonts (zero dependencies):**
  - **Stencil (default):** Bridged characters (`A, B, D, O, P, Q, R, 0, 4, 6, 8, 9`) prevent detached floating islands from peeling off the build plate on the first layer.
  - **Block Sans:** Solid sans-serif glyphs ideal for top surfaces and vertical side walls.
  - Automatic diacritic transliteration (`Ł→L`, `Ś→S`, `Ä→A`, etc.).
- **Live SVG Config UI &amp; Diagnostics:** Preview font style, stroke thickness, spacing, border frame, and contrasting nozzle angle live inside **Plugins → Config**, and verify active filament slots with **FCode: Setup Check**.
- **Zero external dependencies &amp; zero permission popups:** Pure Python — installs cleanly on Windows, macOS, and Linux without `numpy` or filesystem audit prompts.

---

## Gallery

| Live SVG Config UI | First-Layer Preview (`SPEHS`) | Vertical Side-Wall Engraving |
| :---: | :---: | :---: |
| <img src="assets/screenshot_config_ui.png" alt="Config UI with live SVG preview" width="280" /> | <img src="assets/screenshot_bottom_preview.png" alt="First layer preview" width="280" /> | <img src="assets/screenshot_side_wall.png" alt="Side wall engraving" width="280" /> |

---

## Requirements

- **OrcaSlicer 2.5.0 or newer** (embedded Python plugin system).
- **Zero external Python dependencies.**

---

## Installation

### Option 1 — Orca Cloud / Plugin Hub *(recommended)*
1. Open **OrcaSlicer** and sign in to your Orca Cloud account.
2. Go to **Plugins → Browse plugins**, search for **Filament Code Stamp**, and click **Subscribe**.
3. Click **Refresh** in the Plugins dialog and check **Activate**.

### Option 2 — Install from GitHub Releases (`.py` or `.whl`)
1. Download `filament_code_stamp.py` (or the `.whl` package) from the [latest Release](https://github.com/Summoned8891/orca-filament-code/releases/latest).
2. In OrcaSlicer: **Plugins → Install plugin** → select the downloaded file and check **Activate**.

### Option 3 — Local Windows Development Script
Clone this repository and run `install_local.bat`, then restart OrcaSlicer.

---

## Quick Start (One-Time Setup)

1. **Enable in your Process preset (once)**
   - Switch **Process** to **Global** (toggle **Advanced** on) → **Others → Slicing Pipeline Plugin** → **+ Add plugin** → **Filament Code Stamp**.
   - Click the **Save** icon next to your process preset so it stays active for all future prints.
2. **Tag your filament profiles**
   - Open **Filament Settings → Notes** for each filament profile and add:
     ```text
     FCode="SPEHS"
     ```
     *(Also supports `FCode=SPEHS`, `FCode='SPEHS'`, or `FCode: SPEHS` anywhere inside multiline notes.)*
3. **Place an `FCODE` Modifier &amp; slice!**
   - Right-click your model → **Add Modifier → Cube** → rename it to `FCODE`, size and move it onto the surface you want marked (bottom, top, or side wall), and click **Slice plate**.
   - *(Optional)* To stamp parts automatically on layer 0 without placing a Modifier, either enable **Auto-Stamp** in *Plugins → Config* or add `FCodeAuto=bottom` to a filament's **Notes**.

---

## Manual Placement &amp; Modifier Overrides

<p align="center">
  <img src="assets/manual_workflow.gif" alt="Step-by-step manual FCODE modifier workflow" width="820" />
</p>

Whenever you want to move, rotate, resize, disable, or place a stamp on a **top** or **side** wall, attach a Modifier volume (Right-click model → **Add Modifier → Cube** and rename it, or **Add Modifier → Load...** and pick a template from `stamps/`):

| Modifier / Object Name | Behavior |
|---|---|
| *(none)* | No stamp by default (unless **Auto-Stamp** is enabled in Config UI or `FCodeAuto=bottom` is set in Filament Notes) |
| `#nofcode` in object name or `FCODE:off` modifier | Opt out — skip engraving on this object |
| `FCODE` or `FCODE.stl` | Auto multi-face: engraves every external surface penetrated by the Modifier |
| `FCODE:bottom` | Force bottom face only (mirrored if enabled) |
| `FCODE:top` | Force top face only (unmirrored) |
| `FCODE:side` | Force vertical side-wall engraving (`depth_layers × outer_wall_line_width`) |
| `FCODE:bottom:REV2` | Force face + literal text override (`REV2`), ignoring `Filament Notes` |

Pre-sized templates are included in [`stamps/`](stamps/):
- `stamps/FCODE.stl` (`24 × 6 × 0.6 mm` — standard bottom/top stamp)
- `stamps/FCODE_small.stl` (`16 × 4.5 × 0.6 mm` — compact parts)
- `stamps/FCODE_side.stl` (`24 × 0.8 × 6 mm` — vertical side-wall stamp)

---

## Coming in OrcaSlicer 2.6+ (One-Click `FCODE` Workflow)

<p align="center">
  <img src="assets/orca_26_preview.gif" alt="Simulated one-click FCODE workflow in OrcaSlicer 2.6+" width="820" />
</p>

In **OrcaSlicer 2.5.x**, Python plugins cannot yet insert new modifier geometry directly onto the build plate, so manual placement takes 4 small steps (*Add Modifier → Cube → Rename to `FCODE` → Scale &amp; Move*).

As soon as **OrcaSlicer 2.6+** releases with the `orca.host.tools` API (`part_add` / `object_rename`), **Filament Code Stamp** automatically unlocks two built-in one-click actions — **no plugin update required**:

- **Plugins → `Add FCODE Stamp`:** Inserts a pre-named `FCODE` modifier (`24 × 6 × 1.2 mm`) directly onto the selected object at `Z = 0`. Just drag it wherever you want and slice.
- **Plugins → `FCode: Add Stamp to All Objects`:** Attaches a movable `FCODE` modifier to every object on the plate in a single click so you can quickly reposition each one before slicing.

| Workflow Step | OrcaSlicer 2.5.x (today) | OrcaSlicer 2.6+ (`orca.host.tools`) |
|---|---|---|
| Add `FCODE` modifier to a part | Right-click → *Add Modifier → Cube* → Rename `FCODE` → Scale → Move | **1 click:** *Plugins → Add FCODE Stamp* → Drag &amp; Slice |
| Stamp multiple parts on a plate | Repeat per object (or enable optional Auto-Stamp) | **1 click:** *Plugins → FCode: Add Stamp to All Objects* |
| Multi-face engraving (bottom / top / side) | ✅ Full support | ✅ Full support |
| Automatic contrasting nozzle angle (`posPrepareInfill`) | ✅ Full support | ✅ Full support |
| Two-color flush filament inlay (AMS / multi-extruder) | ✅ Full support | ✅ Full support |
| Live SVG Config UI &amp; `FCode: Setup Check` | ✅ Full support | ✅ Full support |

---

## Troubleshooting / FAQ

- **Nothing was engraved after slicing:**
  1. Verify **Filament Code Stamp** is both **Activated** in *Plugins* **and** added under *Process (Global) → Others → Slicing Pipeline Plugin* (remember to click **Save** on your process preset).
  2. Run **FCode: Setup Check** from *Plugins* or *Speed Dial* to confirm your active filament slot has `FCode="..."` in *Filament Settings → Notes*.
  3. If using Auto-Stamp on a very small or hollow bottom face, lower `Min Auto-Stamp Height (mm)` under *Advanced Settings* or place an explicit `FCODE` Modifier.
- **First-layer letters look too tight or faint:**
  - Increase `Letter Spacing` (default `0.38`) or `Depth (layers)` to `2` in **Plugins → Config**, and keep `Font Style` set to **Stencil** with `Min Groove Width >= 0.45 mm` for a 0.4 mm nozzle.

---

## Known Limitations

- **Auto-Stamp orientation:** Automatically tests `0°` and `90°` alignments on layer 0; for narrow parts rotated at arbitrary diagonal angles, place an explicit `FCODE` Modifier.
- **Curved / slanted side walls:** Side-wall depth is currently probed once at the Modifier's vertical midpoint — best suited for flat vertical walls.
- **OrcaSlicer 2.5.x one-click insertion:** Adding movable `FCODE` cubes programmatically requires `orca.host.tools` (OrcaSlicer 2.6+). On 2.5.x, zero-click Auto-Stamp works automatically and manual placement uses *Add Modifier → Cube* (or *Load… `stamps/FCODE.stl`*).

---

## Development &amp; Testing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the modular package architecture and guidelines.

Run the full offline unit &amp; mocked pipeline test suite (no OrcaSlicer runtime required):

```bash
python -m unittest discover -s tests -v
```

Build a wheel package for Orca Cloud / GitHub Releases:

```bash
python -m build --wheel
```

---

## License

MIT License — see [LICENSE](LICENSE).
