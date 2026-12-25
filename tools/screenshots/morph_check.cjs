// The web app's morph (app.js): drawing a section again changes only what differs. Checks, in a headless browser
// with no server: after morph the section is exactly the new HTML; nodes that came out the same are the very same
// nodes; a keyed row (id, data-cam, data-id) that moved keeps its node and its state. Random trees, fixed seed.
//   node morph_check.cjs
const { chromium } = require("playwright");
const fs = require("fs"), path = require("path");
const app = fs.readFileSync(path.join(__dirname, "../../src/chforecast/webapp/app.js"), "utf8");
const grab = (start, end) => { const i = app.indexOf(start), j = app.indexOf(end, i); if (i < 0 || j < 0) throw new Error("no " + start); return app.slice(i, j); };
const code = grab("const MORPH_TPL", "// A thumbnail comes through");
(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  await page.route("**/*", r => r.abort());
  await page.setContent("<!DOCTYPE html><div id=box></div>");
  const out = await page.evaluate(code => {
    eval(code + "; window.morph = morph;");
    let seed = 7; const rnd = n => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed % n; };
    const TAGS = ["div", "span", "b", "i", "section", "ul", "li", "details", "summary"];   // nestable anywhere
    const tree = d => { let h = ""; for (let i = rnd(5); i >= 0; i--) {
      if (!d || rnd(3) === 0) { h += ["x", "y", "Name · 3", "", "é ✓"][rnd(5)]; continue; }
      const t = TAGS[rnd(TAGS.length)], key = rnd(3) === 0 ? ' data-id="k' + rnd(6) + '"' : "", cls = rnd(2) ? ' class="c' + rnd(3) + '"' : "";
      h += "<" + t + key + cls + (rnd(4) === 0 ? " hidden" : "") + ">" + tree(d - 1) + "</" + t + ">"; } return h; };
    const norm = h => { const d = document.createElement("div"); d.innerHTML = h; return d.innerHTML; };
    const box = document.getElementById("box"); let bad = 0, kept = 0, runs = 0;
    for (let r = 0; r < 2000; r++) {
      const a = tree(3), b = rnd(4) === 0 ? a : tree(3);
      box.innerHTML = a; const before = [...box.querySelectorAll("*")];
      morph(box, b); runs++;
      if (box.innerHTML !== norm(b)) { bad++; if (!window.first) window.first = [a, b, box.innerHTML]; }
      if (a === b && before.some(n => !n.isConnected)) bad++;
      kept += before.filter(n => n.isConnected).length;
    }
    // a keyed list shuffled, with rows added and gone: every row still there keeps its node
    let lists = true;
    for (let r = 0; r < 300; r++) {
      const ids = [...Array(1 + rnd(8)).keys()].filter(() => rnd(5)), row = i => '<li data-id="r' + i + '"><b>row ' + i + "</b></li>";
      box.innerHTML = "<p>head</p>" + ids.map(row).join("");
      const was = new Map([...box.querySelectorAll("li")].map(n => [n.dataset.id, n]));
      const next = ids.filter(() => rnd(4)).concat(rnd(2) ? [9] : []).sort(() => rnd(3) - 1);
      morph(box, "<p>head</p>" + next.map(row).join(""));
      if (box.innerHTML !== norm("<p>head</p>" + next.map(row).join(""))) lists = false;
      next.forEach(i => { if (was.has("r" + i) && box.querySelector('[data-id="r' + i + '"]') !== was.get("r" + i)) lists = false; });
    }
    // keyed rows that change places keep their nodes and their state (open, focus)
    box.innerHTML = '<details data-cam="a"><summary>A</summary></details><details data-cam="b" open><summary tabindex="0">B</summary></details><p>x</p>';
    const rowB = box.querySelector('[data-cam="b"]'); rowB.querySelector("summary").focus();
    morph(box, '<details data-cam="b" open><summary tabindex="0">B2</summary></details><details data-cam="a"><summary>A</summary></details><p>x</p>');
    const moved = box.firstElementChild === rowB && document.activeElement === rowB.querySelector("summary") && rowB.open && box.innerHTML.includes("B2");
    // a fold the owner opened stays open when the new HTML has it folded (Settings' Expert settings after a Save);
    // the new HTML can still open one
    box.innerHTML = '<form><details class="expert"><summary>Expert</summary><p>1</p></details><details id="two"><summary>Two</summary></details></form>';
    const fold = box.querySelector(".expert"); fold.open = true;
    morph(box, '<form><details class="expert"><summary>Expert</summary><p>2</p></details><details id="two" open><summary>Two</summary></details></form>');
    const folds = box.querySelector(".expert") === fold && fold.open && box.textContent.includes("2") && box.querySelector("#two").open;
    // a form field that changed is replaced; one that didn't keeps what was typed
    box.innerHTML = '<input name="a" value="1"><input name="b" value="2">';
    const [ia, ib] = box.querySelectorAll("input"); ia.value = "typed";
    morph(box, '<input name="a" value="1"><input name="b" value="3">');
    const fields = box.querySelector("[name=a]") === ia && ia.value === "typed" && box.querySelector("[name=b]") !== ib && box.querySelector("[name=b]").value === "3";
    // a photo frame showing the same photo is left as it is (loaded: no "Loading…" again)
    box.innerHTML = '<div class="frame"><img src="data:,a"><div class="ph">ok</div></div>';
    const fr = box.firstChild;
    morph(box, '<div class="frame busy" aria-busy="true"><img src="data:,a"><div class="ph">Loading…</div></div>');
    const frame = box.firstChild === fr && !fr.classList.contains("busy");
    return {runs, bad, kept, moved, folds, fields, frame, lists, first: window.first || null};
  }, code);
  await browser.close();
  console.log(JSON.stringify(out));
  if (out.bad || !out.lists || !out.moved || !out.folds || !out.fields || !out.frame || !out.kept) { console.log("Morph check FAILED"); process.exit(1); }
  console.log("Morph check OK");
})().catch(e => { console.error(e); process.exit(1); });
