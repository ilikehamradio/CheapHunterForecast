"""CheapHunter Forecast: self-hosted trail-camera analysis and hunting forecast server."""
import os

# ONNX Runtime's Linux builds send usage telemetry to Microsoft (mobile.events.data.microsoft.com) a few seconds
# after the first model loads; ort.disable_telemetry_events() doesn't stop it, this variable does. Set before
# onnxruntime is imported anywhere, and always on: the server sends no telemetry (docs/data-sources.md).
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

__version__ = "0.1.29"
API_VERSION = 1
