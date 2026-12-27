"""The screenshot tools' own rules (tools/screenshots/). A throwaway browser, no server, no network."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SHOTS = Path(__file__).resolve().parents[1] / "tools" / "screenshots"
TOOLS = Path(os.environ.get("SHOTS_TOOLS", Path.home() / ".cache" / "chforecast-screenshots"))


@pytest.mark.skipif(not (shutil.which("node") and (TOOLS / "node_modules" / "playwright").is_dir()),
                    reason="browser check: needs node and Playwright (tools/screenshots/shoot.sh installs it)")
def test_shots_never_show_the_work_folder_and_survive_late_cards():
    """A card that draws the temporary folder a moment late is scrubbed and the shot taken again (it used to stop
    the run at settings-backup, depending on timing); a folder that can't be scrubbed still stops the run."""
    env = {**os.environ, "NODE_PATH": str(TOOLS / "node_modules"), "PLAYWRIGHT_BROWSERS_PATH": str(TOOLS / "browsers")}
    r = subprocess.run(["node", str(SHOTS / "workpath_check.cjs")], env=env, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0 and "Work folder check OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]


needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
WEBAPP = SHOTS.parents[1] / "src" / "chforecast" / "webapp"


def node(script: str) -> dict:
    r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60, cwd=SHOTS)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    return json.loads(r.stdout)


# A made-up page for setup_steps.cjs: the wizard as a list of [seconds from now, what is on screen]. Its clock only
# moves when something waits, so a 300 s wait takes no time. Locators know three things, as the script uses them:
# the drive question's title, the photos step's markers, and the whole card's text.
FAKE_PAGE = r"""
const steps = require("./setup_steps.cjs");
function fakePage(timeline) {
  let now = 0;
  const at = (t) => [...timeline].reverse().find(([from]) => from <= t)[1];
  const shows = (what, t) => what.some((w) => at(t) === w);
  const loc = (what) => ({
    what,
    or: (other) => loc([...what, ...other.what]),
    first() { return this; },
    async waitFor({ timeout }) {
      const hit = timeline.map(([from]) => Math.max(from, now)).find((t) => shows(what, t));
      if (hit === undefined || hit - now > timeout / 1000) { now += timeout / 1000; throw new Error(`Timeout ${timeout}ms exceeded.`); }
      now = hit;
    },
    isVisible: async () => shows(what, now),
    innerText: async () => `[${at(now)}]`,
  });
  return {
    locator: (sel) => loc(sel === "#setup" ? [] : sel.includes(steps.DRIVE_TITLE) ? ["drive"] : sel.split(",").map((s) => s.trim())),
    clock: () => now,
  };
}
async function run(timeline, ready) {
  const page = fakePage(timeline);
  try { await steps.toPhotos(page, ready); return { ok: true, seconds: page.clock() }; }
  catch (e) { return { ok: false, seconds: page.clock(), error: e.message }; }
}
"""


@needs_node
def test_setup_shots_wait_for_the_photos_step_as_long_as_the_page_does():
    """The photos step says "Looking for photos…" for up to 300 s (setup.js). The script used to give the first 60 s
    to "the drive question or the photos" and stopped there on a slow check with no drive question at all."""
    got = node(FAKE_PAGE + r"""
(async () => console.log(JSON.stringify({
  plain: await run([[0, "looking"], [2, "#setup .cams"]], "#setup .cams"),
  empty: await run([[0, "looking"], [1, "#setup .setupways"]], "#setup .setupways"),
  either: await run([[0, "looking"], [3, "#setup #sagain"]], "#setup .cams, #setup #sagain"),
  slow: await run([[0, "looking"], [240, "#setup .cams"]], "#setup .cams"),
  never: await run([[0, "looking"]], "#setup .cams"),
  wrong: await run([[0, "looking"], [5, "#setup .setupways"]], "#setup .cams"),
})))();""")
    assert got["plain"] == {"ok": True, "seconds": 2}
    assert got["empty"] == {"ok": True, "seconds": 1}
    assert got["either"] == {"ok": True, "seconds": 3}
    assert got["slow"] == {"ok": True, "seconds": 240}, "a slow photo check (over 60 s, under 300 s) must not stop the run"
    for case in ("never", "wrong"):
        assert got[case]["ok"] is False and got[case]["seconds"] == 300, got[case]
        assert "didn't show #setup .cams" in got[case]["error"] and "On screen:" in got[case]["error"]
    assert "[looking]" in got["never"]["error"] and "[#setup .setupways]" in got["wrong"]["error"]
    # the wait is the page's own: the same number as the wizard's photo check
    js = (WEBAPP / "setup.js").read_text()
    assert 'api("web/api/admin/sources/test"' in js and "timeout: 300e3" in js
    assert node('console.log(JSON.stringify({ms: require("./setup_steps.cjs").PHOTOS_WAIT}))') == {"ms": 300000}


