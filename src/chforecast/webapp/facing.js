// A camera's facing and field of view in the Cameras card. Each has a slider and an editable number box, synced
// both ways (the slider moves the number; typing moves the slider), a "Set" checkbox and a plain-words hint. A small
// north-up compass beside them previews both: a cone as wide as the field of view, with a clear line up its middle
// along the facing, and it turns and widens live as either slider moves. (The web app has no map tiles, and fetches
// none from an outside tile service, so the compass is its stand-in for a map.)
// Both are optional: until a row's checkbox is checked, or its slider or box is touched, it shows as not set (grayed) and
// the form sends null. Without a facing the preview has no cone; with a facing but no field of view the cone is
// drawn dashed at a typical trail camera's width (TYPICAL_FOV). The number boxes (name="facing", "fov") and the checkboxes
// ("facing_set", "fov_set") are what the "Not saved yet" marker compares; the sliders only mirror the boxes
// (data-nodirty). One delegated listener, so cards drawn again later work too. Nothing leaves the page.
(function (root) {
"use strict";
const COMPASS = ["north (N)", "northeast (NE)", "east (E)", "southeast (SE)", "south (S)", "southwest (SW)", "west (W)",
  "northwest (NW)"];
const TYPICAL_FOV = 50;
// each value: its range, what a typed number may be, and its words
const KINDS = {
  facing: {min: 0, max: 359, label: "Facing", aria: "Facing: degrees clockwise from north", bad: "use a whole number from 0 to 359",
    ok: d => d >= 0 && d <= 360, norm: d => d % 360, say: d => "faces " + COMPASS[Math.round((d % 360) / 45) % 8]},
  fov: {min: 1, max: 360, label: "Field of view", aria: "Field of view: how wide the camera sees, in degrees", bad: "use a whole number from 1 to 360",
    ok: d => d >= 1 && d <= 360, norm: d => d, say: d => d >= 360 ? "sees all around" : "sees " + d + "° wide"},
};
// what a box holds for that kind: its number, "" (nothing typed), or NaN (anything else)
function parse(v, kind) {
  const k = KINDS[kind || "facing"], s = String(v == null ? "" : v).trim();
  if (s === "") return "";
  return /^\d+$/.test(s) && k.ok(Number(s)) ? Number(s) : NaN;
}
function word(v, kind) {
  const k = KINDS[kind || "facing"], d = parse(v, kind);
  if (d === "") return "not set";
  return Number.isNaN(d) ? k.bad : k.say(d);
}
const esc = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;");

// the cone's outline, pointing up (north) before it's turned: as wide as fov, radius r
function cone(fov, r) {
  if (fov >= 360) return "M0," + -r + " A" + r + "," + r + " 0 1 1 0," + r + " A" + r + "," + r + " 0 1 1 0," + -r + " Z";
  const a = fov / 2 * Math.PI / 180, x = r * Math.sin(a), y = (-r * Math.cos(a)).toFixed(2);
  return "M0,0 L" + (-x).toFixed(2) + "," + y + " A" + r + "," + r + " 0 " + (fov > 180 ? 1 : 0) + " 1 " + x.toFixed(2) + "," + y + " Z";
}
function previewText(facing, fov) {
  if (facing == null) return "Facing not set";
  return "Camera " + word(facing, "facing") + (fov == null ? ", field of view not set" : ", " + word(fov, "fov"));
}
// the preview: N/E/S/W around a ring, the cone and its center line turned to the facing
function preview(facing, fov) {
  const ticks = [0, 45, 90, 135, 180, 225, 270, 315].map(a => '<line class="fp-tick" x1="0" y1="-46" x2="0" y2="'
    + (a % 90 ? -43 : -40) + '" transform="rotate(' + a + ')"/>').join("");
  const letters = [["N", 0, -32], ["E", 33, 0], ["S", 0, 33], ["W", -33, 0]].map(([t, x, y]) =>
    '<text class="fp-letter' + (t === "N" ? " fp-n" : "") + '" x="' + x + '" y="' + y + '">' + t + "</text>").join("");
  return '<svg class="facing-preview" viewBox="-50 -50 100 100" width="104" height="104" role="img" aria-label="'
    + esc(previewText(facing, fov)) + '">' + '<circle class="fp-ring" r="47"/>' + ticks + letters
    + '<g class="fp-turn" transform="rotate(' + (facing == null ? 0 : esc(facing)) + ')">'
    + '<path class="fp-cone' + (fov == null ? " typical" : "") + '" d="' + cone(fov == null ? TYPICAL_FOV : fov, 44) + '"/>'
    + '<line class="fp-mid" x1="0" y1="0" x2="0" y2="-40"/><path class="fp-tip" d="M0,-46 L4.5,-38 L-4.5,-38 Z"/></g>'
    + '<circle class="fp-hub" r="3.2"/></svg>';
}

function row(kind, value) {
  const k = KINDS[kind], set = value != null, v = set ? value : (kind === "fov" ? TYPICAL_FOV : 0);
  return '<div class="fc-row' + (set ? "" : " unset") + '" data-kind="' + kind + '"><span class="fc-lab">' + k.label + "</span>"
    + '<div class="fc-ctl"><input class="facing-range" type="range" name="' + kind + '_range" min="' + k.min + '" max="' + k.max
    + '" step="1" value="' + esc(v) + '" data-nodirty aria-label="' + esc(k.aria) + '" aria-valuetext="'
    + esc(set ? v + " degrees, " + word(v, kind) : "not set") + '">'
    + '<span class="facing-num"><input class="num" type="number" name="' + kind + '" min="' + k.min + '" max="' + k.max
    + '" step="1" inputmode="numeric" placeholder="not set" aria-label="' + esc(k.label + " in degrees, " + k.min + " to " + k.max)
    + '" value="' + (set ? v : "") + '"> degrees</span></div>'
    + '<div class="fc-sub"><label class="ck"><input type="checkbox" name="' + kind + '_set"' + (set ? " checked" : "") + "> Set "
    + k.label.toLowerCase() + '</label> <small class="note fc-word" aria-live="polite">' + esc(word(set ? v : "", kind)) + "</small></div></div>";
}

// the cell's controls, drawn with the camera's facing and field of view (null: not set)
function html(facing, fov) {
  return '<div class="facing' + (facing == null ? " nofacing" : "") + '" data-facing><div class="facing-wrap">' + preview(facing, fov)
    + '<div class="facing-rows">' + row("facing", facing) + row("fov", fov) + "</div></div>"
    + '<small class="note">Optional. Facing: the way the camera points, 0 = north, 90 = east, 180 = south, 270 = west. '
    + "Field of view: how wide it sees (most trail cameras: about 40 to 60 degrees). Drag a slider or type the number.</small></div>";
}

// the value a row holds now: a number, null (not set) or NaN (what's typed isn't one)
function value(box, kind) {
  const tick = box.querySelector('[name="' + kind + '_set"]'), num = box.querySelector('[name="' + kind + '"]');
  if (!tick.checked) return null;
  const d = parse(num.value, kind);
  return d === "" ? null : Number.isNaN(d) ? NaN : KINDS[kind].norm(d);
}

// the preview from what the rows hold (a value that isn't one yet keeps the last good drawing)
function draw(box) {
  const facing = value(box, "facing"), fov = value(box, "fov"), svg = box.querySelector(".facing-preview");
  box.classList.toggle("nofacing", facing === null);
  if (Number.isNaN(facing) || Number.isNaN(fov)) return;
  if (facing !== null) svg.querySelector(".fp-turn").setAttribute("transform", "rotate(" + facing + ")");
  const c = svg.querySelector(".fp-cone");
  c.setAttribute("d", cone(fov === null ? TYPICAL_FOV : fov, 44));
  c.classList.toggle("typical", fov === null);
  svg.setAttribute("aria-label", previewText(facing, fov));
}

// draw a row's state: from = "range" (its slider moved), "num" (its box typed in), "set" (its checkbox changed); then
// the preview from both rows
function sync(box, kind, from) {
  const r = box.querySelector('.fc-row[data-kind="' + kind + '"]'), k = KINDS[kind],
    tick = r.querySelector('[name="' + kind + '_set"]'), range = r.querySelector('[name="' + kind + '_range"]'),
    num = r.querySelector('[name="' + kind + '"]'), hint = r.querySelector(".fc-word");
  if (from === "range") { tick.checked = true; num.value = range.value; }
  else if (from === "num") {
    const d = parse(num.value, kind);
    tick.checked = d !== "";
    if (typeof d === "number" && !Number.isNaN(d)) range.value = String(k.norm(d));
  } else if (from === "set") {
    num.value = tick.checked ? range.value : "";
  }
  const d = parse(num.value, kind), on = tick.checked && d !== "", ok = on && !Number.isNaN(d);
  r.classList.toggle("unset", !on);
  hint.textContent = word(on ? d : "", kind);
  hint.classList.toggle("err", on && !ok);
  range.setAttribute("aria-valuetext", ok ? k.norm(d) + " degrees, " + word(d, kind) : "not set");
  draw(box);
  const form = box.closest("form");
  if (form && root.chfUnsaved) root.chfUnsaved.mark(form);     // after the sync, so the marker sees the new values
}

// the form's values to send: {facing, fov}, each a number, null (not set), or undefined (what's typed isn't one)
function read(form) {
  const box = form.querySelector("[data-facing]"), out = {};
  for (const kind of ["facing", "fov"]) { const v = box ? value(box, kind) : null; out[kind] = Number.isNaN(v) ? undefined : v; }
  return out;
}

function onEvent(e) {
  const el = e.target, box = el && el.closest && el.closest("[data-facing]"), r = el && el.closest && el.closest(".fc-row");
  if (!box || !r) return;
  const kind = r.dataset.kind;
  if (el.name === kind + "_range") {
    // touching the slider sets it, even where it already is (a tap on its knob, a key at either end)
    if (e.type === "input" || e.type === "change" || !r.querySelector('[name="' + kind + '_set"]').checked) sync(box, kind, "range");
  } else if (el.name === kind && (e.type === "input" || e.type === "change")) sync(box, kind, "num");
  else if (el.name === kind + "_set" && e.type === "change") sync(box, kind, "set");
}
const KEYS = new Set(["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"]);
if (typeof document !== "undefined" && document.addEventListener) {
  document.addEventListener("input", onEvent);
  document.addEventListener("change", onEvent);
  document.addEventListener("pointerdown", onEvent);
  document.addEventListener("keydown", e => { if (KEYS.has(e.key)) onEvent(e); });
}
root.chfFacing = {parse, word, html, read, sync, cone, COMPASS, TYPICAL_FOV};
})(typeof window !== "undefined" ? window : globalThis);
