// A big upload through the real web page (tests/test_upload_big.py, with CHF_LAYOUT=1):  node upload_big.cjs BASE_URL TOKEN PHOTOS_DIR
// Hundreds of made-up photos picked at once: said at once, sent with progress shown, a lost connection waited out,
// a summary with every photo, and none sent twice. The page must never freeze for long.
"use strict";
const fs = require("fs"), path = require("path");
const { Shots, T } = require("./kit.cjs");
const [base, token, dir] = process.argv.slice(2);
const files = fs.readdirSync(dir).filter((f) => /\.jpe?g$/i.test(f)).map((f) => path.join(dir, f));
const must = (ok, what) => { if (!ok) throw new Error(what); };

(async () => {
  const S = new Shots({ out: dir, work: dir, only: [] });
  await S.start();
  const p = await S.open(base, { key: token, path: "/forecast/upload" });
  await p.evaluate(() => { window.longest = 0; new PerformanceObserver((l) => l.getEntries().forEach((e) => { window.longest = Math.max(window.longest, e.duration); })).observe({ entryTypes: ["longtask"] }); });
  const send = async () => {
    await p.locator(T("camera")).selectOption({ index: 1 });
    const [chooser] = await Promise.all([p.waitForEvent("filechooser"), p.locator(T("choose")).click()]);
    await chooser.setFiles(files);
    await p.locator(T("picked")).filter({ hasText: String(files.length) }).waitFor({ timeout: 30000 });
    await p.locator(T("upload")).click();
    const accept = p.locator(T("accept"));
    await accept.or(p.locator(T("running"))).first().waitFor();
    if (await accept.count()) { await accept.check(); await p.locator(T("upload")).click(); }
    await p.locator(T("running")).waitFor();
  };
  const summary = async () => { await p.locator(T("running")).waitFor({ state: "detached", timeout: 600000 }); return (await p.locator(T("summary")).innerText()).replace(/,/g, ""); };

  await send();
  await p.waitForTimeout(1500);
  await p.context().setOffline(true); await p.waitForTimeout(3000); await p.context().setOffline(false);
  const first = await summary();
  must(new RegExp(`\\b${files.length} added`).test(first), `not every photo was added: ${first}`);
  await send();
  const second = await summary();
  must(!/\d+ added/.test(second) && second.includes(String(files.length)), `photos were sent twice: ${second}`);
  const longest = await p.evaluate(() => window.longest);
  must(longest < 1500, `the page froze for ${Math.round(longest)} ms`);
  console.log(`Big upload OK: ${files.length} photos; longest freeze ${Math.round(longest)} ms`);
  process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
