// The setup shots' rules about the wizard's steps and address (setup.cjs), kept apart from the browser so that
// tests/test_screenshot_tools.py can run them with a made-up page.
"use strict";

const DRIVE_TITLE = "Use an external drive for photos";
const SETUP = '[data-test="setup"]';
const PHOTOS_WAIT = 300000;   // what the wizard's own photo check allows (CheapHunter src/server/setup.ts)

// The wizard asks about an external drive only on a Raspberry Pi or with a drive at /drive, and then counts one
// more step ("Step 5 of 8"). The guides show the seven steps every server has, so the shots always take that
// path, whatever computer the script runs on: the wizard's info answer is changed, inside the browser, to "not a
// Raspberry Pi, no drive". (The drive step's own picture, setup-storage, comes from storage.cjs.)
function withoutDriveStep(info) {
  return { ...info, hardware: { ...(info.hardware || {}), is_pi: false }, drive_present: false };
}

// Wait for the photos step to show `ready`. It first says "Looking for photos…" while the server lists the
// folder, which can take a while on a busy computer: the wait is the whole PHOTOS_WAIT from the start, and a stop
// says what was on screen. The drive question never belongs in these shots (withoutDriveStep): if it shows up
// anyway, the run stops at once instead of saving pictures that count eight steps.
async function toPhotos(page, ready, { timeout = PHOTOS_WAIT } = {}) {
  const drive = page.locator(`${SETUP} h1:text-is('${DRIVE_TITLE}')`);
  const photos = page.locator(ready);
  const onScreen = () => page.locator(SETUP).innerText().catch(() => "");
  try {
    await drive.or(photos).first().waitFor({ timeout });
  } catch (e) {
    throw new Error(`the photos step didn't show ${ready}. On screen:\n${await onScreen()}\n${e.message}`);
  }
  if (await drive.isVisible())
    throw new Error(`the wizard asked "${DRIVE_TITLE}": the setup shots must not have that step. On screen:\n${await onScreen()}`);
}

const HOME = "192.168.50.50";   // the example home-network address every guide uses

// The wizard's info answer, changed inside the browser: "Only at home" offers the example home address, never this
// computer's own (the demo server runs on 127.0.0.1 and would offer what it finds for itself).
function withExampleAddress(info) {
  return { ...info, home_addresses: [HOME], public_url: info.public_url || `http://${HOME}` };
}

// From the setup link to the external-drive question of a Raspberry Pi, for its own picture
async function toDrive(page, T) {
  await page.locator(T("setup-claim")).click();
  await page.locator(T("setup-spot")).fill("33.30, -108.45");
  await page.locator(T("setup-next")).click();
  await page.locator(T("setup-zone")).or(page.locator(T("setup-zone-fixed"))).first().waitFor();
  await page.locator(T("setup-next")).click();
  await page.locator(T("setup-phone-later")).click();
  await page.locator(T("setup-nodrive")).waitFor();
}

module.exports = { SETUP, toDrive, DRIVE_TITLE, PHOTOS_WAIT, HOME, withoutDriveStep, withExampleAddress, toPhotos };
