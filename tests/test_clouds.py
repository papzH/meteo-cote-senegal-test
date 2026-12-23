"""Storm clouds. goes19_20260815.nc is the part around Senegal of a real GOES-19 picture, with storms, 15 August 2026."""
import shutil
import struct
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import forecast
import h5py
import numpy as np
import pytest
from helpers import NOW, hours, obs, report, sky_with, waves
from senegal_weather import clouds, net, render
from senegal_weather.fuse import fuse
from senegal_weather.net import SourceError
from senegal_weather.places import LAT_RANGE, LON_RANGE, from_coordinates, from_name

REAL = Path(__file__).parent / "fixtures" / "goes19_20260815.nc"
KAYAR = from_name("Kayar")
AUGUST = datetime(2026, 8, 15, 19, 5, tzinfo=timezone.utc)
ENTRY = "<Contents><Key>ABI-L2-CMIPF/2026/{d}/OR_ABI-L2-CMIPF-M6C13_G19_s2026{s}214_e1_c1.nc</Key><LastModified>x</LastModified><Size>{n}</Size></Contents>"


def bucket(*files, log=None):
    """A stand-in for NOAA's file list. files: (day/hour, start as DDDHHMM, size)."""
    def getter(url, params=None, timeout=0):
        if log is not None:
            log.append(params["prefix"])
        return "".join(ENTRY.format(d=d, s=s, n=n) for d, s, n in files if f"/2026/{d}/" in params["prefix"]).encode()
    return getter


def part_of(path):
    return lambda url, start, end: path.read_bytes()[start:end]


def sky(path=REAL):
    return clouds.fetch(AUGUST, bucket(("227/18", "2271850", path.stat().st_size)), part_of(path))


@pytest.fixture
def edited(tmp_path):
    """The real file with its picture replaced."""
    def make(change):
        path = tmp_path / "x.nc"
        shutil.copy(REAL, path)
        with h5py.File(path, "r+") as f:
            change(f)
        return path
    return make


def counts(f, celsius):
    band = f["CMI"].attrs
    return int(round((celsius + 273.15 - float(band["add_offset"][0])) / float(band["scale_factor"][0])))


def test_real_storms_are_found():
    found = sky()
    assert found.time == datetime(2026, 8, 15, 18, 54, tzinfo=timezone.utc)
    assert found.tops.min() == pytest.approx(-82, abs=2) and found.tops.max() < 40
    seen = {n: clouds.near(found, from_name(n))["storm"] for n in ("Kayar", "Dakar", "Kédougou")}
    assert seen["Kayar"]["km"] == pytest.approx(37, abs=3) and seen["Kédougou"]["km"] == pytest.approx(19, abs=3)


def test_high_cloud_is_put_back_above_its_place(edited):
    """The satellite looks from low in the west: a 14 km high cloud over Dakar appears some 30 km further east."""
    dakar = from_name("Dakar")

    def cloud_over_dakar(f):
        lats, lons = clouds.grid()
        x, y = (a[abs(lats - dakar.lat).argmin(), abs(lons - dakar.lon).argmin()] for a in clouds._angles(f["goes_imager_projection"].attrs, 14))
        row, column = (round((v - f[n].attrs["add_offset"][0]) / f[n].attrs["scale_factor"][0]) for v, n in ((y, "y"), (x, "x")))
        f["CMI"][...] = counts(f, 20)
        f["CMI"][row - 1:row + 2, column - 1:column + 2] = counts(f, -64.5)
    fixed = clouds.near(sky(edited(cloud_over_dakar)), dakar)["storm"]
    assert fixed["km"] <= 5


def test_missing_part_of_the_picture_is_an_error_not_a_clear_sky(edited):
    def hole(f):
        f["CMI"][180:184, 150:154] = -1
    with pytest.raises(SourceError, match="missing"):
        sky(edited(hole))


def test_broken_file_is_an_error(tmp_path):
    path = tmp_path / "x.nc"
    path.write_bytes(b"<html>busy</html>" * 100)
    with pytest.raises(SourceError, match="unreadable"):
        sky(path)


def test_latest_picture_is_chosen():
    log = []
    url, size, time = clouds.newest(AUGUST, bucket(("227/18", "2271840", 1), ("227/18", "2271850", 2), log=log))
    assert size == 2 and time.minute == 54 and url.startswith(clouds.BUCKET) and len(log) == 2  # nothing yet at 19 h: look at 18 h
    assert clouds.newest(AUGUST, bucket(("227/18", "2271850", 2), ("227/19", "2271900", 3)))[1] == 3


