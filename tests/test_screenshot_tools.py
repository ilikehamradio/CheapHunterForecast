"""The screenshot tools' own rules (tools/screenshots/). A throwaway browser, no server, no network."""
import json
import os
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


def node(script: str) -> dict:
    r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60, cwd=SHOTS)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    return json.loads(r.stdout)


@needs_node
def test_setup_shots_offer_the_example_home_address_never_this_computers():
    """The setup's info answer lists the computer's own network addresses: the shots show the guides' example one."""
    got = node("""
const s = require("./setup_shots.cjs");
const info = { home_addresses: ["10.9.8.7"], public_url: "", hardware: { is_pi: false } };
const own = s.withExampleAddress(info), set = s.withExampleAddress({ ...info, public_url: "https://forecast.example.com" });
console.log(JSON.stringify({ home: s.HOME, own, set: set.public_url, untouched: info.home_addresses[0] }));""")
    assert got["home"] == "192.168.50.50"
    assert got["own"]["home_addresses"] == ["192.168.50.50"] and got["own"]["public_url"] == "http://192.168.50.50"
    assert got["own"]["hardware"] == {"is_pi": False}
    assert got["set"] == "https://forecast.example.com" and got["untouched"] == "10.9.8.7"
    assert "routeSetupInfo" in (SHOTS / "setup.cjs").read_text()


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