@needs_node
def test_setup_shots_stop_at_the_drive_question_instead_of_counting_eight_steps():
    got = node(FAKE_PAGE + r"""
(async () => console.log(JSON.stringify({
  drive: await run([[0, "looking"], [1, "drive"], [4, "#setup .cams"]], "#setup .cams"),
})))();""")
    assert got["drive"]["ok"] is False and got["drive"]["seconds"] == 1
    assert "Use an external drive for photos" in got["drive"]["error"] and "[drive]" in got["drive"]["error"]


@needs_node
def test_setup_shots_always_walk_seven_steps_even_on_a_raspberry_pi_or_with_a_drive():
    """The wizard adds the drive step on a Raspberry Pi or with a drive at /drive ("Step 5 of 8"); the guides say
    "of 7". The script changes the wizard's info answer, and the wizard's own rule (taken from setup.js) then
    leaves the step out, whatever the computer."""
    js = (WEBAPP / "setup.js").read_text()
    all_steps = re.search(r"^const ALL_STEPS = \[[^\]]*\];", js, re.M).group(0)
    rule = re.search(r"STEPS = (ALL_STEPS\.filter\(s => [^;]*INFO[^;]*\));", js).group(1)
    assert 'const title = "Use an external drive for photos"' in js      # the title the script watches for
    hosts = {
        "plain": {"hardware": {"model": None, "is_pi": False}, "drive_present": False},
        "pi": {"hardware": {"model": "Raspberry Pi 5 Model B Rev 1.0", "is_pi": True}, "drive_present": False},
        "drive": {"hardware": {"model": None, "is_pi": False}, "drive_present": True},
        "pi_drive": {"hardware": {"model": "Raspberry Pi 4 Model B", "is_pi": True}, "drive_present": True, "source": "local:/photos"},
        "old": {"drive_present": True},                                   # an answer without the hardware part
    }
    got = node(all_steps + r"""
const steps = require("./setup_steps.cjs");
const count = (INFO) => %s.length - 1;                                  // "Step n of <this>" (setup.js page())
const hosts = %s, out = {};
for (const [k, info] of Object.entries(hosts)) {
  const before = JSON.stringify(info), fixed = steps.withoutDriveStep(info);
  out[k] = { asIs: count(info), shot: count(fixed), model: (fixed.hardware || {}).model ?? null, source: fixed.source ?? null,
    untouched: JSON.stringify(info) === before };
}
console.log(JSON.stringify(out));""" % (rule, json.dumps(hosts)))
    assert {k: v["asIs"] for k, v in got.items()} == {"plain": 7, "pi": 8, "drive": 8, "pi_drive": 8, "old": 8}
    assert all(v["shot"] == 7 and v["untouched"] for v in got.values()), got
    assert got["pi"]["model"] == "Raspberry Pi 5 Model B Rev 1.0" and got["pi_drive"]["source"] == "local:/photos"
    # and setup.cjs does use both, for every context it opens
    cjs = (SHOTS / "setup.cjs").read_text()
    assert "steps.withoutDriveStep(await res.json())" in cjs and "steps.toPhotos(page, ready)" in cjs
    assert "waitFor({ timeout: 60000 })" not in cjs