@pytest.mark.parametrize("files", [(), (("227/18", "2271800", 5),), (("227/19", "2271940", 5),)])
def test_no_picture_an_old_one_or_one_from_the_future(files):
    with pytest.raises(SourceError, match="last hour"):
        clouds.newest(AUGUST, bucket(*files))


@pytest.mark.parametrize("north,east,direction", [(0.4, 0, 0), (0, 0.4, 90), (-0.4, 0, 180), (0, -0.4, 270)])
def test_distance_and_direction(north, east, direction):
    storm = clouds.near(sky_with((KAYAR.lat + north, KAYAR.lon + east)), KAYAR)["storm"]
    assert storm["km"] == pytest.approx(43, abs=5) and min(abs(storm["direction_deg"] - direction), 360 - abs(storm["direction_deg"] - direction)) <= 6


def test_distant_or_warmer_clouds_do_not_count():
    assert clouds.near(sky_with((KAYAR.lat, KAYAR.lon + 1.1)), KAYAR)["storm"] is None
    high = sky_with()
    high.tops[:] = -59.9
    assert clouds.near(high, KAYAR)["storm"] is None


def test_every_place_covered_has_100_km_of_sky_around_it():
    for lat in LAT_RANGE:
        for lon in LON_RANGE:
            assert clouds.near(sky_with(), from_coordinates(lat, lon))["storm"] is None


def test_picture_shows_what_the_check_counts():
    found = sky()
    data = clouds.png(found)
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) < 60_000
    at, parts = 8, {}
    while at < len(data):
        size, kind = struct.unpack(">I4s", data[at:at + 8])
        body = data[at + 8:at + 8 + size]
        assert struct.unpack(">I", data[at + 8 + size:at + 12 + size])[0] == zlib.crc32(kind + body)
        parts[kind], at = body, at + 12 + size
    width, height = struct.unpack(">II", parts[b"IHDR"][:8])
    assert (height, width) == found.tops.shape
    pixels = np.frombuffer(zlib.decompress(parts[b"IDAT"]), np.uint8).reshape(height, width + 1)[:, 1:]
    assert (pixels == clouds.SHADES).sum() == (found.tops <= clouds.STORM_C).sum() > 0


def decide(place_sky, **k):
    return fuse(KAYAR, NOW, k.get("official", report()), obs(), hours(96), waves(n=96), sky=place_sky)


def test_storm_cloud_raises_caution_and_nothing_lowers_a_level():
    storm = {"time": NOW, "storm": {"km": 35, "direction_deg": 90}}
    clear = {"time": NOW, "storm": None}
    assert decide(storm)["alert_level"] == "ADVISORY" and decide(clear)["alert_level"] == decide(None)["alert_level"] == "NONE"
    assert decide(clear, official=report("STALE"))["alert_level"] == "UNKNOWN"
    text = render.to_text(decide(storm), "fr", render.template_summary(decide(storm), "fr"))
    assert "nuages d'orage vus par satellite, à 35 km à l'est" in text
    assert render.satellite_text(decide(storm), "fr") == f"Satellite, {NOW:%H:%M} UTC : nuages d'orage à 35 km à l'est."
    assert "Un orage peut se former" in render.satellite_text(decide(clear), "fr")
    assert "n'ont pas pu être vérifiés" in render.satellite_text(decide(None), "fr")
    assert render.to_json(decide(storm), "en", {}, "")["satellite"]["storm"]["km"] == 35


def test_satellite_fault_leaves_the_other_sources_alone(monkeypatch):
    monkeypatch.setattr(forecast.bulletins, "official", lambda *a: report())

    def getter(*a, **k):
        raise SourceError("off")
    r = forecast.gather(KAYAR, NOW, getter=getter, sky=lambda: 1 / 0)
    assert r["satellite"] is None and "ZeroDivisionError" in r["errors"]["satellite"] and r["anacim"].status == "CHECKED"


@pytest.mark.parametrize("status,body,works", [(206, b"abcd", True), (200, b"abcdefgh", False), (206, b"ab", False)])
def test_partial_download(monkeypatch, status, body, works):
    class Answer:
        def __init__(self):
            self.status = status

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            return body[:n]
    asked = []
    monkeypatch.setattr(net.urllib.request, "urlopen", lambda r, timeout: asked.append(r.get_header("Range")) or Answer())
    if works:
        assert net.get_range("https://x.org/f", 10, 14) == body and asked == ["bytes=10-13"]
    else:
        with pytest.raises(SourceError):
            net.get_range("https://x.org/f", 10, 14)
