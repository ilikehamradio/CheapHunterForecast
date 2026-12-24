// Browser check of the Cameras card's facing and field-of-view control (webapp/facing.js), no server: the page is built in a fresh,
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
        + "<script>document.getElementById('ca').innerHTML = chfFacing.html(null, null);"
        + "document.getElementById('cb').innerHTML = chfFacing.html(135, 50);</script></body>");
      const st = (id) => page.evaluate((id) => {
        const f = document.getElementById(id), box = f.querySelector("[data-facing]"),
          row = (k) => box.querySelector('.fc-row[data-kind="' + k + '"]'), sent = chfFacing.read(f);
        return { num: f.elements.facing.value, range: f.elements.facing_range.value, set: f.elements.facing_set.checked,
          unset: row("facing").classList.contains("unset"), hint: row("facing").querySelector(".fc-word").textContent,
          fov: f.elements.fov.value, fovRange: f.elements.fov_range.value, fovSet: f.elements.fov_set.checked,
          fovUnset: row("fov").classList.contains("unset"), fovHint: row("fov").querySelector(".fc-word").textContent,
          turn: box.querySelector(".fp-turn").getAttribute("transform"), cone: box.querySelector(".fp-cone").getAttribute("d"),
          typical: box.querySelector(".fp-cone").classList.contains("typical"),
          arrowShown: getComputedStyle(box.querySelector(".fp-turn")).visibility !== "hidden",
          dirty: chfUnsaved.formDirty(f), marker: !!f.querySelector(".unsaved:not([hidden])"),
          send: sent.facing, sendFov: sent.fov, valuetext: f.elements.facing_range.getAttribute("aria-valuetext"),
          label: box.querySelector(".facing-preview").getAttribute("aria-label") };
      }, id);

      const cone = (d) => page.evaluate((d) => chfFacing.cone(d, 44), d);
      // drawn: not set (grayed, no cone, sends null) and set at 135 with a 50 degree field of view
      let a = await st("a"), b = await st("b");
      assert(a.unset && !a.set && a.num === "" && !a.arrowShown && a.hint === "not set" && a.send === null && !a.dirty
        && a.fovUnset && a.fov === "" && a.fovHint === "not set" && a.sendFov === null && a.typical, "drawn unset " + JSON.stringify(a));
      assert(!b.unset && b.set && b.num === "135" && b.range === "135" && b.turn === "rotate(135)" && b.arrowShown
        && b.hint === "faces southeast (SE)" && b.send === 135 && !b.dirty && b.fov === "50" && b.sendFov === 50
        && b.cone === await cone(50) && !b.typical && b.fovHint === "sees 50° wide"
        && b.label === "Camera faces southeast (SE), sees 50° wide", "drawn at 135 " + JSON.stringify(b));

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

      // the checkbox: on sets it where the slider is, off clears it (null), and the marker follows
      await page.check("#a [name=facing_set]");
      a = await st("a");
      assert(a.set && a.num === a.range && a.dirty && a.marker && typeof a.send === "number", "checked " + JSON.stringify(a));
      await page.uncheck("#b [name=facing_set]");
      b = await st("b");
      assert(b.unset && b.num === "" && b.send === null && b.dirty && b.marker && !b.arrowShown, "cleared " + JSON.stringify(b));
      // the field of view: its slider widens the cone live (keys, then a drag), its box moves its slider
      await page.focus("#b [name=fov_range]");
      for (let i = 0; i < 5; i++) await page.keyboard.press("ArrowRight");
      b = await st("b");
      assert(b.fov === "55" && b.fovRange === "55" && b.cone === await cone(55) && b.fovHint === "sees 55° wide" && b.sendFov === 55, "fov keys " + JSON.stringify(b));
      await page.fill("#b [name=fov]", "360");
      b = await st("b");
      assert(b.fovRange === "360" && b.cone === await cone(360) && b.fovHint === "sees all around", "fov 360 " + JSON.stringify(b));
      await page.fill("#b [name=fov]", "0");
      b = await st("b");
      assert(b.fovHint === "use a whole number from 1 to 360" && b.sendFov === undefined && b.cone === await cone(360), "fov 0 " + JSON.stringify(b));
      await page.uncheck("#b [name=fov_set]");
      b = await st("b");
      assert(b.fovUnset && b.fov === "" && b.sendFov === null && b.typical && b.cone === await cone(50), "fov cleared " + JSON.stringify(b));
      const fr = await page.locator("#a [name=fov_range]").boundingBox();
      if (touch) await page.touchscreen.tap(fr.x + 8 + (fr.width - 16) * 0.5, fr.y + fr.height / 2);
      else {
        await page.mouse.move(fr.x + 8 + (fr.width - 16) * 0.2, fr.y + fr.height / 2); await page.mouse.down();
        await page.mouse.move(fr.x + 8 + (fr.width - 16) * 0.5, fr.y + fr.height / 2, { steps: 5 }); await page.mouse.up();
      }
      a = await st("a");
      const w = Number(a.fov);
      assert(a.fovSet && !a.fovUnset && w >= 170 && w <= 190 && a.fovRange === a.fov && a.sendFov === w && a.cone === await cone(w)
        && !a.typical, (touch ? "fov tap " : "fov drag ") + JSON.stringify(a));
      await ctx.close();
    }
    console.log("Facing OK");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e.message || e); process.exit(1); });
