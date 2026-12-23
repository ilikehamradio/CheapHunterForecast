// Browser check of the Cameras card's facing control (webapp/facing.js), no server: the page is built in a fresh,
// throwaway headless Chromium from facing.js and unsaved.js only, and may reach nothing. Prints "Facing OK" or
// throws. Run by tests/test_camera_facing.py when Playwright from tools/screenshots is installed.
//   node facing_check.cjs WEBAPP_DIR
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const dir = process.argv[2];
const read = (n) => fs.readFileSync(path.join(dir, n), "utf8");
const assert = (ok, what) => { if (!ok) throw new Error("facing check: " + what); };

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    for (const touch of [false, true]) {
      const ctx = await browser.newContext({ viewport: { width: 700, height: 500 }, hasTouch: touch });
      await ctx.route("**/*", (r) => r.abort());
      const page = await ctx.newPage();
      await page.setContent("<!doctype html><style>" + read("app.css") + "</style><body><script>" + read("unsaved.js")
        + "</script><script>" + read("facing.js") + "</script>"
        + '<form class="camform" data-unsaved id="a"><table class="form"><tr><td>Facing</td><td id="ca"></td></tr></table>'
        + '<div class="row"><button type="submit">Save</button></div></form>'
        + '<form class="camform" data-unsaved id="b"><table class="form"><tr><td>Facing</td><td id="cb"></td></tr></table>'
        + '<div class="row"><button type="submit">Save</button></div></form>'
        + "<script>document.getElementById('ca').innerHTML = chfFacing.html(null);"
        + "document.getElementById('cb').innerHTML = chfFacing.html(135);</script></body>");
      const st = (id) => page.evaluate((id) => {
        const f = document.getElementById(id), box = f.querySelector("[data-facing]");
        return { num: f.elements.facing.value, range: f.elements.facing_range.value, set: f.elements.facing_set.checked,
          unset: box.classList.contains("unset"), hint: box.querySelector(".facing-word").textContent,
          turn: box.querySelector(".fa-turn").getAttribute("transform"),
          arrowShown: getComputedStyle(box.querySelector(".fa-turn")).visibility !== "hidden",
          dirty: chfUnsaved.formDirty(f), marker: !!f.querySelector(".unsaved:not([hidden])"),
          send: chfFacing.read(f), valuetext: f.elements.facing_range.getAttribute("aria-valuetext") };
      }, id);

      // drawn: not set (greyed, no arrow, sends null) and set at 135
      let a = await st("a"), b = await st("b");
      assert(a.unset && !a.set && a.num === "" && !a.arrowShown && a.hint === "not set" && a.send === null && !a.dirty, "drawn unset " + JSON.stringify(a));
      assert(!b.unset && b.set && b.num === "135" && b.range === "135" && b.turn === "rotate(135)" && b.arrowShown
        && b.hint === "faces southeast (SE)" && b.send === 135 && !b.dirty, "drawn at 135 " + JSON.stringify(b));

      // the keyboard: focus the slider, arrow keys move it, the number, the arrow and the hint follow
      await page.focus("#b [name=facing_range]");
      for (let i = 0; i < 10; i++) await page.keyboard.press("ArrowRight");
      b = await st("b");
      assert(b.num === "145" && b.range === "145" && b.turn === "rotate(145)" && b.hint === "faces southeast (SE)"
        && b.dirty && b.marker && b.valuetext === "145 degrees, faces southeast (SE)", "keys " + JSON.stringify(b));
      await page.keyboard.press("End");
      b = await st("b");
      assert(b.num === "359" && b.turn === "rotate(359)" && b.hint === "faces north (N)", "End " + JSON.stringify(b));

      // drag (mouse) or tap (touch) the unset slider: it becomes set, and the box shows the slider's number
      const box = await page.locator("#a [name=facing_range]").boundingBox();
      const y = box.y + box.height / 2, x = (f) => box.x + 8 + (box.width - 16) * f;
      if (touch) {
        await page.touchscreen.tap(x(0.25), y);
      } else {
        await page.mouse.move(x(0.1), y); await page.mouse.down();
        for (const f of [0.15, 0.2, 0.25]) await page.mouse.move(x(f), y, { steps: 3 });
        await page.mouse.up();
      }
      a = await st("a");
      const n = Number(a.num);
      assert(a.set && !a.unset && a.arrowShown && n >= 80 && n <= 100 && a.range === a.num && a.turn === "rotate(" + n + ")"
        && a.hint === "faces east (E)" && a.dirty && a.marker && a.send === n, (touch ? "tap " : "drag ") + JSON.stringify(a));

      // typing in the box moves the slider and the arrow
      await page.fill("#a [name=facing]", "270");
      a = await st("a");
      assert(a.range === "270" && a.turn === "rotate(270)" && a.hint === "faces west (W)" && a.send === 270, "typed " + JSON.stringify(a));
      await page.fill("#a [name=facing]", "360");
      a = await st("a");
      assert(a.range === "0" && a.hint === "faces north (N)" && a.send === 0, "360 " + JSON.stringify(a));
      await page.fill("#a [name=facing]", "400");
      a = await st("a");
      assert(a.hint === "use a whole number from 0 to 359" && a.send === undefined, "400 " + JSON.stringify(a));
      // emptying the box: not set again
      await page.fill("#a [name=facing]", "");
      a = await st("a");
      assert(a.unset && !a.set && a.send === null && !a.arrowShown && !a.dirty && !a.marker, "emptied " + JSON.stringify(a));

      // the tick: on sets it where the slider is, off clears it (null), and the marker follows
      await page.check("#a [name=facing_set]");
      a = await st("a");
      assert(a.set && a.num === a.range && a.dirty && a.marker && typeof a.send === "number", "ticked " + JSON.stringify(a));
      await page.uncheck("#b [name=facing_set]");
      b = await st("b");
      assert(b.unset && b.num === "" && b.send === null && b.dirty && b.marker && !b.arrowShown, "cleared " + JSON.stringify(b));
      await ctx.close();
    }
    console.log("Facing OK");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e.message || e); process.exit(1); });
