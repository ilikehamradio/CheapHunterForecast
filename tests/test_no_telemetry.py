"""ONNX Runtime's telemetry stays off: the server never phones home (docs/data-sources.md)."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_importing_the_server_turns_onnxruntime_telemetry_off():
    env = {k: v for k, v in os.environ.items() if k != "ORT_DISABLE_TELEMETRY"}
    env["PYTHONPATH"] = str(ROOT / "src")
    out = subprocess.run([sys.executable, "-c", "import os, chforecast; print(os.environ.get('ORT_DISABLE_TELEMETRY'))"],
                         env=env, capture_output=True, text=True, check=True).stdout.strip()
    assert out == "1"


def test_a_user_setting_cannot_turn_it_back_on():
    env = {**os.environ, "ORT_DISABLE_TELEMETRY": "0", "PYTHONPATH": str(ROOT / "src")}
    out = subprocess.run([sys.executable, "-c", "import os, chforecast; print(os.environ['ORT_DISABLE_TELEMETRY'])"],
                         env=env, capture_output=True, text=True, check=True).stdout.strip()
    assert out == "1"


def test_the_image_sets_it_too():
    assert "ORT_DISABLE_TELEMETRY=1" in (ROOT / "Dockerfile").read_text()
