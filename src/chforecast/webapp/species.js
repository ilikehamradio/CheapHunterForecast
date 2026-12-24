// The "which animals live where your cameras are?" checklist (server side: species.py), shared by the setup wizard
// (setup.js) and Settings (app.js). An unchecked species is never picked by the classifier.
"use strict";
(function () {
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
function row(name, hint, input) {
  return '<li><label class="spk">' + input + '<span><b>' + esc(name) + "</b>" + (hint ? "<small>" + esc(hint) + "</small>" : "") + "</span></label></li>";
}
function html(d) {
  return '<ul class="spcheck">'
    + d.always_on.map(a => row(a.name, "Always on", '<input type="checkbox" checked disabled>')).join("")
    + d.species.map(x => row(x.name, x.hint, '<input type="checkbox" name="sp" value="' + esc(x.key) + '"' + (x.on ? " checked" : "") + ">")).join("")
    + "</ul>";
}
const off = root => [...root.querySelectorAll("input[name=sp]")].filter(i => !i.checked).map(i => i.value).sort();
const offNow = d => d.species.filter(x => !x.on).map(x => x.key).sort();
window.chfSpecies = {html, off, offNow};
})();
