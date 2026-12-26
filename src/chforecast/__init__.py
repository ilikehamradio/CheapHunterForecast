"""CheapHunter Forecast: self-hosted trail-camera analysis and hunting forecast server."""
import os

# ONNX Runtime's Linux builds send usage telemetry to Microsoft (mobile.events.data.microsoft.com) a few seconds
# after the first model loads; ort.disable_telemetry_events() doesn't stop it, this variable does. Set before
# onnxruntime is imported anywhere, and always on: the server sends no telemetry (docs/data-sources.md).
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
# numpy's OpenBLAS starts a thread per core for every matrix product, and the forecast's are small (a few thousand
# hours by 30 columns): the threads only spin. One thread did the self-check with 100,000 photos in 90 CPU seconds
# instead of 1,100, and no slower, leaving the cores to the web app and the detector (tools/bench.py). Set before
# numpy is imported; a value set in the environment wins.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

__version__ = "0.1.42"
API_VERSION = 1
