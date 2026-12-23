import json
from datetime import timedelta

import pytest
from helpers import NOW, hours, obs, report, waves
from senegal_weather.fuse import fuse
from senegal_weather.net import SharedFetcher, SourceError
from senegal_weather.places import from_name

METEO, ANACIM = "https://api.open-meteo.com/v1/forecast", "https://www.anacim.sn/x.pdf"
METAR = "https://aviationweather.gov/api/data/metar"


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
    waits = []
    failing = SharedFetcher(NOW, getter=source(log, "timeout"), wait=waits.append)
    for _ in range(3):
        with pytest.raises(SourceError):
            failing(ANACIM)
    assert len(log) == 2 and waits == [5]  # a fault may last a moment only: one more try, then never again
    log.clear()
    missing = SharedFetcher(NOW, getter=source(log, "HTTP 404: Not Found"), wait=waits.append)
    with pytest.raises(SourceError):
        missing(ANACIM)
    assert len(log) == 1 and waits == [5]


def test_airport_reports_are_asked_for_every_time_and_reused_only_after_a_fault(tmp_path):
    log, store = [], tmp_path / "c.json"
    first = SharedFetcher(NOW, store, getter=source(log))
    first(METAR)
    first.save()
    soon = NOW + timedelta(minutes=30)
    SharedFetcher(soon, store, getter=source(log))(METAR)
    assert len(log) == 2  # not taken from the store while the service answers
    down = SharedFetcher(soon, store, getter=source(log, "HTTP 502: Bad Gateway"), wait=lambda s: None)
    assert down(METAR) == b"data" and list(down.reused.values()) == [NOW]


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


def test_every_hour_is_shown_for_three_days():
    sea = waves(n=96)
    sea[4]["wave_m"] = 3.1
    r = fuse(from_name("Kayar"), NOW, report(), obs(), hours(96), sea)
    assert [h["time"] for h in r["hours"]] == [NOW.replace(minute=0) + timedelta(hours=i) for i in range(72)]
    assert r["hours"][4]["wave_m"] == 3.1 and r["hours"][4]["signals"] == {"wave_m": ("WARNING", 3.1)}
    assert not r["hours"][5]["signals"]
    assert fuse(from_name("Kayar"), NOW, report(), None, None, sea)["hours"][0]["wind_kt"] is None


def test_a_fresh_forecast_is_not_asked_again(tmp_path):
    first = SharedFetcher(NOW, tmp_path / "c.json", getter=source([]))
    first(METEO), first(ANACIM), first.save()
    log = []
    SharedFetcher(NOW + timedelta(minutes=30), tmp_path / "c.json", getter=source(log))(METEO)
    assert log == []
    later = SharedFetcher(NOW + timedelta(minutes=30), tmp_path / "c.json", getter=source(log))
    later(ANACIM)
    assert log == [ANACIM]  # warnings are always asked again
    SharedFetcher(NOW + timedelta(hours=2), tmp_path / "c.json", getter=source(log))(METEO)
    assert log == [ANACIM, METEO]


def many(log, *errors):
    """Answers like Open-Meteo: a list for several places, one object for a single one."""
    errors = list(errors)

    def getter(url, params=None, timeout=0):
        log.append(params)
        if errors and (error := errors.pop(0)):
            raise SourceError(error)
        found = [{"at": x} for x in str(params["latitude"]).split(",")]
        return json.dumps(found if len(found) > 1 else found[0]).encode()
    return getter


def places(n):
    return [{"latitude": i, "longitude": -17, "models": "m"} for i in range(n)]


@pytest.mark.parametrize("n,requests", [(1, 1), (37, 1), (51, 2)])
def test_many_places_go_in_one_request_and_each_gets_its_own_answer(tmp_path, n, requests):
    log = []
    fetch = SharedFetcher(NOW, tmp_path / "c.json", getter=many(log))
    fetch.prefetch(METEO, places(n) * 2)
    assert [json.loads(fetch(METEO, q))["at"] for q in places(n)] == [str(i) for i in range(n)] and len(log) == requests
    fetch.save()
    SharedFetcher(NOW + timedelta(minutes=30), tmp_path / "c.json", getter=many(log)).prefetch(METEO, places(n))
    assert len(log) == requests  # still fresh


@pytest.mark.parametrize("error,waited", [("HTTP 429: Minutely API request limit exceeded.", [61]), ("handshake timed out", [3])])
def test_a_passing_refusal_is_tried_once_more(error, waited):
    log, waits = [], []
    fetch = SharedFetcher(NOW, getter=many(log, error))
    fetch.prefetch(METEO, places(3), waits.append)
    assert waits == waited and len(log) == 2 and json.loads(fetch(METEO, places(3)[2])) == {"at": "2"}


def test_a_daily_refusal_ends_it_and_says_why():
    log, waits = [], []
    fetch = SharedFetcher(NOW, getter=many(log, "HTTP 429: Daily API request limit exceeded."))
    fetch.prefetch(METEO, places(120), waits.append)
    with pytest.raises(SourceError, match="Daily"):
        fetch(METEO, places(3)[0])
    assert len(log) == 1 and not waits


def test_an_answer_that_does_not_match_is_not_used():
    fetch = SharedFetcher(NOW, getter=lambda url, params=None, timeout=0: b'[{"at": 1}]')
    fetch.prefetch(METEO, places(3), lambda s: None)
    assert not fetch.saved