@needs_node
def test_setup_shots_offer_the_example_home_address_never_this_computers():
    """The setup's info answer lists the computer's own network addresses: the shots show the guides' example one."""
    got = node("""
const s = require("./setup_steps.cjs");
const info = { home_addresses: ["10.9.8.7"], public_url: "", hardware: { is_pi: false } };
const own = s.withExampleAddress(info), set = s.withExampleAddress({ ...info, public_url: "https://forecast.example.com" });
console.log(JSON.stringify({ home: s.HOME, own, set: set.public_url, untouched: info.home_addresses[0] }));""")
    assert got["home"] == "192.168.50.50"
    assert got["own"]["home_addresses"] == ["192.168.50.50"] and got["own"]["public_url"] == "http://192.168.50.50"
    assert got["own"]["hardware"] == {"is_pi": False}
    assert got["set"] == "https://forecast.example.com" and got["untouched"] == "10.9.8.7"
    assert "steps.withExampleAddress(info)" in (SHOTS / "setup.cjs").read_text()


def test_phone_shots_find_the_key_box_by_type_not_label():
    """The app's key box was renamed ("Access key" to "Access key or pairing code"), which stopped phone.cjs: the
    script finds the Type the address boxes by their input type. The app isn't in this repo, so this only keeps the
    script from going back to the label; the selectors themselves are run against the app's real pair screen in the
    app's tests/components/guideShotSelectors.test.ts."""
    cjs = (SHOTS / "phone.cjs").read_text()
    assert 'getByLabel("Access key"' not in cjs
    assert 'input[type="password"]' in cjs and 'input[type="url"]' in cjs


@pytest.mark.skipif(not (shutil.which("node") and (TOOLS / "node_modules" / "playwright").is_dir()),
                    reason="browser check: needs node and Playwright (tools/screenshots/shoot.sh installs it)")
def test_phone_shots_browser_cannot_send_anything_off_this_computer():
    """phone.cjs shows the example home address 192.168.50.50 and answers it from the local demo server. A request
    its route missed must not leave the computer: with the script's own launch options and NO route, a request to a
    non-local address fails at the dead local proxy. (Asked for: 192.0.2.1, the documentation range, never the
    example address itself, so a broken guard here still reaches nobody's network.)"""
    env = {**os.environ, "NODE_PATH": str(TOOLS / "node_modules"), "PLAYWRIGHT_BROWSERS_PATH": str(TOOLS / "browsers")}
    script = r"""
const { chromium } = require("playwright");
const { LAUNCH, SHOWN } = require("./phone.cjs");
(async () => {
  const dir = require("fs").mkdtempSync(require("path").join(require("os").tmpdir(), "chf-phone-"));
  const ctx = await chromium.launchPersistentContext(dir, LAUNCH);
  const page = ctx.pages()[0] || (await ctx.newPage());
  const out = { shown: SHOWN, proxy: LAUNCH.proxy.server };
  const srv = require("http").createServer((q, s) => s.end("here")).listen(0, "127.0.0.1");
  await new Promise((r) => srv.once("listening", r));
  const local = `http://127.0.0.1:${srv.address().port}/`;
  for (const [k, url] of [["local", local], ["http", "http://192.0.2.1/api/v1/health"], ["https", "https://192.0.2.1/api/v1/health"]])
    out[k] = await page.goto(url, { timeout: 15000 }).then((r) => "answered " + r.status(), (e) => e.message.split("\n")[0]);
  await ctx.close();
  srv.close();
  require("fs").rmSync(dir, { recursive: true, force: true });
  console.log(JSON.stringify(out));
})();"""
    r = subprocess.run(["node", "-e", script], env=env, capture_output=True, text=True, timeout=120, cwd=SHOTS)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    got = json.loads(r.stdout)
    assert got["proxy"] == "http://127.0.0.1:9" and got["shown"] == "http://192.168.50.50"
    for k in ("http", "https"):
        assert "ERR_PROXY_CONNECTION_FAILED" in got[k] or "ERR_TUNNEL_CONNECTION_FAILED" in got[k], got
    # this computer itself is reached directly (the app and the demo server are on 127.0.0.1), not through the proxy
    assert got["local"] == "answered 200", got
