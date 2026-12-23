import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from html import unescape

import build_site
import pytest
import test_bulletins as real
from helpers import alert, hours, obs, report, sky_with, waves
from senegal_weather import clouds, radio, site
from senegal_weather.fuse import fuse
from senegal_weather.places import from_name
from test_radio import NOW, now_rows, result

URL = "https://example.org/"


def page(r, name="Kayar", **kw):
    return unescape(site.place_page(name, r, URL, **kw)).replace("\u00a0", " ")


def message(html):
    return urllib.parse.unquote(re.search(r'https://wa\.me/\?text=([^"]+)', html)[1])


def test_quiet_page(monkeypatch):
    html = page(result(monkeypatch))
    assert "Aucune alerte en cours" in html and html.count("</b>Vert</li>") == 4
    text = message(html)
    assert "Aucune alerte en cours" in text and "Établi mercredi 23 décembre à 17" in text
    assert "Ne plus utiliser après mercredi 20" in text and text.endswith(URL + "kayar.html")


def test_red_flag_page(monkeypatch):
    html = page(result(monkeypatch, fishing=real.recolour("Grande Cote", "sea", "red")))
    assert 'class="coque frais-seul WARNING"' in html and "Houle : risque très élevé (Grande Côte)" in html
    assert "Avis officiel de l'ANACIM" in html and message(html).startswith("⚠️ *Kayar : Alerte*")


def test_dakar_shows_the_worst_flag_of_its_two_coasts(monkeypatch):
    r = result(monkeypatch, "Dakar", fishing=real.recolour("Petite Cote", "wind", "yellow"))
    assert "Vent</b>Jaune" in page(r, "Dakar")


@pytest.mark.parametrize("over,words", [
    ({"fishing": "timeout"}, "Une alerte peut exister"), ({"wave": None}, "Cela ne veut pas dire que la mer est calme"),
    ({"forecast": False}, "Prévision du vent et des orages indisponible")])
def test_missing_data_is_never_no_alert(monkeypatch, over, words):
    html = page(result(monkeypatch, **over))
    assert "Situation non confirmée" in html and words in html
    assert "Aucune alerte en cours" not in html + message(html)


def test_link_preview_never_carries_the_level(monkeypatch):
    head = page(result(monkeypatch, fishing=real.recolour("Grande Cote", "sea", "red"))).split("</head>")[0]
    assert not any(w in head for w in ("Alerte", "alerte", "Prudence"))


def test_outside_text_cannot_inject_html():
    evil = alert("sea")
    evil.headline = evil.description = evil.instruction = evil.area = '<script>alert("x")</script>"><img src=x>'
    r = fuse(from_name("Kayar"), NOW, report("CHECKED", evil), obs(), now_rows(hours()), now_rows(waves()))
    script = radio.write("Grande Côte", [r], NOW)
    entry = {"script": script, "audio": "audio/x.mp3", "seconds": 40.0, "kb": 200}
    for html in (site.place_page("Kayar", r, URL), site.radio_page([entry], NOW, URL)):
        assert "<script>alert" not in html and "<img" not in html and "&lt;script&gt;" in html


@pytest.mark.parametrize("onset,expires", [(None, None), (None, NOW), (NOW, None), (NOW, NOW + timedelta(hours=9))])
def test_notice_with_missing_times(onset, expires):
    a = alert("sea")
    a.onset, a.expires = onset, expires
    r = fuse(from_name("Kayar"), NOW, report("CHECKED", a), obs(), now_rows(hours()), now_rows(waves()))
    assert "Alerte ANACIM" in page(r) and radio.write("x", [r], NOW).ready


def test_gusts_are_not_called_wind():
    r = fuse(from_name("Kayar"), NOW, report(), obs(), now_rows(hours(gust_kt=36.0)), now_rows(waves()))
    html = page(r)
    assert "Rafales : jusqu'à 67 km/h" in html and "Rafales : jusqu'à 67 km/h" in message(html)


