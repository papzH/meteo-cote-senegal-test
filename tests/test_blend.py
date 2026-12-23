"""Several models into one hourly forecast, corrected by the airport."""
import json
from datetime import timedelta
from html import unescape
from pathlib import Path

import forecast
import pytest
from helpers import NOW, hours, obs, report, waves
from senegal_weather import blend, model, radio, site, verify
from senegal_weather.fuse import fuse
from senegal_weather.net import SourceError
from senegal_weather.places import from_name

KAYAR = from_name("Kayar")
IFS, GFS, ICON = "ecmwf_ifs", "ncep_gfs_global", "dwd_icon_global_native"
G = {"gust_kt", "visibility_m", "code", "rain_prob"}  # not given by WeatherNext 3


def google(n=96, **over):
    return [{k: v for k, v in r.items() if k not in G} | {"wind_high": r["wind_kt"] + 5} for r in hours(n, **over)]


def centres(n=96, **winds):
    return {m: hours(n, **winds.get(m, {})) for m in (IFS, GFS, ICON)}


def run(g=None, c=None, sea=None, o=None, place=KAYAR):
    return fuse(place, NOW, report(), o or obs(km=200), blend.weather(g, c), blend.sea(sea or {"meteofrance_wave": waves(n=96)}))


def test_google_leads_and_the_centres_fill_its_gaps():
    r = run(google(wind_kt=14.0, temp_c=28.0), centres(ecmwf_ifs={"gust_kt": 20.0}, ncep_gfs_global={"gust_kt": 24.0}))
    first = r["hours"][0]
    assert (first["wind_kt"], first["temp_c"], first["gust_kt"]) == (14.0, 28.0, 20.0)
    assert r["google"] and r["alert_level"] == "NONE" and not r["missing"]


def test_without_google_the_middle_of_the_centres_stands_in():
    r = run(None, centres(ecmwf_ifs={"wind_kt": 8.0}, ncep_gfs_global={"wind_kt": 16.0}))
    assert r["hours"][0]["wind_kt"] == 10.0 and not r["google"] and r["alert_level"] == "NONE"
    html = unescape(site.place_page("Kayar", r))
    assert "Google WeatherNext 3 ne répond pas" in html.replace("\u00a0", " ")


def test_google_alone_is_not_enough_to_say_no_alert():
    r = run(google(), None)
    assert r["alert_level"] == "UNKNOWN" and "forecast" in r["missing"]  # no gusts, no storms


@pytest.mark.parametrize("gusts,level,alone", [
    ({}, "NONE", None), ({IFS: {"gust_kt": 36.0}}, "ADVISORY", True),
    ({IFS: {"gust_kt": 36.0}, GFS: {"gust_kt": 35.0}}, "WARNING", False)])
def test_one_model_in_danger_is_caution_two_are_an_alert(gusts, level, alone):
    r = run(google(), centres(**gusts))
    assert r["alert_level"] == level
    if gusts:
        h = r["hazards"][0]
        assert h["alone"] is alone and h["of"] == 3 and len(h["models"]) == len(gusts)
        script = radio.write("Grande Côte", [r], NOW).text
        assert "Rafales jusqu'à" in script and ("selon un seul modèle" in script) == alone


def test_two_models_above_google_raise_the_level_and_the_number_shown():
    r = run(google(wind_kt=15.0), centres(ecmwf_ifs={"wind_kt": 24.0}, ncep_gfs_global={"wind_kt": 23.0}))
    assert r["alert_level"] == "ADVISORY" and r["hazards"][0]["value"] == 23.0
    html = unescape(site.place_page("Kayar", r)).replace("\u00a0", " ")
    assert '<td class="j">43 <small>N</small></td>' in html and "2 modèles sur 4" in html
    assert "Les modèles ne sont pas d'accord sur 24 heures, vent : de 19 à 44 km/h" in html


