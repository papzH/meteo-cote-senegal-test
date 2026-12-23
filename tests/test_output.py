import json

import forecast
import pytest
from helpers import NOW, alert, hours, obs, report, waves
from senegal_weather import llm, render
from senegal_weather.fuse import fuse
from senegal_weather.net import SourceError
from senegal_weather.places import from_coordinates, from_name

SL = from_name("Saint-Louis")


def text(lang="fr", **k):
    args = dict(anacim=report(), obs=obs(), forecast=hours(), marine=waves())
    r = fuse(SL, NOW, **{**args, **k})
    return render.to_text(r, lang, render.template_summary(r, lang if lang == "en" else "fr"))


@pytest.mark.parametrize("lang", ["fr", "en", "wo"])
def test_every_language_shows_the_official_warning_before_the_forecast(lang):
    out = text(lang, anacim=report("CHECKED", alert("sea", "wind")))
    marker, now = ("OFFICIAL ANACIM", "Now:") if lang == "en" else ("ALERTE OFFICIELLE ANACIM", "Maintenant :")
    assert out.index(marker) < out.index(now)
    assert out.count(marker) == 1  # one alert with two hazards is shown once


def test_stale_feed_is_said_plainly():
    out = text(anacim=report("STALE"))
    assert "NON CONFIRMÉES" in out and "AUCUNE ALERTE EN COURS" not in out


def test_not_confirmed_gives_its_reason():
    assert "Motif : prévision indisponible" in text(forecast=None)


def test_missing_waves_are_said_plainly():
    assert "Ne pas en déduire que la mer est calme" in text(marine=None)


def test_wolof_is_marked_as_draft_and_keeps_french():
    out = text("wo", marine=waves(3.0))
    assert "brouillon non vérifié" in out and "Maintenant :" in out


def test_everything_missing_still_renders():
    r = fuse(from_coordinates(16.0, -17.2), NOW, report("UNAVAILABLE"), None, None, None)
    for lang in ("fr", "en", "wo"):
        base = "en" if lang == "en" else "fr"
        assert render.to_text(r, lang, render.template_summary(r, base))
        json.dumps(render.to_json(r, base, render.template_summary(r, base), "template"))


FACTS = {"current_conditions": "24 °C, vent 12 nœuds.", "next_24h": "Maximum 31,5 °C.", "local_hazard_note": "Vagues 2,6 m."}


def ask(**over):
    return lambda *a: json.dumps({**{"current_conditions": "Il fait 24 °C avec 12 nœuds de vent.",
                                     "next_24h": "Jusqu'à 31.5 °C demain.", "local_hazard_note": "Vagues de 2,6 m."}, **over})


def test_good_llm_text_is_used():
    summary, writer = llm.summarize(FACTS, "fr", "gemma3:4b", ask())
    assert writer == "gemma3:4b" and summary["current_conditions"].startswith("Il fait")


@pytest.mark.parametrize("over", [
    {"next_24h": "Jusqu'à 35 °C."}, {"local_hazard_note": "Mer calme, 2,6 m."}, {"local_hazard_note": "Sans danger : 2,6 m."},
    {"local_hazard_note": "Sortie sûre, 2,6 m."}, {"local_hazard_note": ""}, {"local_hazard_note": "Quelques vagues."},
    {"next_24h": None}, {"next_24h": "31,5 " * 300}, {"local_hazard_note": "Vagues de 24 m."}])
def test_bad_llm_text_is_replaced(over):
    summary, writer = llm.summarize(FACTS, "fr", "gemma3:4b", ask(**over))
    assert summary == FACTS and "rejected" in writer


def test_llm_down_or_babbling():
    def down(*a):
        raise ConnectionRefusedError
    assert llm.summarize(FACTS, "fr", "m", down)[0] == FACTS
    assert llm.summarize(FACTS, "fr", "m", lambda *a: "Bonjour !")[0] == FACTS


@pytest.fixture
def offline(monkeypatch, tmp_path):
    def fail(*a, **k):
        raise SourceError("timeout")
    monkeypatch.setattr(forecast, "LOG", tmp_path / "data" / "log.jsonl")
    monkeypatch.setattr(forecast.bulletins, "official", lambda *a: report("UNAVAILABLE"))
    monkeypatch.setattr(forecast.metar, "fetch", fail)
    monkeypatch.setattr(forecast.model, "fetch_google", fail)
    monkeypatch.setattr(forecast.model, "fetch_centres", fail)
    monkeypatch.setattr(forecast.model, "fetch_marine", fail)
    return monkeypatch


def test_cli_with_every_source_down(offline, capsys):
    assert forecast.main(["16.0", "-17.2", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["alert_level"] == "UNKNOWN"
    assert {"weathernext", "centres", "waves", "observation"} <= set(data["errors"])
    assert len(forecast.LOG.read_text(encoding="utf-8").splitlines()) == 1


def test_cli_one_source_crashing_does_not_hide_a_warning(offline, capsys):
    offline.setattr(forecast.bulletins, "official", lambda *a: report("CHECKED", alert("sea")))
    offline.setattr(forecast.metar, "fetch", lambda *a: 1 / 0)
    assert forecast.main(["Saint-Louis"]) == 0
    assert "ALERTE OFFICIELLE ANACIM" in capsys.readouterr().out


def test_cli_bulletin_file(offline, capsys, tmp_path):
    file = tmp_path / "b.txt"
    file.write_text("Houle dangereuse sur la Grande Côte.", encoding="utf-8")
    assert forecast.main(["Saint-Louis", "--bulletin", str(file), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["alert_level"] == "WARNING"


def test_cli_errors(offline, capsys):
    assert forecast.main(["Atlantis"]) == 2
    assert forecast.main(["Dakar", "--bulletin", "/nope.txt"]) == 2
    for bad in ([], ["Dakar", "--jsno"]):
        with pytest.raises(SystemExit):
            forecast.main(bad)
