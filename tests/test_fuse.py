import pytest
from helpers import NOW, alert, hours, obs, report, waves
from senegal_weather.fuse import fuse, metar_weight
from senegal_weather.places import from_coordinates, from_name

SL, TOUBA = from_name("Saint-Louis"), from_name("Touba")


def run(place=SL, anacim=None, o="default", f="default", m="default"):
    return fuse(place, NOW, anacim or report(), obs() if o == "default" else o,
                hours() if f == "default" else f, waves() if m == "default" else m)


def test_all_quiet_and_all_checked_is_none():
    r = run()
    assert (r["alert_level"], r["alignment"], r["missing"]) == ("NONE", "HIGH", [])


@pytest.mark.parametrize("status", ["STALE", "PARTIAL", "UNAVAILABLE"])
def test_unconfirmed_anacim_is_never_none(status):
    r = run(anacim=report(status))
    assert (r["alert_level"], r["alignment"]) == ("UNKNOWN", "NOT_ASSESSED")


def test_missing_waves_or_forecast_is_never_none():
    assert run(m=None)["alert_level"] == "UNKNOWN"
    assert run(m=waves(n=6))["alert_level"] == "UNKNOWN"
    assert run(f=None)["alert_level"] == "UNKNOWN"
    assert run(f=hours(gust_kt=None))["alert_level"] == "UNKNOWN"
    assert run(TOUBA, m=None)["alert_level"] == "NONE"  # inland: waves do not matter


def test_everything_down():
    r = fuse(from_coordinates(16.0, -17.2), NOW, report("UNAVAILABLE"), None, None, None)
    assert r["alert_level"] == "UNKNOWN" and r["current"]["temp_c"] is None and r["sea"] is None


@pytest.mark.parametrize("severity,level", [("Moderate", "WARNING"), ("Extreme", "WARNING"),
                                            ("Unknown", "WARNING"), ("Minor", "ADVISORY")])
def test_official_alert_sets_level_whatever_the_model_says(severity, level):
    r = run(anacim=report("STALE", alert("sea", severity=severity)))
    assert (r["alert_level"], r["alignment"], r["anacim_only"]) == (level, "CONFLICT", ["sea"])
    assert r["hazards"][0]["official"]


def test_no_conflict_claimed_when_model_had_no_waves():
    r = run(anacim=report("CHECKED", alert("sea")), m=None)
    assert r["anacim_only"] == [] and r["alignment"] != "CONFLICT"


def test_agreement():
    r = run(anacim=report("CHECKED", alert("sea")), m=waves(3.0))
    assert (r["alert_level"], r["alignment"]) == ("WARNING", "HIGH")


@pytest.mark.parametrize("height,level", [(1.94, "NONE"), (1.96, "ADVISORY"), (2.0, "ADVISORY"), (2.44, "ADVISORY"), (2.46, "WARNING"), (2.5, "WARNING")])
def test_wave_thresholds(height, level):
    assert run(m=waves(height))["alert_level"] == level


@pytest.mark.parametrize("over,kind,level", [
    ({"wind_kt": 22.0}, "wind", "ADVISORY"), ({"gust_kt": 34.0}, "wind", "WARNING"), ({"code": 95.0}, "storm", "ADVISORY"),
    ({"rain_mm": 3.0}, "rain", "ADVISORY"), ({"visibility_m": 900.0}, "fog", "ADVISORY"), ({"temp_c": 42.0}, "heat", "ADVISORY")])
def test_model_thresholds(over, kind, level):
    r = run(TOUBA, f=hours(**over), o=None)
    assert [(h["type"], h["level"], h["official"]) for h in r["hazards"]] == [(kind, level, False)]
    assert r["alignment"] == "MODERATE"


def test_observed_storm_and_dust():
    r = run(o=obs(weather="+TSRA SQ"))
    assert (r["alert_level"], r["hazards"][0]["type"]) == ("WARNING", "storm")
    assert run(o=obs(visibility_km=0.8, weather="DU"))["hazards"][0]["type"] == "dust"
    assert run(o=obs(km=120, weather="TSRA"))["hazards"] == []  # too far to speak for this place


def test_metar_weight():
    assert [metar_weight(k) for k in (0, 30, 40, 50, 200)] == [1, 1, 0.5, 0, 0]


def test_metar_calibrates_by_distance():
    def temp(km):
        return run(o=obs(km=km, temp_c=30.0))["current"]
    assert (temp(5)["temp_c"], temp(5)["basis"]) == (30, "METAR")
    assert (temp(40)["temp_c"], temp(40)["basis"]) == (27.5, "blend")
    assert (temp(120)["temp_c"], temp(120)["basis"]) == (25, "model")
    assert run(o=obs(temp_c=30.0))["gaps"][0]["what"] == "temp_c"


def test_danger_start_is_given_not_only_the_peak():
    rows = waves()
    for i, row in enumerate(rows):
        row["wave_m"] = 1.8 + 0.05 * i
    hazard = run(m=rows)["hazards"][0]
    assert (hazard["starts"], hazard["at"]) == ("2026-12-24T01:00Z", "2026-12-24T11:00Z")


def test_window_is_the_next_24_hours_only():
    rows = hours()
    rows[30]["temp_c"] = 50.0
    assert run(f=rows)["next_24h"]["temp_max_c"] == 25