@pytest.mark.parametrize("height,shown,style,level", [(1.94, "1,9", "", "NONE"), (1.96, "2", "j", "ADVISORY"),
                                                      (2.44, "2,4", "j", "ADVISORY"), (2.46, "2,5", "r", "WARNING")])
def test_colour_level_and_number_always_agree(height, shown, style, level):
    r = fuse(from_name("Kayar"), NOW, report(), obs(), now_rows(hours()), now_rows(waves(height)))
    cell = f'<td class="{style}">{shown}</td>' if style else f"<td>{shown}</td>"
    assert r["alert_level"] == level and cell in page(r)


def test_page_expires_with_the_official_bulletin(monkeypatch):
    late = datetime(2026, 12, 24, 11, 10, tzinfo=timezone.utc)
    noon = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
    html = page(result(monkeypatch, now=late))
    assert f'data-limite="{int(noon.timestamp())}"' in html and "Ne plus utiliser après jeudi 12" in message(html)


class Voice:
    def mp3(self, sentences):
        return b"mp3", 40.0


GROUPS = [("Grande Côte", ["Kayar", "Fass Boye"]), ("Intérieur", ["Touba"])]


@pytest.fixture
def built(monkeypatch, tmp_path):
    def fake(place, now, getter=None, sky=None):
        return fuse(place, now, report(), obs(), now_rows(hours()), now_rows(waves()) if place.marine else None,
                    sky=clouds.near(sky(), place) if sky else None)
    monkeypatch.setattr(build_site, "gather", fake)
    return lambda now=NOW, sky=None: build_site.build(tmp_path, now, None, URL, Voice(), GROUPS, sky=sky) and tmp_path


@pytest.mark.parametrize("sky", [None, sky_with(), sky_with((14.92, -16.9))])
def test_whole_site(built, sky):
    out = built(sky=sky)
    files = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    pages = {f for f in files if f.endswith(".html")}
    assert pages == {"index.html", "radio.html", "nuages.html", "kayar.html", "fass-boye.html", "touba.html"}
    for name in pages:  # every local link leads somewhere
        html = (out / name).read_text(encoding="utf-8")
        for link in re.findall(r'(?:href|src|data-audio)="([^":#]+)"', html):
            assert link in files, (name, link)


@pytest.mark.parametrize("test", [True, False])
def test_test_site_says_so_everywhere(built, monkeypatch, tmp_path, test):
    monkeypatch.setattr(radio, "write", lambda *a, real=radio.write: spoken.append(real(*a)) or spoken[-1])
    spoken = []
    build_site.build(tmp_path, NOW, None, URL, Voice(), GROUPS, **({} if test else {"test": False}))  # test is the default
    for file in tmp_path.glob("*.html"):
        html = unescape(file.read_text(encoding="utf-8"))
        assert ("Site de test. Ne l'utilisez pas" in html) == test
        assert ("<title>TEST. " in html) == ('content="noindex"' in html) == test
        links = [urllib.parse.unquote(x) for x in re.findall(r'https://wa\.me/\?text=([^"]+)', html)]
        assert all(("TEST" in x) == test for x in links) and (links or file.name in ("index.html", "nuages.html"))
        assert ("À diffuser avant" in html) == (not test and file.name == "radio.html")
        assert "Ne plus diffuser" not in html or not test
    assert len(spoken) == 2
    for s in spoken:
        assert (s.sentences[0] == s.sentences[-1] == radio.TEST) == test
    assert all(f.name.startswith("test-") == test for f in (tmp_path / "audio").iterdir())


