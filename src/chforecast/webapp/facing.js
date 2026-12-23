// A camera's facing in the Cameras card: a slider (0-359 degrees clockwise from north) and an editable number box,
// synced both ways (the slider moves the number; typing moves the slider), a small arrow that turns with them and a
// plain-words hint ("faces southeast (SE)"). Facing is optional: until "Set facing" is ticked, or the slider or the
// box is touched, it shows as not set (greyed, no arrow) and the form sends null. The number box (name="facing")
// and the tick (name="facing_set") are what the "Not saved yet" marker compares; the slider only mirrors the box
// (data-nodirty). One delegated listener, so cards drawn again later work too. Nothing leaves the page.
(function (root) {
"use strict";
const COMPASS = ["north (N)", "northeast (NE)", "east (E)", "southeast (SE)", "south (S)", "southwest (SW)", "west (W)",
  "northwest (NW)"];
// what the box holds: a whole number 0-360 (360 is north too), "" (nothing typed), or NaN (anything else)
function parse(v) {
  const s = String(v == null ? "" : v).trim();
  if (s === "") return "";
  return /^\d+$/.test(s) && Number(s) <= 360 ? Number(s) : NaN;
}
function word(v) {
  const d = parse(v);
  if (d === "") return "not set";
  if (Number.isNaN(d)) return "use a whole number from 0 to 359";
  return "faces " + COMPASS[Math.round((d % 360) / 45) % 8];
}
const esc = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;");

// a small arrow in a ring, pointing the way the camera looks (up = north); secondary to the slider and the number
const arrow = deg => '<svg class="facing-arrow" viewBox="-12 -12 24 24" width="24" height="24" aria-hidden="true" focusable="false">'
  + '<circle class="fa-ring" r="11"/><text class="fa-n" x="0" y="-5.2">N</text>'
  + '<g class="fa-turn" transform="rotate(' + deg + ')"><path class="fa-pt" d="M0,-9 L4,-1 L1.2,-1 L1.2,7 L-1.2,7 L-1.2,-1 L-4,-1 Z"/></g></svg>';

// the row's controls, drawn with the camera's facing (null: not set)
function html(value) {
  const set = value != null, deg = set ? value : 0;
  return '<div class="facing' + (set ? "" : " unset") + '" data-facing>'
    + '<div class="facing-ctl"><input class="facing-range" type="range" name="facing_range" min="0" max="359" step="1" value="' + deg
    + '" data-nodirty aria-label="Facing: degrees clockwise from north" aria-valuetext="' + esc(set ? deg + " degrees, " + word(deg) : "not set") + '">'
    + '<span class="facing-num"><input class="num" type="number" name="facing" min="0" max="359" step="1" inputmode="numeric" placeholder="not set"'
    + ' aria-label="Facing in degrees, 0 to 359" value="' + (set ? deg : "") + '"> degrees ' + arrow(deg) + "</span></div>"
    + '<div class="facing-sub"><label class="ck facing-set"><input type="checkbox" name="facing_set"' + (set ? " checked" : "") + "> Set facing</label> "
    + '<small class="note facing-word" aria-live="polite">' + esc(word(set ? deg : "")) + "</small></div>"
    + '<small class="note">Optional: the way the camera points. Drag the slider or type the degrees: 0 = north, 90 = east, '
    + "180 = south, 270 = west.</small></div>";
}

// draw the state: from = "range" (the slider moved), "num" (the box typed in), "set" (the tick changed)
function sync(box, from) {
  const tick = box.querySelector('[name="facing_set"]'), range = box.querySelector('[name="facing_range"]'),
    num = box.querySelector('[name="facing"]'), hint = box.querySelector(".facing-word"),
    turn = box.querySelector(".fa-turn");
  if (from === "range") { tick.checked = true; num.value = range.value; }
  else if (from === "num") {
    const d = parse(num.value);
    tick.checked = d !== "";
    if (typeof d === "number" && !Number.isNaN(d)) range.value = String(d % 360);
  } else if (from === "set") {
    num.value = tick.checked ? range.value : "";
  }
  const d = parse(num.value), on = tick.checked && d !== "", ok = on && !Number.isNaN(d);
  box.classList.toggle("unset", !on);
  hint.textContent = word(on ? d : "");
  hint.classList.toggle("err", on && !ok);
  if (ok) turn.setAttribute("transform", "rotate(" + (d % 360) + ")");
  range.setAttribute("aria-valuetext", ok ? (d % 360) + " degrees, " + word(d) : "not set");
  const form = box.closest("form");
  if (form && root.chfUnsaved) root.chfUnsaved.mark(form);     // after the sync, so the marker sees the new values
}

// the form's facing to send: a number 0-359, null (not set), or undefined (what's typed isn't a facing)
function read(form) {
  const tick = form.elements.facing_set, num = form.elements.facing;
  if (!tick || !tick.checked) return null;
  const d = parse(num.value);
  if (d === "") return null;
  return Number.isNaN(d) ? undefined : d % 360;
}

function onEvent(e) {
  const el = e.target, box = el && el.closest && el.closest("[data-facing]");
  if (!box) return;
  if (el.name === "facing_range") {
    // touching the slider sets the facing, even where it already is (a tap on its knob, a key at 0 or 359)
    if (e.type === "input" || e.type === "change" || !box.querySelector('[name="facing_set"]').checked) sync(box, "range");
  } else if (el.name === "facing" && (e.type === "input" || e.type === "change")) sync(box, "num");
  else if (el.name === "facing_set" && e.type === "change") sync(box, "set");
}
const KEYS = new Set(["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"]);
if (typeof document !== "undefined" && document.addEventListener) {
  document.addEventListener("input", onEvent);
  document.addEventListener("change", onEvent);
  document.addEventListener("pointerdown", onEvent);
  document.addEventListener("keydown", e => { if (KEYS.has(e.key)) onEvent(e); });
}
root.chfFacing = {parse, word, html, read, sync, COMPASS};
})(typeof window !== "undefined" ? window : globalThis);
