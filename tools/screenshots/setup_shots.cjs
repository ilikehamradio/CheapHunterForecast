// Two helpers for the setup shots (setup.cjs, install/vmweb.cjs' browser pictures use the same address).
"use strict";

const HOME = "192.168.50.50";   // the example home-network address every guide uses

// The setup's info answer, changed inside the browser: "Only at home" offers the example home address, never this computer's own (the demo server runs on 127.0.0.1 and would offer what it finds).
function withExampleAddress(info) {
  return { ...info, home_addresses: [HOME], public_url: info.public_url || `http://${HOME}` };
}
const routeSetupInfo = (ctx) => ctx.route("**/web/api/setup/info", async (r) => {
  const res = await r.fetch();
  await r.fulfill({ response: res, json: withExampleAddress(await res.json()) });
});

// The new pages scroll inside the page, not the window: make the window as tall as this part, so a shot holds all of
// it and nothing under it. Answers a function that puts the window back.
async function fit(page, selector) {
  const vp = page.viewportSize();
  const el = page.locator(selector).filter({ visible: true }).first();
  await page.setViewportSize({ width: vp.width, height: 400 });
  const h = await el.evaluate((e) => Math.ceil(e.getBoundingClientRect().height));
  await page.setViewportSize({ width: vp.width, height: Math.max(300, h) });
  await page.waitForTimeout(200);
  return () => page.setViewportSize(vp);
}

module.exports = { HOME, withExampleAddress, routeSetupInfo, fit };
