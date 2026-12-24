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
