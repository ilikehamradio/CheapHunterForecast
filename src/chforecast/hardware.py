"""What the server runs on: the board or computer model, shown in Settings, and whether it is a Raspberry Pi (the
setup wizard then offers an external drive for photos).

Read from files any process may read: the device tree (/proc/device-tree/model), the Raspberry Pi kernel's "Model"
line in /proc/cpuinfo (Docker hides /sys/firmware, so the device tree is often missing in a container), and on PCs
the DMI product name. Never the serial number or any other id. CHF_HOST_ROOT points all of it at a fake tree
(tests, screenshots).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

PLACEHOLDERS = {"", "to be filled by o.e.m.", "system product name", "default string", "not applicable", "none",
                "system manufacturer", "o.e.m.", "unknown"}


def root() -> Path:
    return Path(os.environ.get("CHF_HOST_ROOT") or "/")


def _read(p: Path, limit: int = 256) -> str:
    try:
        with open(p, "rb") as f:
            return f.read(limit).replace(b"\x00", b"").decode("utf-8", "replace").strip()
    except OSError:
        return ""


def model(base: Path | None = None) -> str | None:
    """'Raspberry Pi 5 Model B Rev 1.0', 'Dell Inc. OptiPlex 7050', or None when nothing says."""
    base = base or root()
    for rel in ("proc/device-tree/model", "sys/firmware/devicetree/base/model"):
        m = _read(base / rel)
        if m:
            return m[:120]
    try:
        with open(base / "proc/cpuinfo", encoding="utf-8", errors="replace") as f:
            for line in f:
                k, _, v = line.partition(":")
                if k.strip() == "Model" and v.strip():
                    return v.strip()[:120]
    except OSError:
        pass
    vendor = _read(base / "sys/class/dmi/id/sys_vendor")
    product = _read(base / "sys/class/dmi/id/product_name")
    if product.lower() in PLACEHOLDERS:
        return None
    if vendor.lower() in PLACEHOLDERS or product.lower().startswith(vendor.lower()):
        vendor = ""
    return re.sub(r"\s+", " ", f"{vendor} {product}").strip()[:120] or None


def is_pi(m: str | None) -> bool:
    return bool(m) and "raspberry pi" in m.lower()


def info(base: Path | None = None) -> dict:
    m = model(base)
    return {"model": m, "is_pi": is_pi(m)}
