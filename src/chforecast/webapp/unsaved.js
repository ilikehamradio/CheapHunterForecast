// Settings forms that each have their own Save (Cameras, Properties, Feeder, the address, Detection and counting): while one has
// changes that aren't saved, its Save button is ringed and a line under it says so, like Folders & cameras. Leaving
// Settings (another tab, a reload, closing the page) with changes in any of them asks first.
// A form takes part with data-unsaved; a field that only picks what the form shows (the feeder's property) has
// data-nodirty. "Changed" means different from what the form was drawn with (the server's values): a field's
// defaultValue, defaultChecked or defaultSelected. Nothing here is sent anywhere.
"use strict";
(function (root) {
const SKIP = new Set(["password", "file", "hidden", "submit", "button", "reset", "image"]);
const TEXT = "<b>Not saved yet.</b> Nothing changes until you press Save.";

// a field's value differs from the one it was drawn with
function fieldDirty(f) {
  if (!f || SKIP.has(f.type) || f.disabled || (f.dataset && "nodirty" in f.dataset)) return false;
  if (f.type === "checkbox" || f.type === "radio") return f.checked !== f.defaultChecked;
  if (f.tagName === "SELECT") {
    // a select drawn without a selected option shows its first one: that's its value as drawn
    const opts = [...f.options], first = opts.find(o => o.defaultSelected) || opts[0];
    if (f.multiple) return opts.some(o => o.selected !== o.defaultSelected);
    return !!first && f.value !== first.value;
  }
  return f.value !== f.defaultValue;
}
const formDirty = form => [...form.elements].some(fieldDirty);
// the fields changed: what the form was drawn with becomes what it has now (after loading other values into it)
function settle(form) {
  for (const f of form.elements) {
    if (f.type === "checkbox" || f.type === "radio") f.defaultChecked = f.checked;
    else if (f.tagName === "SELECT") [...f.options].forEach(o => { o.defaultSelected = o.selected; });
    else if (!SKIP.has(f.type)) f.defaultValue = f.value;
  }
  mark(form);
}

// the ring on Save and the line under it
function mark(form) {
  if (!form || !form.matches || !form.matches("form[data-unsaved]")) return;
  const on = formDirty(form), save = form.querySelector("[type=submit]");
  let line = form.querySelector(".unsaved");
  if (!line && on) {
    line = document.createElement("p");
    line.className = "unsaved"; line.innerHTML = TEXT; line.hidden = true;
    const row = save && save.closest(".row");
    if (row) row.before(line); else form.appendChild(line);      // above Save, as in Folders & cameras
  }
  if (line && line.hidden === on) line.hidden = !on;
  if (save) { save.classList.toggle("pending", on); if (on) save.setAttribute("aria-describedby", "unsaved-" + idOf(form)); else save.removeAttribute("aria-describedby"); }
  if (line && on) line.id = "unsaved-" + idOf(form);
}
let N = 0;
const idOf = form => form.dataset.unsavedId || (form.dataset.unsavedId = String(++N));
function markAll(box) { (box || document).querySelectorAll("form[data-unsaved]").forEach(mark); }

// the forms with changes not saved, and Folders & cameras' picks (folders.js rings its Save the same way)
function pending(box) {
  const r = box || document;
  const forms = [...r.querySelectorAll("form[data-unsaved]")].filter(formDirty);
  const fc = r.querySelector("#fcsave.pending");
  return fc ? [...forms, fc] : forms;
}
// the cards they're in, by their titles
const names = list => [...new Set(list.map(el => { const c = el.closest(".scard"), h = c && c.querySelector("h3"); return h ? h.textContent : ""; }).filter(Boolean))];
// the question before leaving: "… in the Cameras card …", or "… in 3 cards: Cameras, Feeder, Location and time zone"
function question(list) {
  const t = names(list);
  return "Leave without saving? " + (t.length === 1 ? "Your changes in the " + t[0] + " card aren’t saved yet."
    : t.length ? "Your changes in " + t.length + " cards aren’t saved yet: " + t.join(", ") + "." : "Your changes in Settings aren’t saved yet.");
}

// box: where the forms are (Settings); active(): whether that's the page shown now
function watch(box, active) {
  if (watch.on) return; watch.on = true;
  const upd = e => { const f = e.target && e.target.closest && e.target.closest("form[data-unsaved]"); if (f) mark(f); };
  document.addEventListener("input", upd, true);
  document.addEventListener("change", upd, true);
  document.addEventListener("reset", e => setTimeout(() => mark(e.target)), true);
  addEventListener("beforeunload", e => {
    const b = box(); if (!b || !active() || !pending(b).length) return;
    e.preventDefault(); e.returnValue = "";             // the browser asks in its own words
  });
}

root.chfUnsaved = {fieldDirty, formDirty, settle, mark, markAll, pending, names, question, watch, TEXT};
})(typeof window !== "undefined" ? window : globalThis);
