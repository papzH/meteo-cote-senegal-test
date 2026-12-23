from datetime import timedelta

import pytest
from helpers import NOW
from senegal_weather import metar, model
from senegal_weather.net import SourceError, get
from senegal_weather.places import from_name


def record(icao, minutes=20, **over):
    return {"icaoId": icao, "obsTime": int((NOW - timedelta(minutes=minutes)).timestamp()), "temp": 24, "wdir": 20,
            "wspd": 12, "visib": "6+", "rawOb": f"METAR {icao} 231200Z 02012KT 9999 FEW020 24/15 Q1014", **over}


def pick(*records, town="Matam"):
    return metar.pick_observation(list(records), from_name(town), NOW)


def test_nearest_fresh_station_wins_over_stale_or_future_one():
    assert pick(record("GOSM"), record("GOTB")).icao == "GOSM"
    assert pick(record("GOSM", 180), record("GOTB")).icao == "GOTB"
    assert pick(record("GOSM", -60), record("GOTB")).icao == "GOTB"


def test_newest_report_of_a_station_is_used():
    assert pick(record("GOSM", 80, temp=20), record("GOSM", 20, temp=30)).temp_c == 30


def test_nothing_usable():
    assert pick() is None
    assert pick(record("GOSM", 500)) is None
    assert pick(record("GOGS")) is None  # more than 250 km from Matam
    assert pick({"icaoId": "GOSM"}, {"obsTime": 1}) is None


@pytest.mark.parametrize("raw,visib,km", [
    ("METAR GOSM 231200Z 02012KT 9999 24/15", "6+", 10), ("METAR GOSM 231200Z 02012KT CAVOK 24/15", "6+", 10),
    ("METAR GOSM 231200Z 02012KT 340V050 0800 DU 24/15", 0.5, 0.8), ("", "6+", 10), ("", 1, 1.6), ("", None, None)])
def test_visibility(raw, visib, km):
    assert pick(record("GOSM", rawOb=raw, visib=visib)).visibility_km == km


def test_variable_wind_and_missing_values():
    o = pick(record("GOSM", wdir="VRB", temp=None, wspd=None))
    assert (o.wind_dir, o.temp_c, o.wind_kt) == (None, None, None)


def payload(**hourly):
    return {"latitude": 14.7, "longitude": -17.5, "hourly": {"time": ["2026-12-23T12:00", "2026-12-23T13:00"], **hourly}}


def test_forecast_nulls_and_short_arrays_stay_missing():
    rows = model.parse_forecast(payload(temperature_2m=[25, None], wind_speed_10m=[10]))
    assert rows[0]["temp_c"] == 25 and rows[1]["temp_c"] is None and rows[1]["wind_kt"] is None
    assert rows[0]["rain_mm"] is None


@pytest.mark.parametrize("bad", [None, [], {}, {"hourly": {}}, payload(), payload(temperature_2m=[None, None])])
def test_unusable_forecast(bad):
    with pytest.raises(SourceError):
        model.parse_forecast(bad)


def test_wrong_wind_unit_is_refused():
    with pytest.raises(SourceError):
        model.parse_forecast({**payload(wind_speed_10m=[10, 10]), "hourly_units": {"wind_speed_10m": "km/h"}})


def test_marine_null_or_far_away():
    dakar = from_name("Dakar")
    assert model.parse_marine(payload(wave_height=[1.5, 1.6]), dakar)[0]["wave_m"] == 1.5
    with pytest.raises(SourceError):
        model.parse_marine(payload(wave_height=[None, None]), dakar)
    with pytest.raises(SourceError):
        model.parse_marine({**payload(wave_height=[1, 1]), "latitude": 12.0}, dakar)


def test_only_https():
    with pytest.raises(SourceError):
        get("file:///etc/passwd")
