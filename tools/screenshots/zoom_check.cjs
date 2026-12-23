// Browser check of the help pages' picture zoom (tools/docs/zoom.js), no server: the page is built in a fresh,
// throwaway headless Chromium from zoom.js and site.css only, and may reach nothing. Opens a screenshot with a click,
// a tap and the keyboard; zooms with the wheel, a double-click and a two-finger pinch; drags it; closes it with ✕,
// Esc and a tap on the background. Prints "Zoom OK" or throws. Run by tests/test_howto.py when Playwright from
// tools/screenshots is installed.
//   node zoom_check.cjs DOCS_DIR
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const dir = process.argv[2];
const read = (n) => fs.readFileSync(path.join(dir, n), "utf8");
const assert = (ok, what) => { if (!ok) throw new Error("zoom check: " + what); };
// a 1600 x 1000 picture with a grid on it, made in the page (no file, no network)
const PIC = "(() => { const c = document.createElement('canvas'); c.width = 1600; c.height = 1000; const g = c.getContext('2d');"
  + "g.fillStyle = '#cde'; g.fillRect(0, 0, 1600, 1000); g.strokeStyle = '#345'; for (let i = 0; i < 1600; i += 100) { g.strokeRect(i, 0, 100, 1000); g.strokeRect(0, i, 1600, 100); }"
  + "return c.toDataURL(); })()";

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    for (const touch of [false, true]) {
      const ctx = await browser.newContext({ viewport: { width: 800, height: 600 }, hasTouch: touch, isMobile: touch });
      await ctx.route("**/*", (r) => r.abort());
      const page = await ctx.newPage();
      await page.setContent("<!doctype html><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><style>" + read("site.css") + "</style><body><main><article class=\"howto\"><h1>A how-to</h1>"
        + '<p class="shot"><img id="a" alt="The Settings page"></p><p><a href="#x"><img id="linked" alt="a linked picture"></a></p></article></main>'
        + "<script>" + read("zoom.js") + "</script>"
        + "<script>const u = " + PIC + "; a.src = u; linked.src = u; setTimeout(() => { const late = document.createElement('img'); late.id = 'late'; late.src = u; late.alt = 'drawn later';"
        + "document.querySelector('article').append(late); }, 50);</script></body>");
      await page.waitForFunction(() => document.getElementById("late") && document.getElementById("late").tabIndex === 0);
      const st = () => page.evaluate(() => window.chfZoom.state());
      const pic = page.locator(".zoombox img");
      const tag = touch ? "touch: " : "mouse: ";

      // a picture inside a link is left to the link
      assert((await page.locator("#linked").getAttribute("tabindex")) === null, tag + "a linked picture got a zoom");
      // open: a click (or a tap)
      if (touch) await page.tap("#a"); else await page.click("#a");
      assert((await st()).open, tag + "the picture didn't open");
      assert(await page.evaluate(() => document.activeElement.classList.contains("zoomx")), tag + "the close button doesn't get the focus");
      assert((await pic.getAttribute("alt")) === "The Settings page", tag + "the zoomed picture lost its alt text");
      const r0 = await pic.boundingBox();
      assert(r0.width > 600 && r0.width <= 800 && r0.height <= 600, tag + `the picture doesn't fill the screen: ${JSON.stringify(r0)}`);
      assert(await page.evaluate(() => getComputedStyle(document.documentElement).overflow === "hidden"), tag + "the page behind still scrolls");

      if (!touch) {
        // the wheel zooms around the mouse: the point under it stays put
        await page.mouse.move(300, 250);
        for (let i = 0; i < 3; i++) await page.mouse.wheel(0, -100);   // three notches
        await page.waitForTimeout(50);
        let s = await st();
        assert(s.scale > 2, `the wheel didn't zoom in (${s.scale})`);
        const r1 = await pic.boundingBox();
        const fx = (300 - r0.x) / r0.width, fx1 = (300 - r1.x) / r1.width;
        assert(Math.abs(fx - fx1) < 0.02, `the wheel doesn't zoom around the mouse (${fx} vs ${fx1})`);
        // a drag moves it
        await page.mouse.move(400, 300); await page.mouse.down(); await page.mouse.move(300, 250, { steps: 5 }); await page.mouse.up();
        const s2 = await st();
        assert(s2.x < s.x - 50 && s2.y < s.y - 20, `a drag didn't move the picture (${JSON.stringify([s, s2])})`);
        assert((await st()).open, "a drag closed the picture");
        // never smaller than the screen fit, never bigger than 8x
        for (let i = 0; i < 10; i++) await page.mouse.wheel(0, 300);
        s = await st();
        assert(s.scale === 1 && s.x === 0 && s.y === 0, `zoomed out past the fit (${JSON.stringify(s)})`);
        for (let i = 0; i < 20; i++) await page.mouse.wheel(0, -300);
        assert((await st()).scale <= 8, "zoomed in past 8x");
        // a double-click zooms back out, another one in
        await page.mouse.dblclick(400, 300);
        assert((await st()).scale === 1, "a double-click didn't zoom back out");
        await page.waitForTimeout(700);   // a new double-click, not the 3rd and 4th clicks of one
        await page.mouse.dblclick(400, 300);
        assert((await st()).scale > 2, "a double-click didn't zoom in");
        // Esc closes and gives the focus back to the picture
        await page.keyboard.press("Escape");
        assert(!(await st()).open, "Esc didn't close it");
        assert(await page.evaluate(() => document.activeElement.id === "a"), "the focus didn't go back to the picture");
        // the keyboard: Enter opens, + zooms, ✕ closes
        await page.keyboard.press("Enter");
        assert((await st()).open, "Enter on a picture didn't open it");
        await page.keyboard.press("+");
        assert((await st()).scale > 1, "+ didn't zoom");
        await page.keyboard.press("Tab");
        assert(await page.evaluate(() => document.activeElement.classList.contains("zoomx")), "the focus left the open picture");
        await page.click(".zoomx");
        assert(!(await st()).open, "✕ didn't close it");
        // a picture drawn after the page loaded opens too
        await page.click("#late");
        assert((await st()).open && (await pic.getAttribute("alt")) === "drawn later", "a picture drawn later doesn't open");
        // a click on the dark background closes it, a click on the picture doesn't
        await page.mouse.click(400, 300);
        assert((await st()).open, "a click on the picture closed it");
        await page.mouse.click(400, 590);
        assert(!(await st()).open, "a click on the background didn't close it");
      } else {
        // a two-finger pinch zooms (made-up touch points through the page's own pointer events)
        const pinch = (from, to) => page.evaluate(([from, to]) => {
          const box = document.querySelector(".zoombox"), ev = (type, id, x, y) => box.dispatchEvent(new PointerEvent(type,
            { pointerId: id, pointerType: "touch", clientX: x, clientY: y, bubbles: true, isPrimary: id === 1 }));
          box.setPointerCapture = () => {};
          ev("pointerdown", 1, 400 - from, 300); ev("pointerdown", 2, 400 + from, 300);
          for (let k = 1; k <= 10; k++) { const d = from + (to - from) * k / 10; ev("pointermove", 1, 400 - d, 300); ev("pointermove", 2, 400 + d, 300); }
          ev("pointerup", 1, 400 - to, 300); ev("pointerup", 2, 400 + to, 300);
        }, [from, to]);
        await pinch(50, 150);
        const s = await st();
        assert(s.scale > 2.5 && s.scale < 3.5, `a pinch didn't zoom about 3x (${s.scale})`);
        assert((await st()).open, "a pinch closed the picture");
        await pinch(150, 30);
        assert((await st()).scale === 1, "pinching in didn't go back to the fit");
        // a tap on the background closes it
        await page.tap(".zoombox", { position: { x: 400, y: 590 } });
        assert(!(await st()).open, "a tap on the background didn't close it");
        // ✕ closes it
        await page.tap("#a");
        await page.tap(".zoomx");
        assert(!(await st()).open, "✕ didn't close it");
      }
      await ctx.close();
    }
  } finally { await browser.close(); }
  console.log("Zoom OK");
})().catch((e) => { console.error(e); process.exit(1); });
