# Contributing to Filament Code Stamp

Thank you for your interest in contributing! This plugin is designed to stay **zero-dependency**, fast, and easy to maintain.

## Repository Layout

```text
orca_filament_code/
  __init__.py   # Public package exports & wheel @orca.plugin entry point
  config.py     # PLUGIN_VERSION, DEFAULT_CONFIG, safe validation & parsers
  fonts.py      # Vector stroke font engine (Stencil + Block) & register_font()
  geometry.py   # Pure-Python 4x4 transforms, multi-face wall detection & Auto-Stamp
  ui.py         # Native HTML/SVG Config UI (single-source defaults)
  pipeline.py   # OrcaSlicer SlicingPipeline & Script capability bindings
filament_code_stamp.py  # Thin PEP 723 local .py entry wrapper
tests/                  # Offline unit & mocked end-to-end tests
stamps/                 # Pre-sized binary STL Modifier templates
```

## Development Setup

1. Clone the repository:
   ```bash
   git clone https://github.com/Summoned8891/orca-filament-code.git
   cd orca-filament-code
   ```
2. Run the full offline test suite (no OrcaSlicer runtime needed):
   ```bash
   python -m unittest discover -s tests -v
   ```
3. Check formatting and lint rules with `ruff`:
   ```bash
   ruff check orca_filament_code filament_code_stamp.py tests generate_stamps.py
   ```
4. Test live inside OrcaSlicer (Windows):
   - Run `install_local.bat` and restart OrcaSlicer.

## Guidelines

- **Zero external runtime dependencies:** Do not add `numpy`, `shapely`, `Pillow`, etc. as runtime dependencies — OrcaSlicer's CPython audit hook prompts for file permissions on large compiled wheels.
- **Add tests for every bug fix or feature:** Pure geometry/font/config logic belongs in `config.py`, `fonts.py`, or `geometry.py`, and OrcaSlicer pipeline behavior should be covered via the mocked `orca` tests in `tests/`.
- **Adding custom fonts:** Use `register_font(name, label, glyphs)` in `orca_filament_code/fonts.py`. All characters in Stencil styles must bridge closed loops so no detached islands form on the first layer.
- **Version bumps:** Update `PLUGIN_VERSION` in `orca_filament_code/config.py`, `[tool.orcaslicer.plugin].version` in `pyproject.toml`, and the PEP 723 header in `filament_code_stamp.py` (CI verifies all three match).