def test_marks_can_only_be_removed_on_purpose(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(build_site.model, "prefetch", lambda *a: None)
    monkeypatch.setattr(build_site.clouds, "fetch", lambda now: 1 / 0)  # no picture: the pages are still built
    monkeypatch.setattr(build_site, "build", lambda *a, test, **k: seen.append(test) or {})
    for args in ([], ["--live"]):
        build_site.main(["--no-audio", "--out", str(tmp_path), *args])
    assert seen == [True, False]


def test_old_audio_stays_until_it_expires(built):
    out = built()
    assert len(list((out / "audio").iterdir())) == 2
    built(NOW + timedelta(hours=2))
    assert len(list((out / "audio").iterdir())) == 4
    built(NOW + timedelta(hours=4))
    assert len(list((out / "audio").iterdir())) == 4  # the first two are gone


def test_storm_cloud_on_every_message(built):
    out = built(sky=sky_with((14.92, -16.9)))  # 20 km east of Kayar
    read = lambda name: unescape((out / name).read_text(encoding="utf-8")).replace("\u00a0", " ")
    html = read("kayar.html")
    assert 'class="coque frais-seul ADVISORY"' in html
    assert re.search(r"Nuages d'orage vus par satellite, à \d+ km à l'est", html) and "Satellite GOES-19 de la NOAA" in html
    assert "Une ligne de grains peut avancer" in html and "Signal automatique, non officiel" in html
    assert re.search(r"- Nuages d'orage vus par satellite, à \d+ km à l'est, image de 16 h 54.* non officiel\)", message(html).replace("\u00a0", " "))
    assert "Nuages d'orage vus par satellite à 16 heures 54" in read("radio.html")
    seen = read("nuages.html")
    assert "Nuages d'orage près de" in seen and 'href="kayar.html"' in seen and "km, est" in seen


def test_no_storm_cloud_is_not_called_safe(built):
    out = built(sky=sky_with())
    html = unescape((out / "kayar.html").read_text(encoding="utf-8")).replace("\u00a0", " ")
    assert "aucun nuage d'orage vu à moins de 100 km. Un orage peut se former" in html
    seen = unescape((out / "nuages.html").read_text(encoding="utf-8")).lower()
    assert "un orage peut se former" in seen and "sans danger" not in seen.split("<footer>")[0] and "aucune alerte" not in seen.split("<footer>")[0]


def test_missing_picture_is_said(built):
    out = built()
    assert "Image satellite indisponible" in (out / "kayar.html").read_text(encoding="utf-8")
    seen = unescape((out / "nuages.html").read_text(encoding="utf-8"))
    assert "Image satellite indisponible" in seen and "Un orage peut exister" in seen and "<image" not in seen


def test_cloud_page_expires_two_hours_after_the_picture_and_old_pictures_go(built):
    from dataclasses import replace
    old = sky_with()
    out = built(sky=old)
    assert f'data-limite="{int((old.time + timedelta(hours=2)).timestamp())}"' in (out / "nuages.html").read_text(encoding="utf-8")
    later = timedelta(hours=4)
    built(NOW + later, sky=replace(old, time=old.time + later))
    assert [p.name for p in (out / "images").iterdir()] == [site.picture_name(replace(old, time=old.time + later))]


def test_one_broken_page_does_not_stop_the_others(built, monkeypatch, tmp_path):
    good = site.place_page
    monkeypatch.setattr(site, "place_page", lambda name, *a: 1 / 0 if name == "Kayar" else good(name, *a))
    with pytest.raises(build_site.BuildError, match="Kayar"):
        built()
    assert (tmp_path / "touba.html").exists() and (tmp_path / "radio.html").exists()
    assert not (tmp_path / "kayar.html").exists()


def test_broken_voice_still_gives_pages_and_text(built, monkeypatch, tmp_path):
    monkeypatch.setattr(Voice, "mp3", lambda *a: 1 / 0)
    out = built()
    html = (out / "radio.html").read_text(encoding="utf-8")
    assert "<audio" not in html and "Envoyer le texte sur WhatsApp" in html


def test_every_listed_place_exists_on_its_own_coast():
    for title, members in build_site.GROUPS:
        for name in members:
            assert from_name(name).marine == ("intérieur" not in title), name
