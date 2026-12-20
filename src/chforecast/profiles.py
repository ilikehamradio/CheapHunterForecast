"""Camera profiles: how to read a photo's time and temperature for a given camera model.

Add a profile when a new camera brand shows up. A profile matches on EXIF make/model or on the file name.
Box coordinates are fractions of the full frame, so they work at any resolution of the same layout.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    name: str
    make: str | None = None                 # EXIF Make (exact, case-insensitive)
    model_prefix: str | None = None         # EXIF Model starts with this
    filename_re: re.Pattern | None = None   # file-name match; groups (yymmdd, hhmmss) give the time
    temp_box: tuple[float, float, float, float] | None = None   # info-bar strip around the thermometer
    ir_skip_top_rows: int = 0               # rows of the 64x36 IR thumbnail to skip (a date stamp at the top)

    def matches(self, filename: str, make: str, model: str) -> bool:
        if self.filename_re is not None:
            return bool(self.filename_re.match(filename))
        if self.make and make.strip().lower() != self.make.lower():
            return False
        if self.model_prefix and not model.strip().upper().startswith(self.model_prefix.upper()):
            return False
        return bool(self.make or self.model_prefix)


# Ubia-style cameras: no EXIF and no temperature bar; time in the file name YYMMDD_HHMMSS_..._PH.jpg (full size).
# _P.jpg are thumbnails, skipped when the full-size photo exists (see sources.skip_thumbnail).
UBIA_RE = re.compile(r"^(?:\d{6}_)?(\d{6})_(\d{6})_\d+_\d+_PH?\.jpg$", re.I)
UBIA_THUMB_RE = re.compile(r"^(?:\d{6}_)?\d{6}_\d{6}_\d+_\d+_P\.jpg$", re.I)

PROFILES = [
    # Browning (EXIF Make 'Prometheus', Model 'BTC...'): thermometer + temperature around x 850-1150,
    # y 2048-2084 on a 3712x2088 frame
    Profile("browning-btc", make="Prometheus", model_prefix="BTC",
            temp_box=(850 / 3712, 2048 / 2088, 1150 / 3712, 2084 / 2088)),
    Profile("ubia", filename_re=UBIA_RE, ir_skip_top_rows=4),
]
GENERIC = Profile("generic")


def find(filename: str, make: str = "", model: str = "") -> Profile:
    for p in PROFILES:
        if p.matches(filename, make or "", model or ""):
            return p
    return GENERIC
