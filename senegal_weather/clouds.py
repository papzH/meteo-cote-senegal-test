"""Storm clouds seen from space: NOAA's GOES-19 satellite, infrared band 13, a new picture every 10 minutes, by night too.

A cloud top at -60 °C or colder is taken for a storm. Checked against Google's satellite rain archive (PARDIG) over
59 moments of July to September 2026 at the 37 places: see docs/design.md. The satellite shows neither wind nor
lightning, and a storm can grow between two pictures, so seeing nothing is never reported as "no danger"."""
from __future__ import annotations

import io
import math
import re
import struct
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .net import SourceError, get, get_range
from .places import haversine_km

BUCKET = "https://noaa-goes19.s3.amazonaws.com/"
STORM_C = -60.0
NEAR_KM = 100
MAX_AGE = timedelta(minutes=60)
WEST, EAST, SOUTH, NORTH, STEP = -21.5, -10.0, 11.0, 18.0, 0.025  # degrees: Senegal, its waters, and 100 km around
SCAN_DELAY = timedelta(minutes=4)  # the satellite scans from north to south and reaches Senegal 4 minutes after the start


@dataclass
class Sky:
    time: datetime
    tops: object  # °C at each grid point, first row = NORTH, first column = WEST


def grid():
    import numpy as np
    return (np.linspace(NORTH, SOUTH, round((NORTH - SOUTH) / STEP) + 1),
            np.linspace(WEST, EAST, round((EAST - WEST) / STEP) + 1))


class _Remote(io.RawIOBase):
    """Reads parts of a file on the web, so that only Senegal is downloaded: about 2.5 MB out of 24."""
    BLOCK = 1 << 17

    def __init__(self, url, size, fetch):
        self.url, self.size, self.fetch, self.at, self.blocks = url, size, fetch, 0, {}

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.at

    def seek(self, offset, whence=0):
        self.at = offset + (0, self.at, self.size)[whence]
        return self.at

    def readinto(self, buffer):
        count = min(len(buffer), self.size - self.at)
        if count <= 0:
            return 0
        first, last = self.at // self.BLOCK, (self.at + count - 1) // self.BLOCK
        absent = [i for i in range(first, last + 1) if i not in self.blocks]
        if absent:
            start, end = absent[0] * self.BLOCK, min((absent[-1] + 1) * self.BLOCK, self.size)
            body = self.fetch(self.url, start, end)
            for i in range(absent[0], absent[-1] + 1):
                self.blocks[i] = body[(i - absent[0]) * self.BLOCK:(i - absent[0] + 1) * self.BLOCK]
        skip = self.at - first * self.BLOCK
        buffer[:count] = b"".join(self.blocks[i] for i in range(first, last + 1))[skip:skip + count]
        self.at += count
        return count


def newest(now: datetime, getter=get) -> tuple[str, int, datetime]:
    """Address, size and time of the latest picture."""
    for hour in (now, now - timedelta(hours=1)):
        page = getter(BUCKET, {"list-type": 2, "prefix": f"ABI-L2-CMIPF/{hour:%Y/%j/%H}/OR_ABI-L2-CMIPF-M6C13_G19_"}).decode("utf-8", "replace")
        files = re.findall(r"<Key>([\w./-]+_s(\d{11})\d*_[\w.-]+\.nc)</Key>.*?<Size>(\d+)</Size>", page)
        found = [(datetime.strptime(stamp, "%Y%j%H%M").replace(tzinfo=timezone.utc) + SCAN_DELAY, key, int(size))
                 for key, stamp, size in files]
        found = [f for f in found if timedelta(0) <= now - f[0] <= MAX_AGE]
        if found:
            time, key, size = max(found)
            return BUCKET + key, size, time
    raise SourceError("no satellite picture from the last hour")


def _angles(projection, height_km):
    """Where the satellite sees a point at this height above each grid point (scan angles, GOES-R user guide 5.1.2)."""
    import numpy as np
    value = {k: float(np.ravel(projection[k])[0]) for k in
             ("semi_major_axis", "semi_minor_axis", "perspective_point_height", "longitude_of_projection_origin")}
    a, b = value["semi_major_axis"], value["semi_minor_axis"]
    distance = value["perspective_point_height"] + a
    lats, lons = grid()
    lat, lon = np.radians(lats)[:, None], np.radians(lons - value["longitude_of_projection_origin"])[None, :]
    flat = 1 - b * b / a / a
    curve, h = a / np.sqrt(1 - flat * np.sin(lat) ** 2), height_km * 1000
    x = distance - (curve + h) * np.cos(lat) * np.cos(lon)
    y = (curve + h) * np.cos(lat) * np.sin(lon)
    z = (((1 - flat) * curve + h) * np.sin(lat)) * np.ones_like(lon)
    return np.arcsin(y / np.sqrt(x ** 2 + y ** 2 + z ** 2)), np.arctan(z / x)


