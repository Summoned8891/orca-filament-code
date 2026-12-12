"""Native HTML/SVG Configuration UI rendered inside OrcaSlicer's Plugins dialog.

Defaults and font glyphs are injected directly from Python (single source of
truth — no duplicated default constants in JavaScript).
"""

from __future__ import annotations

import html
import json

from .config import DEFAULT_CONFIG
from .fonts import FONT_GLYPHS, FONT_LABELS


def build_config_ui_html() -> str:
    """Build the complete HTML document for OrcaSlicer's sandboxed Config UI."""
    defaults_json = json.dumps(DEFAULT_CONFIG).replace("<", "\\u003c")
    glyphs_json = json.dumps(FONT_GLYPHS).replace("<", "\\u003c")
    font_options = "\n".join(
        f'        <option value="{html.escape(key)}">{html.escape(FONT_LABELS.get(key, key.title()))}</option>'
        for key in FONT_GLYPHS
    )

    template = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0;
    padding: 16px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    font-size: 13px;
    color: var(--orca-text-primary, #e6e6e6);
    background: var(--orca-bg-primary, #1f2228);
  }
  h2 { margin: 0 0 4px 0; font-size: 16px; font-weight: 600; }
  .sub { margin: 0 0 12px 0; font-size: 12px; color: var(--orca-text-secondary, #9aa4b2); }
  .preview-card {
    margin-bottom: 14px;
    padding: 10px 12px;
    border-radius: 8px;
    border: 1px solid var(--orca-border, #3a404c);
    background: var(--orca-bg-secondary, #252a33);
  }
  .preview-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 6px;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--orca-text-secondary, #9aa4b2);
  }
  #previewSvg {
    width: 100%;
    height: 76px;
    border-radius: 6px;
    background: #1a2138;
    display: block;
  }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px 14px; }
  .field { display: flex; flex-direction: column; gap: 4px; }
  .field.full { grid-column: 1 / -1; }
  label { font-size: 12px; font-weight: 500; color: var(--orca-text-secondary, #b5bec9); }
  input[type="text"], input[type="number"], select {
    padding: 6px 8px;
    border-radius: 6px;
    border: 1px solid var(--orca-border, #3a404c);
    background: var(--orca-bg-secondary, #2a2f38);
    color: var(--orca-text-primary, #f0f0f0);
    font-size: 13px;
  }
  .check-row { display: flex; align-items: center; gap: 8px; padding: 3px 0; }
  details {
    margin-top: 12px;
    padding: 10px 12px;
    border-radius: 8px;
    border: 1px solid var(--orca-border, #3a404c);
    background: rgba(255,255,255,0.02);
  }
  summary { cursor: pointer; font-weight: 600; font-size: 12px; color: var(--orca-text-secondary, #b5bec9); }
  details[open] summary { margin-bottom: 10px; }
  .hint {
    margin-top: 12px;
    padding: 8px 10px;
    border-radius: 6px;
    background: rgba(0, 174, 102, 0.10);
    border: 1px solid rgba(0, 174, 102, 0.30);
    font-size: 12px;
    line-height: 1.45;
  }
  .actions { margin-top: 14px; display: flex; gap: 8px; justify-content: flex-end; }
  button {
    padding: 7px 14px;
    border-radius: 6px;
    border: 1px solid var(--orca-border, #3a404c);
    background: var(--orca-bg-secondary, #2f3540);
    color: var(--orca-text-primary, #f0f0f0);
    cursor: pointer;
    font-size: 13px;
  }
  button.primary {
    background: var(--orca-accent, #00ae66);
    border-color: var(--orca-accent, #00ae66);
    color: #fff;
    font-weight: 600;
  }
  .status { margin-right: auto; align-self: center; font-size: 12px; color: var(--orca-accent, #00ae66); }
</style>
</head>
<body>
  <h2>Filament Code Stamp</h2>
  <p class="sub">Engraves your active filament code from <code>Filament Notes</code> (e.g. <code>FCode="SPEHS"</code>) wherever you place an <code>FCODE</code> Modifier.</p>

  <div class="preview-card">
    <div class="preview-head">
      <span>Bottom-Layer Preview (as read when part is flipped)</span>
      <span id="previewMeta">SPEHS</span>
    </div>
    <svg id="previewSvg" viewBox="0 0 320 76" preserveAspectRatio="xMidYMid meet"></svg>
  </div>

  <div class="grid">
    <div class="field full">
      <div class="check-row">
        <input id="enabled" type="checkbox">
        <label for="enabled">Enable automatic filament code engraving during slicing</label>
      </div>
    </div>

    <div class="field">
      <label for="auto_stamp">Auto-Stamp Mode</label>
      <select id="auto_stamp">
        <option value="off">Manual only — requires FCODE modifier (default)</option>
        <option value="bottom">Auto bottom — stamp every part on layer 0</option>
      </select>
    </div>

    <div class="field">
      <label for="char_height_mm">Auto-Stamp Character Height (mm)</label>
      <input id="char_height_mm" type="number" min="2.5" max="30" step="0.5">
    </div>

    <div class="field">
      <label for="font_style">Font Style</label>
      <select id="font_style">
__FONT_OPTIONS__
      </select>
    </div>

    <div class="field">
      <label for="depth_layers">Engraving Depth (layers)</label>
      <input id="depth_layers" type="number" min="1" max="20" step="1">
    </div>

    <div class="field">
      <div class="check-row" style="margin-top: 18px;">
        <input id="contrast_infill" type="checkbox">
        <label for="contrast_infill">Contrasting nozzle angle in stamp area</label>
      </div>
    </div>

    <div class="field" id="contrast_angle_wrap">
      <label for="contrast_angle_deg">Stamp Nozzle Angle (deg)</label>
      <input id="contrast_angle_deg" type="number" min="0" max="179" step="15">
    </div>

    <div class="field full">
      <div class="check-row">
        <input id="frame_enabled" type="checkbox">
        <label for="frame_enabled">Engrave thin border frame around the code</label>
      </div>
    </div>
  </div>

  <details>
    <summary>Advanced Settings</summary>
    <div class="grid">
      <div class="field">
        <label for="notes_key">Filament Notes Key</label>
        <input id="notes_key" type="text">
      </div>
      <div class="field">
        <label for="modifier_prefix">Modifier Name Prefix</label>
        <input id="modifier_prefix" type="text">
      </div>
      <div class="field">
        <label for="min_char_height_mm">Min Auto-Stamp Height (mm)</label>
        <input id="min_char_height_mm" type="number" min="2.0" max="15" step="0.5">
      </div>
      <div class="field">
        <label for="placement_mode">Modifier Default Placement</label>
        <select id="placement_mode">
          <option value="auto">Auto (all penetrated faces)</option>
          <option value="bottom">Bottom (1st layer)</option>
          <option value="top">Top surface</option>
          <option value="side">Side wall</option>
        </select>
      </div>
      <div class="field">
        <label for="depth_mode">Depth Mode</label>
        <select id="depth_mode">
          <option value="layers">By layer count</option>
          <option value="mm">By millimeters (mm)</option>
        </select>
      </div>
      <div class="field" id="depth_mm_wrap" style="display:none;">
        <label for="depth_mm">Depth (mm)</label>
        <input id="depth_mm" type="number" min="0.08" max="5.0" step="0.05">
      </div>
      <div class="field">
        <label for="stroke_ratio">Stroke Thickness Ratio (0.08 – 0.35)</label>
        <input id="stroke_ratio" type="number" min="0.08" max="0.35" step="0.01">
      </div>
      <div class="field">
        <label for="min_stroke_mm">Min Groove Width (mm)</label>
        <input id="min_stroke_mm" type="number" min="0.20" max="2.0" step="0.05">
      </div>
      <div class="field">
        <label for="margin_pct">Inner Margin (%)</label>
        <input id="margin_pct" type="number" min="0" max="40" step="1">
      </div>
      <div class="field">
        <label for="letter_spacing">Letter Spacing (0.05 – 1.0)</label>
        <input id="letter_spacing" type="number" min="0.05" max="1.0" step="0.04">
      </div>
      <div class="field">
        <label for="quick_primitive">Quick-Add Primitive (optional)</label>
        <select id="quick_primitive">
          <option value="none">Disabled (only FCODE* modifiers — recommended)</option>
          <option value="torus">Torus (Generic-Torus)</option>
          <option value="disc">Disc (Generic-Disc)</option>
          <option value="cone">Cone (Generic-Cone)</option>
          <option value="text">Text (text_shape)</option>
        </select>
      </div>
      <div class="field">
        <label for="missing_code_behavior">When FCode Is Missing</label>
        <select id="missing_code_behavior">
          <option value="skip">Skip (do not engrave)</option>
          <option value="fallback">Engrave fallback text</option>
        </select>
      </div>
      <div class="field" id="fallback_wrap" style="display:none;">
        <label for="fallback_text">Fallback Text</label>
        <input id="fallback_text" type="text">
      </div>
      <div class="field full">
        <div class="check-row">
          <input id="mirror_bottom" type="checkbox">
          <label for="mirror_bottom">Mirror text on bottom face (readable when flipping the part)</label>
        </div>
      </div>
    </div>
  </details>

  <div class="hint">
    <strong>One-time setup:</strong>
    1) Enable <strong>Filament Code Stamp</strong> in <em>Process (Global) → Others → Slicing pipeline plugins</em> and save your process preset.
    2) Add <code>FCode="SPEHS"</code> to <em>Filament Settings → Notes</em>.
    3) Click <strong>Slice plate</strong> — every part is stamped automatically! To disable on one part, add <code>#nofcode</code> to its name or attach an <code>FCODE:off</code> modifier.
  </div>

  <div class="actions">
    <span class="status" id="status"></span>
    <button type="button" id="restoreBtn">Restore Defaults</button>
    <button type="button" class="primary" id="saveBtn">Save</button>
  </div>

<script>
(function () {
  var DEFAULTS = __DEFAULTS_JSON__;
  var GLYPHS = __GLYPHS_JSON__;

  function el(id) { return document.getElementById(id); }
  function numFloat(id, fallback) {
    var v = parseFloat(el(id).value);
    return Number.isFinite(v) ? v : fallback;
  }
  function numInt(id, fallback) {
    var v = parseInt(el(id).value, 10);
    return Number.isFinite(v) ? v : fallback;
  }

  function updateVisibility() {
    el("depth_mm_wrap").style.display = el("depth_mode").value === "mm" ? "" : "none";
    el("fallback_wrap").style.display = el("missing_code_behavior").value === "fallback" ? "" : "none";
    el("contrast_angle_wrap").style.opacity = el("contrast_infill").checked ? "1" : "0.45";
  }

  function renderPreview() {
    var svg = el("previewSvg");
    var style = el("font_style").value || "stencil";
    var glyphs = GLYPHS[style] || GLYPHS.stencil;
    var strokeRatio = numFloat("stroke_ratio", DEFAULTS.stroke_ratio);
    var spacing = numFloat("letter_spacing", DEFAULTS.letter_spacing);
    var contrastOn = el("contrast_infill").checked;
    var angleDeg = numFloat("contrast_angle_deg", DEFAULTS.contrast_angle_deg);
    var frameOn = el("frame_enabled").checked;
    var sample = "SPEHS";

    var ns = "http://www.w3.org/2000/svg";
    while (svg.firstChild) svg.removeChild(svg.firstChild);

    var defs = document.createElementNS(ns, "defs");
    var patBg = document.createElementNS(ns, "pattern");
    patBg.setAttribute("id", "bgHatch");
    patBg.setAttribute("width", "6");
    patBg.setAttribute("height", "6");
    patBg.setAttribute("patternUnits", "userSpaceOnUse");
    patBg.setAttribute("patternTransform", "rotate(45)");
    var lBg = document.createElementNS(ns, "line");
    lBg.setAttribute("x1", "0"); lBg.setAttribute("y1", "0");
    lBg.setAttribute("x2", "0"); lBg.setAttribute("y2", "6");
    lBg.setAttribute("stroke", "#2e3d78"); lBg.setAttribute("stroke-width", "2.2");
    patBg.appendChild(lBg);
    defs.appendChild(patBg);

    var patIn = document.createElementNS(ns, "pattern");
    patIn.setAttribute("id", "stampHatch");
    patIn.setAttribute("width", "6");
    patIn.setAttribute("height", "6");
    patIn.setAttribute("patternUnits", "userSpaceOnUse");
    patIn.setAttribute("patternTransform", "rotate(" + (contrastOn ? (90 - angleDeg) : 45) + ")");
    var lIn = document.createElementNS(ns, "line");
    lIn.setAttribute("x1", "0"); lIn.setAttribute("y1", "0");
    lIn.setAttribute("x2", "0"); lIn.setAttribute("y2", "6");
    lIn.setAttribute("stroke", contrastOn ? "#3e57a8" : "#2e3d78");
    lIn.setAttribute("stroke-width", "2.2");
    patIn.appendChild(lIn);
    defs.appendChild(patIn);
    svg.appendChild(defs);

    var bgRect = document.createElementNS(ns, "rect");
    bgRect.setAttribute("x", "0"); bgRect.setAttribute("y", "0");
    bgRect.setAttribute("width", "320"); bgRect.setAttribute("height", "76");
    bgRect.setAttribute("fill", "url(#bgHatch)");
    svg.appendChild(bgRect);

    var boxW = 210, boxH = 54, bx = (320 - boxW) / 2, by = (76 - boxH) / 2;
    var stampRect = document.createElementNS(ns, "rect");
    stampRect.setAttribute("x", bx); stampRect.setAttribute("y", by);
    stampRect.setAttribute("width", boxW); stampRect.setAttribute("height", boxH);
    stampRect.setAttribute("fill", "url(#stampHatch)");
    if (frameOn) {
      stampRect.setAttribute("stroke", "#f0a030");
      stampRect.setAttribute("stroke-width", "2.5");
    }
    svg.appendChild(stampRect);

    var aspect = 0.65;
    var totalNorm = sample.length * aspect + (sample.length - 1) * aspect * spacing;
    var chH = Math.min(34, (boxW - 28) / totalNorm);
    var chW = chH * aspect;
    var adv = chW * (1 + spacing);
    var startX = 160 - 0.5 * (totalNorm * chH);
    var baseY = 38 + 0.5 * chH;
    var sw = Math.max(2.2, chH * strokeRatio);

    for (var i = 0; i < sample.length; i++) {
      var segs = glyphs[sample[i]] || [];
      var ox = startX + i * adv;
      for (var j = 0; j < segs.length; j++) {
        var s = segs[j];
        var line = document.createElementNS(ns, "line");
        line.setAttribute("x1", (ox + s[0][0] * chW).toFixed(1));
        line.setAttribute("y1", (baseY - s[0][1] * chH).toFixed(1));
        line.setAttribute("x2", (ox + s[1][0] * chW).toFixed(1));
        line.setAttribute("y2", (baseY - s[1][1] * chH).toFixed(1));
        line.setAttribute("stroke", "#141820");
        line.setAttribute("stroke-width", sw.toFixed(1));
        line.setAttribute("stroke-linecap", "round");
        svg.appendChild(line);
      }
    }
    el("previewMeta").textContent = sample + " · " + style + (contrastOn ? (" · " + angleDeg + "°") : "");
  }

  function apply(cfg) {
    var c = Object.assign({}, DEFAULTS, cfg || {});
    el("enabled").checked = !!c.enabled;
    el("auto_stamp").value = c.auto_stamp;
    el("char_height_mm").value = c.char_height_mm;
    el("min_char_height_mm").value = c.min_char_height_mm;
    el("notes_key").value = c.notes_key;
    el("modifier_prefix").value = c.modifier_prefix;
    el("quick_primitive").value = c.quick_primitive;
    el("font_style").value = c.font_style;
    el("placement_mode").value = c.placement_mode;
    el("depth_mode").value = c.depth_mode;
    el("depth_layers").value = c.depth_layers;
    el("depth_mm").value = c.depth_mm;
    el("contrast_infill").checked = !!c.contrast_infill;
    el("contrast_angle_deg").value = c.contrast_angle_deg;
    el("frame_enabled").checked = !!c.frame_enabled;
    el("stroke_ratio").value = c.stroke_ratio;
    el("min_stroke_mm").value = c.min_stroke_mm;
    el("margin_pct").value = c.margin_pct;
    el("letter_spacing").value = c.letter_spacing;
    el("missing_code_behavior").value = c.missing_code_behavior;
    el("fallback_text").value = c.fallback_text;
    el("mirror_bottom").checked = !!c.mirror_bottom;
    updateVisibility();
    renderPreview();
  }

  function readForm() {
    return {
      enabled: el("enabled").checked,
      auto_stamp: el("auto_stamp").value,
      char_height_mm: numFloat("char_height_mm", DEFAULTS.char_height_mm),
      min_char_height_mm: numFloat("min_char_height_mm", DEFAULTS.min_char_height_mm),
      notes_key: el("notes_key").value.trim() || DEFAULTS.notes_key,
      modifier_prefix: el("modifier_prefix").value.trim() || DEFAULTS.modifier_prefix,
      quick_primitive: el("quick_primitive").value,
      font_style: el("font_style").value,
      placement_mode: el("placement_mode").value,
      depth_mode: el("depth_mode").value,
      depth_layers: numInt("depth_layers", DEFAULTS.depth_layers),
      depth_mm: numFloat("depth_mm", DEFAULTS.depth_mm),
      contrast_infill: el("contrast_infill").checked,
      contrast_angle_deg: numFloat("contrast_angle_deg", DEFAULTS.contrast_angle_deg),
      frame_enabled: el("frame_enabled").checked,
      stroke_ratio: numFloat("stroke_ratio", DEFAULTS.stroke_ratio),
      min_stroke_mm: numFloat("min_stroke_mm", DEFAULTS.min_stroke_mm),
      margin_pct: numFloat("margin_pct", DEFAULTS.margin_pct),
      letter_spacing: numFloat("letter_spacing", DEFAULTS.letter_spacing),
      missing_code_behavior: el("missing_code_behavior").value,
      fallback_text: el("fallback_text").value.trim(),
      mirror_bottom: el("mirror_bottom").checked
    };
  }

  ["font_style", "stroke_ratio", "letter_spacing", "contrast_infill", "contrast_angle_deg", "frame_enabled", "depth_mode", "missing_code_behavior"].forEach(function (id) {
    el(id).addEventListener("change", function () { updateVisibility(); renderPreview(); });
    el(id).addEventListener("input", function () { renderPreview(); });
  });

  el("saveBtn").addEventListener("click", function () {
    if (window.orca && window.orca.saveConfig) {
      window.orca.saveConfig(readForm());
      el("status").textContent = "Saved";
      setTimeout(function () { el("status").textContent = ""; }, 1800);
    }
  });

  el("restoreBtn").addEventListener("click", function () {
    if (window.orca && window.orca.restoreDefaults) {
      window.orca.restoreDefaults();
      el("status").textContent = "Defaults restored";
      setTimeout(function () { el("status").textContent = ""; }, 1800);
    }
  });

  if (window.orca && window.orca.onConfig) {
    window.orca.onConfig(apply);
  } else {
    apply(DEFAULTS);
  }
})();
</script>
</body>
</html>
"""
    return (
        template.replace("__DEFAULTS_JSON__", defaults_json)
        .replace("__GLYPHS_JSON__", glyphs_json)
        .replace("__FONT_OPTIONS__", font_options)
    )
