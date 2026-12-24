// Keeps the demo server's temporary folder out of the screenshots (it holds the local user's home path).
//
// The Settings cards load on their own: after a reload, the Server, Folders & cameras and Detection models cards
// can draw their folder lines a moment after the card a script waits for. A single "scrub, then check" can then
// see a line drawn after the scrub (a false alarm), or a line drawn during the capture can end up in the picture.
// So: scrub, check, capture, and check again; anything drawn in between is scrubbed and the shot taken again. A
// path that stays after scrubbing (one the scrub can't swap) still stops the run.
"use strict";

// true when the page shows the folder: in its visible text or in a text box
const shows = (page, work) => page.evaluate((w) => document.body.innerText.includes(w)
  || [...document.querySelectorAll("input, textarea")].some((i) => i.value.includes(w)), work);

// scrub(): swaps the folder in the page for the paths a Docker install has; take(): captures the shot
async function shotWithoutPath(page, work, name, scrub, take, { tries = 5, wait = 300 } = {}) {
  if (!work) throw new Error(`${name}: no work folder given to check the shot against`);
  for (let i = 0; i < tries; i++) {
    if (i) await page.waitForTimeout(wait);              // let the late card finish drawing
    await scrub();
    if (await shows(page, work)) continue;
    await take();
    if (!(await shows(page, work))) return;              // nothing drew the folder while the shot was taken
  }
  throw new Error(`${name}: the page shows the work folder path`);
}

module.exports = { shows, shotWithoutPath };
