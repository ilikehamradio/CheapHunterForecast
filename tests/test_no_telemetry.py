"""ONNX Runtime's telemetry stays off: the server never phones home (docs/data-sources.md).

ONNX Runtime's Linux builds contact mobile.events.data.microsoft.com a few seconds after the first model loads;
only ORT_DISABLE_TELEMETRY=1 stops it. These run in CI and in tools/release.sh and the image workflow's test job,
so a release fails if the variable goes missing from the package import or the image.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / "src" / "chforecast" / "__init__.py"


def _run(env):
    env = {**env, "PYTHONPATH": str(ROOT / "src")}
    return subprocess.run([sys.executable, "-c", "import os, chforecast; print(os.environ.get('ORT_DISABLE_TELEMETRY'))"],
                          env=env, capture_output=True, text=True, check=True).stdout.strip()


def test_importing_the_server_turns_onnxruntime_telemetry_off():
    assert _run({k: v for k, v in os.environ.items() if k != "ORT_DISABLE_TELEMETRY"}) == "1"


def test_a_user_setting_cannot_turn_it_back_on():
    assert _run({**os.environ, "ORT_DISABLE_TELEMETRY": "0"}) == "1"


def test_it_is_set_before_anything_imports_onnxruntime():
    # in the package's __init__ (runs before every submodule), and nothing there imports onnxruntime first
    src = INIT.read_text()
    at = src.index('os.environ["ORT_DISABLE_TELEMETRY"] = "1"')
    assert "onnxruntime" not in re.sub(r"#.*", "", src[:at])
    for f in (ROOT / "src" / "chforecast").rglob("*.py"):
        if f != INIT:
            assert not re.search(r"^import onnxruntime|^from onnxruntime", f.read_text(), re.M), f"{f}: import it inside a function"


def test_the_image_sets_it_in_an_env_instruction():
    text = re.sub(r"\\\n", " ", (ROOT / "Dockerfile").read_text())
    envs = [l for l in text.splitlines() if l.startswith("ENV ")]
    assert any(re.search(r"(^|\s)ORT_DISABLE_TELEMETRY=1(\s|$)", l) for l in envs), envs


def test_the_privacy_notes_say_so():
    for doc in ("README.md", "docs/data-sources.md"):
        assert "ORT_DISABLE_TELEMETRY=1" in (ROOT / doc).read_text(), doc
