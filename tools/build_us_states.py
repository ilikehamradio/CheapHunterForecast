#!/usr/bin/env python3
"""One-time converter: the US Census cartographic boundary file of states (1:20,000,000) into the small file the
server reads to find which state a property is in, offline (src/chforecast/data/us_states.json.gz, used by rut.py).

    curl -O https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_state_20m.zip
    python3 -I tools/build_us_states.py cb_2023_us_state_20m.zip src/chforecast/data/us_states.json.gz

Standard library only (it reads the shapefile and its .dbf itself), so it adds nothing to the server's
dependencies. Census boundary files are works of the US government, in the public domain (17 U.S.C. 105).

Output: {"source": ..., "scale": 100, "states": [[code, name, [lon_min, lat_min, lon_max, lat_max], [ring, ...]], ...]}
with each ring a flat list [lon, lat, lon, lat, ...] in hundredths of a degree (integers, about 1 km).
"""
from __future__ import annotations

import gzip
import io
import json
import struct
import sys
import zipfile

# state FIPS -> postal code (the 50 states, DC and Puerto Rico; the 20m file has no other territories)
SCALE = 100
STATES = {"01": "AL", "02": "AK", "04": "AZ", "05": "AR", "06": "CA", "08": "CO", "09": "CT", "10": "DE", "11": "DC",
          "12": "FL", "13": "GA", "15": "HI", "16": "ID", "17": "IL", "18": "IN", "19": "IA", "20": "KS", "21": "KY",
          "22": "LA", "23": "ME", "24": "MD", "25": "MA", "26": "MI", "27": "MN", "28": "MS", "29": "MO", "30": "MT",
          "31": "NE", "32": "NV", "33": "NH", "34": "NJ", "35": "NM", "36": "NY", "37": "NC", "38": "ND", "39": "OH",
          "40": "OK", "41": "OR", "42": "PA", "44": "RI", "45": "SC", "46": "SD", "47": "TN", "48": "TX", "49": "UT",
          "50": "VT", "51": "VA", "53": "WA", "54": "WV", "55": "WI", "56": "WY", "72": "PR"}


def read_dbf(data: bytes) -> list[dict]:
    n, hlen, rlen = struct.unpack("<xxxxIHH", data[:12])
    fields, off = [], 32
    while data[off] != 0x0D:
        name = data[off:off + 11].split(b"\0")[0].decode("ascii")
        fields.append((name, data[off + 16]))
        off += 32
    out = []
    for i in range(n):
        rec, pos, row = data[hlen + i * rlen:hlen + (i + 1) * rlen], 1, {}
        for name, size in fields:
            row[name] = rec[pos:pos + size].decode("utf-8", "replace").strip()
            pos += size
        out.append(row)
    return out


def read_shp(data: bytes) -> list[list[list[tuple[float, float]]]]:
    shapes, off = [], 100
    while off < len(data):
        _, clen = struct.unpack(">II", data[off:off + 8])
        body = data[off + 8:off + 8 + clen * 2]
        off += 8 + clen * 2
        if struct.unpack("<i", body[:4])[0] != 5:      # polygon
            shapes.append([])
            continue
        nparts, npts = struct.unpack("<ii", body[36:44])
        parts = list(struct.unpack(f"<{nparts}i", body[44:44 + 4 * nparts])) + [npts]
        base = 44 + 4 * nparts
        pts = [struct.unpack("<dd", body[base + 16 * k:base + 16 * k + 16]) for k in range(npts)]
        shapes.append([pts[parts[j]:parts[j + 1]] for j in range(nparts)])
    return shapes


def main(src: str, dst: str):
    with zipfile.ZipFile(src) as z:
        stem = next(n[:-4] for n in z.namelist() if n.endswith(".shp"))
        rows = read_dbf(z.read(stem + ".dbf"))
        shapes = read_shp(z.read(stem + ".shp"))
    states = []
    for row, rings in zip(rows, shapes):
        st = STATES.get(row["STATEFP"])
        if not st or not rings:
            continue
        flat, xs, ys = [], [], []
        for ring in rings:
            r = []
            for lon, lat in ring:
                x, y = round(lon * SCALE), round(lat * SCALE)
                if len(r) >= 2 and r[-2] == x and r[-1] == y:
                    continue
                r += [x, y]
                xs.append(x)
                ys.append(y)
            if len(r) >= 6:
                flat.append(r)
        states.append([st, row["NAME"], [min(xs), min(ys), max(xs), max(ys)], flat])
    states.sort(key=lambda c: c[0])
    out = {"source": f"US Census Bureau, cartographic boundary file {stem} (public domain)", "scale": SCALE,
           "states": states}
    raw = json.dumps(out, separators=(",", ":")).encode()
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as g:   # mtime 0: the same input gives the same bytes
        g.write(raw)
    with open(dst, "wb") as f:
        f.write(buf.getvalue())
    print(f"{len(states)} states, {len(raw)} bytes, {len(buf.getvalue())} gzipped -> {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
