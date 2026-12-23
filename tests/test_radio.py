"""Scripts read on air. Uses ANACIM's real bulletins, with flags repainted."""
from datetime import datetime, timedelta, timezone

import pytest
import test_bulletins as real
from helpers import hours, obs, waves
from senegal_weather import bulletins, radio
from senegal_weather.fuse import fuse
from senegal_weather.places import from_name

NOW = real.NOW


def now_rows(rows):
    shift = NOW.replace(minute=0) - rows[0]["time"]
    return [{**r, "time": r["time"] + shift} for r in rows]


def result(monkeypatch, town="Kayar", forecast=True, wave=1.2, now=NOW, rows=None, **over):
    official = bulletins.official(from_name(town), now, real.site(monkeypatch, **over))
    return fuse(from_name(town), now, official, obs(time=NOW), (rows or now_rows(hours())) if forecast else None,
                now_rows(waves(wave)) if wave else None)


def say(results, now=NOW):
    return radio.write("Grande Côte", results, now)


def test_quiet_day(monkeypatch):
    s = say([result(monkeypatch), result(monkeypatch, "Saint-Louis", wave=1.7)])
    assert s.ready and s.level == "NONE"
    assert "pas de vigilance particulière" in s.text and "1 mètre 70 à Saint-Louis" in s.text
    assert "danger" not in s.text.lower()


@pytest.mark.parametrize("kind,words", [("sea", "risque très élevé pour la houle"), ("wind", "risque très élevé pour le vent"),
                                        ("fog", "risque très élevé pour la visibilité"),
                                        ("other", "risque très élevé de phénomènes météo dangereux")])
def test_red_flag_is_said_first_and_repeated(monkeypatch, kind, words):
    s = say([result(monkeypatch, fishing=real.recolour("Grande Cote", kind, "red"))])
    assert s.sentences[2] == "Attention, danger." and words in s.sentences[3]
    assert s.text.count(words) == 2 and "pas de vigilance" not in s.text


def test_danger_is_said_even_when_everything_else_failed(monkeypatch):
    r = result(monkeypatch, forecast=False, wave=None, daily="timeout", feed="timeout", notice="timeout",
               fishing=real.recolour("Grande Cote", "sea", "red"))
    s = say([r])
    assert s.ready and "risque très élevé pour la houle" in s.text
    assert "n'ont pas pu être confirmés" in s.text and "ne veut pas dire que la mer est calme" in s.text


def test_nothing_to_broadcast_when_unconfirmed(monkeypatch):
    s = say([result(monkeypatch), result(monkeypatch, "Saint-Louis", fishing="timeout")])
    assert not s.ready and "ANACIM" in s.problem


def test_nothing_to_broadcast_without_any_forecast(monkeypatch):
    s = say([result(monkeypatch, "Touba", forecast=False, wave=None)])
    assert not s.ready and "prévision" in s.problem


def test_automatic_warning_is_not_called_official(monkeypatch):
    s = say([result(monkeypatch, wave=2.6)])
    i = s.sentences.index("Nos données automatiques, qui ne sont pas un avis officiel, indiquent ceci.")
    assert s.sentences[i + 1].startswith("Vagues jusqu'à 2 mètres 60") and s.level == "WARNING"


def test_message_says_twice_when_to_stop_using_it(monkeypatch):
    s = say([result(monkeypatch)])
    assert s.until == NOW + timedelta(hours=3) and s.text.count("Ne plus le diffuser après 20 heures") == 2


def test_message_never_outlives_the_official_bulletin(monkeypatch):
    late = datetime(2026, 12, 24, 11, 10, tzinfo=timezone.utc)
    assert say([result(monkeypatch, now=late)], late).until == datetime(2026, 12, 24, 12, tzinfo=timezone.utc)


def test_notice_in_capitals_is_not_spelled_out(monkeypatch):
    during = datetime(2026, 12, 14, 20, tzinfo=timezone.utc)
    s = say([result(monkeypatch, now=during, forecast=False)], during)
    line = next(x for x in s.sentences if "a publié ceci" in x)
    assert not any(w.isupper() and len(w) > 2 and w != "L'ANACIM" for w in line.replace(",", "").split()), line


@pytest.mark.parametrize("bad", ["km/h", "kt", " m.", "%", "°", "None", "nan"])
def test_every_word_can_be_read_aloud(monkeypatch, bad):
    rows = now_rows(hours(gust_kt=40.0, code=95.0, rain_mm=5.0, visibility_m=500.0, temp_c=43.0))
    for town in ("Kayar", "Touba"):
        s = say([result(monkeypatch, town, rows=rows, wave=3.0 if town == "Kayar" else None)])
        assert len(s.sentences) > 8 and bad not in s.text