def test_agreed_strong_wind_is_not_hidden_by_one_model_with_gusts():
    r = run(google(wind_kt=25.0), centres(ecmwf_ifs={"gust_kt": 40.0}))
    assert {(h["gusts"], h["alone"]) for h in r["hazards"]} == {(True, True), (False, False)}
    assert "Vent jusqu'à 46" in radio.write("x", [r], NOW).text


def test_waves_take_the_middle_and_never_the_lower_of_two():
    three = blend.sea({"a": waves(1.0), "b": waves(2.1), "c": waves(1.6)})
    assert three[0]["wave_m"] == 1.6 and blend.sea({"a": waves(1.0), "b": waves(1.8)})[0]["wave_m"] == 1.8
    r = run(google(), centres(), {"meteofrance_wave": waves(1.2, 96), "ecmwf_wam": waves(1.3, 96), "ncep_gfswave016": waves(2.6, 96)})
    assert r["alert_level"] == "ADVISORY" and r["hazards"][0]["alone"]
    html = unescape(site.place_page("Kayar", r)).replace("\u00a0", " ")
    assert '<td class="j">2,6</td>' in html and "Un seul modèle sur 3 : NOAA (États-Unis)" in html
    assert "Jaune aussi quand un seul modèle atteint le seuil rouge" in html


def test_one_model_is_enough_for_a_storm():
    r = run(google(), centres(ecmwf_ifs={"code": 95.0}))
    assert r["alert_level"] == "ADVISORY" and r["hazards"][0]["type"] == "storm" and r["hours"][0]["storm"]


def test_danger_after_24_hours_is_visible_but_not_an_alert_yet():
    sea = waves(n=96)
    sea[40]["wave_m"] = 2.8
    r = run(google(), centres(), {"meteofrance_wave": sea})
    html = site.place_page("Kayar", r)
    assert r["alert_level"] == "NONE" and "<details open><summary>Les 2 jours suivants" in html
    assert unescape(html).count('<td class="r">2,8</td>') == 1


def test_real_answers_from_start_to_finish():
    """Real WeatherNext 3 and wave answers for Kayar, 23 December 2026. The centres are filled in from them."""
    fixtures = Path(__file__).with_name("fixtures")
    google_answer, waves_answer = ((fixtures / f).read_bytes() for f in ("weathernext3_kayar.json", "waves_kayar.json"))
    h = json.loads(google_answer)["hourly"]
    extra = {"wind_gusts_10m": h["wind_speed_10m_p90"], "weather_code": [1] * 96, "visibility": [20000] * 96}
    others = {"hourly": {"time": h["time"], **{f"{k}_{m}": v for m in model.CENTRES for k, v in {**h, **extra}.items() if k != "time"}}}
    answers = {model.GOOGLE_URL: google_answer, model.MARINE_URL: waves_answer, model.FORECAST_URL: json.dumps(others).encode()}

    def getter(url, params=None, *a):
        if url in answers:
            return answers[url]
        raise SourceError("offline")
    r = forecast.gather(KAYAR, NOW, getter=getter)
    assert set(r["errors"]) == {"observation"} and set(r["missing"]) == {"anacim", "observation"}
    assert len(r["hours"]) == 72 and all(None not in (x["wind_kt"], x["gust_kt"], x["wave_m"], x["temp_c"]) for x in r["hours"])
    at_20 = next(x for x in r["hours"] if x["time"].hour == 20)
    assert (at_20["wind_kt"], at_20["temp_c"], at_20["wave_m"]) == (8.2, 21.9, 1.5)
    assert r["google"] and len(r["models"]) == 9 and r["alert_level"] == "UNKNOWN"  # ANACIM did not answer


# --- correction by the airport

def test_airport_error_is_added_and_fades_out():
    rows = blend.nudge(blend.weather(google(temp_c=25.0), centres()), obs(temp_c=28.0), blend.weather(google(temp_c=25.0), centres()))
    assert 27.5 < rows[0]["temp_c"] <= 28.0 and 25 < rows[3]["temp_c"] < rows[1]["temp_c"] and rows[7]["temp_c"] == 25.0
    assert rows[0]["raw"]["temp_c"] == 25.0 and "raw" not in rows[7]


