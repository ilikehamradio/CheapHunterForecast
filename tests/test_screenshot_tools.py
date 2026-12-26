"""The screenshot tools' own rules (tools/screenshots/). A throwaway browser, no server, no network."""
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


def test_setup_shots_follow_the_wizard_steps():
    """setup.cjs walks the real wizard: the external-drive question (a Raspberry Pi, or a drive at /drive) comes
    before the photos step, and the script used to stop there. Its title and the photos step's markers must match
    setup.js, so a rename fails here instead of halfway through a shoot."""
    js = (SHOTS.parents[1] / "src" / "chforecast" / "webapp" / "setup.js").read_text()
    cjs = (SHOTS / "setup.cjs").read_text()
    assert 'const title = "Use an external drive for photos"' in js
    assert "Use an external drive for photos" in cjs
    for marker in ('class="tiles setupways"', 'class="cams"', 'id="sagain"'):
        assert marker in js, marker
    assert "toPhotos(" in cjs and "timeout: 300000" in cjs


def test_phone_shots_find_the_key_box_by_type_not_label():
    """The app's key box was renamed ("Access key" to "Access key or pairing code"), which stopped phone.cjs: the
    script now finds the Type the address boxes by their input type."""
    cjs = (SHOTS / "phone.cjs").read_text()
    assert 'getByLabel("Access key"' not in cjs
    assert 'input[type="password"]' in cjs and 'input[type="url"]' in cjs
