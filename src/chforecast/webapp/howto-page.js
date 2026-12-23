// The How-to page (/howto): search the how-tos and show one, from static/howto.json (made by tools/docs/build.mjs
// from docs/howto/*.md). Everything is on this server, so it works without internet. Nothing is sent anywhere.
// #<slug> shows one how-to; no hash shows the search and the list.
import { makeIndex, search } from "./howto-search.js";

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"})[c]);
const img = (html) => html.replace(/\{\{IMG\}\}([\w.-]+?)\.(webp|png|jpe?g)/g, (_, n) => "static/howto/" + n + ".webp");

const data = await (await fetch("static/howto.json", {cache: "no-cache"})).json();
const index = makeIndex(data.howtos);
const bySlug = new Map(data.howtos.map((h) => [h.slug, h]));
const anchor = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

$("all").innerHTML = data.sections.map((name) => {
  const list = data.howtos.filter((h) => h.section === name);
  return list.length ? '<section><h2 id="sec-' + anchor(name) + '">' + esc(name) + '</h2><ul class="list">'
    + list.map((h) => '<li><a href="#' + esc(h.slug) + '" data-test="howto-row"><b>' + esc(h.title) + "</b><span>" + esc(h.summary) + "</span></a></li>").join("")
    + "</ul></section>" : "";
}).join("");

function results() {
  const q = $("q").value.trim();
  if (!q) { $("results").innerHTML = ""; $("count").textContent = ""; $("all").hidden = false; return; }
  const hits = search(index, q);
  $("all").hidden = hits.length > 0;
  $("count").textContent = hits.length ? hits.length + " how-to" + (hits.length === 1 ? "" : "s") + " for “" + q + "”"
    : "Nothing found for “" + q + "”. Try other words, or look through the list below.";
  $("results").innerHTML = hits.map((h) => '<li><a href="#' + esc(h.entry.slug) + '" data-test="howto-result"><b>' + esc(h.entry.title)
    + "</b><span>" + esc(h.entry.summary) + "</span><small>" + esc(h.entry.section) + "</small></a></li>").join("");
}

function show() {
  const h = bySlug.get(decodeURIComponent(location.hash.slice(1)));
  $("list").hidden = !!h; $("one").hidden = !h;
  if (!h) { document.title = "How to · CheapHunter Forecast"; return; }
  const notes = (h.disclaimers || []).map((id) => data.disclaimers[id]).filter(Boolean);
  $("one").innerHTML = '<p class="crumbs"><a href="#">How to</a> › ' + esc(h.section) + "</p>"
    + '<article class="howto" data-test="howto-article"><h1>' + esc(h.title) + '</h1><p class="summary">' + esc(h.summary) + "</p>"
    + img(h.html)
    + (notes.length ? '<aside class="notes" data-test="howto-notes"><h2>Good to know</h2>' + notes.map((n) =>
      "<details><summary><b>" + esc(n.title) + ":</b> " + n.short + "</summary>" + img(n.html) + "</details>").join("") + "</aside>" : "")
    + '</article><p><a href="#">← All how-tos</a></p>';
  document.title = h.title + " · CheapHunter Forecast";
  scrollTo(0, 0);
}

$("one").addEventListener("click", (e) => {
  const a = e.target.closest("a[data-howto]");
  if (a) { e.preventDefault(); location.hash = a.dataset.howto; }
});
$("q").addEventListener("input", results);
$("findform").addEventListener("submit", (e) => { e.preventDefault(); const a = $("results").querySelector("a"); if (a) location.hash = a.getAttribute("href").slice(1); });
$("home").addEventListener("click", (e) => { e.preventDefault(); history.pushState(null, "", location.pathname); show(); });
addEventListener("hashchange", show);
const q = new URLSearchParams(location.search).get("q");
if (q) $("q").value = q;
results(); show();
if (!location.hash) $("q").focus();