def test_the_error_is_measured_at_the_airport_not_at_the_place():
    coast, airport = blend.weather(google(temp_c=24.0), centres()), blend.weather(google(temp_c=33.0), centres())
    assert blend.nudge(coast, obs(temp_c=33.0), airport)[0]["temp_c"] == 24.0


def test_calm_airport_never_lowers_the_wind():
    rows = blend.weather(google(wind_kt=20.0), centres())
    assert blend.nudge(rows, obs(wind_kt=2.0), rows)[0]["wind_kt"] == 20.0
    up = blend.nudge(rows, obs(wind_kt=60.0), rows)[0]
    assert 28 < up["wind_kt"] <= 30.0 <= up["gust_kt"] + 2  # at most 10 knots, and gusts are never below the wind
    assert up["gust_kt"] >= up["wind_kt"]


def test_far_airport_changes_nothing():
    rows = blend.weather(google(), centres())
    assert blend.nudge(rows, obs(km=60, temp_c=40.0), rows) is rows and blend.nudge(rows, None, []) is rows


def test_disagreement_with_the_airport_is_still_reported_after_the_correction():
    rows = blend.weather(google(temp_c=25.0), centres())
    r = fuse(KAYAR, NOW, report(), obs(temp_c=30.0), blend.nudge(rows, obs(temp_c=30.0), rows), blend.sea({"ecmwf_wam": waves()}))
    assert r["gaps"] == [{"what": "temp_c", "metar": 30.0, "model": 25.0}] and r["corrected"]


@pytest.mark.parametrize("km,said", [(28, True), (5, False), (80, False)])
def test_far_inland_airport_is_not_taken_for_the_place(km, said):
    r = run(google(temp_c=21.0), centres(), o=obs(km=km, temp_c=27.0))
    html = unescape(site.place_page("Kayar", r)).replace("\u00a0", " ")
    assert ("À Kayar même, estimation : 21 °C, vent 19 km/h." in html) == said


def test_station_forecast_survives_every_failure():
    assert blend.station_forecast("GOSS", lambda *a: 1 / 0) == []


# --- keeping score

def test_scores_compare_the_forecast_made_a_day_before(tmp_path):
    path = tmp_path / "s.json"
    rows = blend.weather(google(wind_kt=12.0), centres(ecmwf_ifs={"wind_kt": 17.0}))
    state = verify.update(verify.load(path), NOW, {}, {"GOSS": rows})
    verify.save(path, state)
    later = NOW + timedelta(hours=24)
    seen = obs(time=later.replace(minute=0), wind_kt=14.0)
    state = verify.update(verify.load(path), later, {"GOSS": seen}, {})
    assert state["scores"][model.GOOGLE]["wind_kt"] == [1, 2.0] and state["scores"][IFS]["wind_kt"] == [1, 3.0]
    state = verify.update(state, later, {"GOSS": seen}, {})
    assert state["scores"][IFS]["wind_kt"][0] == 1  # one report counts once
    assert site.score_text(state) == ""  # too few to mean anything
    for s in state["scores"].values():
        s["wind_kt"], s["temp_c"] = [60, 120.0], [60, 72.0]
    assert "Google WeatherNext 3</th><td>4</td><td>1,2</td>" in site.score_text(state)


def test_damaged_scores_start_again(tmp_path):
    (tmp_path / "s.json").write_text('{"pending": 3}')
    assert verify.load(tmp_path / "s.json") == {"pending": {}, "scores": {}, "since": None}


def test_old_expectations_are_dropped():
    rows = blend.weather(google(), centres())
    state = verify.update({"pending": {}, "scores": {}, "since": None}, NOW, {}, {"GOSS": rows})
    assert verify.update(state, NOW + timedelta(hours=30), {}, {})["pending"] == {}
