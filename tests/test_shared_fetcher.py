from datetime import timedelta

import pytest
from helpers import NOW, hours, obs, report, waves
from senegal_weather.fuse import fuse
from senegal_weather.net import SharedFetcher, SourceError
from senegal_weather.places import from_name

METEO, ANACIM = "https://api.open-meteo.com/v1/forecast", "https://www.anacim.sn/x.pdf"


def source(log, error=None):
    def getter(url, params=None, timeout=0):
        log.append(url)
        if error:
            raise SourceError(error)
        return b"data"
    return getter


def test_each_address_is_asked_once_even_when_it_fails():
    log = []
    fetch = SharedFetcher(NOW, getter=source(log))
    assert fetch(METEO, {"a": 1}) == fetch(METEO, {"a": 1}) == b"data"
    fetch(METEO, {"a": 2})
    assert len(log) == 2
    log.clear()
    failing = SharedFetcher(NOW, getter=source(log, "timeout"))
    for _ in range(3):
        with pytest.raises(SourceError):
            failing(ANACIM)
    assert len(log) == 1


def test_host_over_its_limit_is_left_alone():
    log = []
    fetch = SharedFetcher(NOW, getter=source(log, "HTTP 429: limit"))
    for n in range(5):
        with pytest.raises(SourceError):
            fetch(METEO, {"n": n})
    assert len(log) == 1


@pytest.mark.parametrize("url,age_h,works", [(METEO, 2, True), (METEO, 7, False), (ANACIM, 1, False)])
def test_only_recent_forecasts_are_reused_never_warnings(tmp_path, url, age_h, works):
    first = SharedFetcher(NOW, tmp_path / "c.json", getter=source([]))
    first(url)
    first.save()
    later = SharedFetcher(NOW + timedelta(hours=age_h), tmp_path / "c.json", getter=source([], "HTTP 429: limit"))
    if works:
        assert later(url) == b"data" and list(later.reused.values()) == [NOW]
    else:
        with pytest.raises(SourceError):
            later(url)


def test_damaged_store_is_ignored(tmp_path):
    (tmp_path / "c.json").write_text("{oops")
    assert SharedFetcher(NOW, tmp_path / "c.json", getter=source([]))(METEO) == b"data"


def test_blocks_show_the_worst_hour():
    sea = waves()
    sea[4]["wave_m"] = 3.1
    r = fuse(from_name("Kayar"), NOW, report(), obs(), hours(), sea)
    assert len(r["blocks"]) == 8 and r["blocks"][1]["wave_m"] == 3.1
    assert (r["blocks"][0]["to"] - r["blocks"][0]["from"]) == timedelta(hours=3)
    assert fuse(from_name("Kayar"), NOW, report(), None, None, sea)["blocks"][0]["wind_kt"] is None