def _tops(file):
    """Temperature above each grid point. The satellite looks from low in the west, so a high cloud appears up to 35 km
    too far east: from the highest level down, each point takes the first cloud cold enough to be at that level."""
    import numpy as np
    band, projection = file["CMI"], file["goes_imager_projection"].attrs
    scale = {n: (float(np.ravel(file[n].attrs["scale_factor"])[0]), float(np.ravel(file[n].attrs["add_offset"])[0])) for n in "xy"}
    levels = [*np.arange(16, 3.9, -0.5), 0.0]
    places = []
    for level in levels:
        x, y = _angles(projection, level)
        places.append((np.rint((y - scale["y"][1]) / scale["y"][0]).astype(int), np.rint((x - scale["x"][1]) / scale["x"][0]).astype(int)))
    top, left = min(r.min() for r, _ in places), min(c.min() for _, c in places)
    bottom, right = max(r.max() for r, _ in places), max(c.max() for _, c in places)
    if top < 0 or left < 0 or bottom >= band.shape[0] or right >= band.shape[1]:
        raise SourceError("Senegal is outside the satellite picture")
    raw = band[top:bottom + 1, left:right + 1]
    seen = raw * float(np.ravel(band.attrs["scale_factor"])[0]) + float(np.ravel(band.attrs["add_offset"])[0]) - 273.15
    seen[raw == int(np.ravel(band.attrs["_FillValue"])[0])] = np.nan
    if np.isnan(seen).any():
        raise SourceError("part of the satellite picture is missing")
    out = np.full(places[0][0].shape, np.nan)
    for level, (r, c) in zip(levels, places):
        value = seen[r - top, c - left]
        take = np.isnan(out) & ((value <= 27 - 6.5 * level) | (level == 0))  # the air is about this cold at that height
        out[take] = value[take]
    return out


def fetch(now: datetime, getter=get, part=get_range) -> Sky:
    try:
        import h5py
    except ImportError as exc:
        raise SourceError("h5py is not installed") from exc
    url, size, time = newest(now, getter)
    try:
        with h5py.File(_Remote(url, size, part), "r") as file:
            return Sky(time, _tops(file))
    except (OSError, KeyError, ValueError, IndexError) as exc:
        raise SourceError(f"unreadable satellite picture: {exc}") from exc


def near(sky: Sky, place) -> dict:
    """The closest storm cloud within 100 km: {"time", "storm": None or {"km", "direction_deg"}}."""
    import numpy as np
    lats, lons = grid()
    margin = NEAR_KM / 111.2
    if not (SOUTH + margin <= place.lat <= NORTH - margin
            and WEST + margin / math.cos(math.radians(place.lat)) <= place.lon <= EAST - margin / math.cos(math.radians(place.lat))):
        raise SourceError("too close to the edge of the satellite picture")
    rows, columns = np.nonzero(sky.tops <= STORM_C)
    found = None
    if len(rows):
        north = (lats[rows] - place.lat) * 111.2
        east = (lons[columns] - place.lon) * 111.2 * math.cos(math.radians(place.lat))
        i = int(np.hypot(north, east).argmin())
        km = haversine_km(place.lat, place.lon, float(lats[rows[i]]), float(lons[columns[i]]))
        if km <= NEAR_KM:
            found = {"km": round(km), "direction_deg": round(math.degrees(math.atan2(east[i], north[i])) % 360)}
    return {"time": sky.time, "storm": found}


SHADES = 24  # shades of white, from clear to thick high cloud; the last colour is the yellow of storm clouds


def png(sky: Sky) -> bytes:
    """The clouds alone on a clear background, to lay over the map. Yellow is exactly what the storm check counts."""
    import numpy as np
    tops = sky.tops
    shade = np.clip((0 - tops) / 60 * SHADES, 0, SHADES - 1).astype(np.uint8)  # from 0 °C: low clouds look like the ground
    shade[tops <= STORM_C] = SHADES
    rows = np.hstack([np.zeros((len(shade), 1), np.uint8), shade]).tobytes()
    palette = b"\xff\xff\xff" * SHADES + b"\xff\xc5\x24"
    clear = bytes(round(200 * i / (SHADES - 1)) for i in range(SHADES)) + b"\xff"

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    height, width = shade.shape
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0))
            + chunk(b"PLTE", palette) + chunk(b"tRNS", clear) + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))
