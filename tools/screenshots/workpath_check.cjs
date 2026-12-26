// Checks workpath.cjs (the screenshots' "never show the temporary folder" rule) in a throwaway browser page, with
// no server and no network: run by tests/test_screenshot_tools.py, or `node workpath_check.cjs`.
const { chromium } = require("playwright");
const { shotWithoutPath } = require("./workpath.cjs");

const WORK = "/tmp/example-work/chf-shots.AbC123";
const fail = (m) => { console.error("FAIL: " + m); process.exit(1); };

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  await page.route("**/*", (r) => r.abort());
  const scrub = () => page.evaluate((w) => {
    const it = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = it.nextNode());) if (n.nodeValue.includes(w)) n.nodeValue = n.nodeValue.split(w).join("/data");
    document.querySelectorAll("input, textarea").forEach((i) => { if (i.value.includes(w)) i.value = i.value.split(w).join("/data"); });
  }, WORK);
  // a "screenshot" that records what the page showed; during(): what the page does while it's captured. No clock
  // decides the order (a 40 ms timer used to: on a busy machine the card was drawn before the first scrub)
  let taken = [], during = async () => {};
  const take = async () => { taken.push(await page.evaluate(() => document.body.innerText)); await during(); };
  const load = (html) => page.setContent(`<body>${html}</body>`);

  // 1. a card that draws its folder line while the shot is taken (the Settings page after a reload)
  await load(`<div id="a">Backup and restore</div><input id="i" value="${WORK}/data">`);
  during = async () => {
    during = async () => {};
    await page.evaluate((w) => { const p = document.createElement("p"); p.textContent = `Folder on this server: ${w}/data/photos`; document.body.append(p); }, WORK);
  };
  await shotWithoutPath(page, WORK, "late-card", scrub, take, { wait: 0 });
  if (taken.length < 2) fail(`the late card's shot was not taken again (${taken.length} taken)`);
  if (taken.at(-1).includes(WORK)) fail("the kept shot shows the folder");
  if (!taken.at(-1).includes("Folder on this server: /data/data/photos")) fail("the late line was not scrubbed");
  if ((await page.inputValue("#i")) !== "/data/data") fail("a text box with the folder was not scrubbed");

  // 2. a page that keeps showing the folder (one the scrub can't swap): the run stops
  taken = [];
  // (it puts the folder back the moment anything changes it, so the scrub never sticks, whatever the timing)
  await load(`<p id="x">${WORK}</p><script>
    const x = document.getElementById("x");
    new MutationObserver(() => { if (x.textContent !== "${WORK}") x.textContent = "${WORK}"; })
      .observe(x, { childList: true, characterData: true, subtree: true });
  </script>`);
  try {
    await shotWithoutPath(page, WORK, "stubborn", scrub, take, { tries: 3, wait: 0 });
    fail("a page that keeps showing the folder was not refused");
  } catch (e) {
    if (!/stubborn: the page shows the work folder path/.test(e.message)) throw e;
  }

  // 3. a clean page: one shot; and no work folder at all is refused (every page would "include" an empty one)
  taken = [];
  await load("<p>Nothing to hide here</p>");
  await shotWithoutPath(page, WORK, "clean", scrub, take);
  if (taken.length !== 1) fail(`a clean page took ${taken.length} shots`);
  try { await shotWithoutPath(page, "", "nowork", scrub, take); fail("an empty work folder was accepted"); }
  catch (e) { if (!/no work folder/.test(e.message)) throw e; }

  await browser.close();
  console.log("Work folder check OK");
})().catch((e) => { console.error(e); process.exit(1); });
