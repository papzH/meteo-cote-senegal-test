"""Uses ANACIM's real bulletins of 23 December 2026 and special notice no. 008."""
import copy
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from senegal_weather import bulletins as b
from senegal_weather.anacim import FEED_URL
from senegal_weather.net import SourceError
from senegal_weather.places import from_coordinates, from_name

FIX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 23, 17, tzinfo=timezone.utc)
LABELS = [*b.FLAG_COLUMNS.values(), *b.FLAG_ROWS]
FISHING = b.read_pdf((FIX / "peche.pdf").read_bytes(), LABELS)
DAILY = b.Page((FIX / "bulletin_24h.txt").read_text(encoding="utf-8"))
NOTICE = b.read_pdf((FIX / "avis.pdf").read_bytes())


def recolour(row, kind, colour):
    """Repaint one real flag: green pixels become yellow, red or white."""
    page = copy.deepcopy(FISHING)
    x = sum(page.labels[b.FLAG_COLUMNS[kind]][::2]) / 2
    top = page.labels[row][1]
    for y in range(int(top) - 10, int(top) + 85):
        for i in range((y * page.width + int(x) - 56) * 3, (y * page.width + int(x) + 56) * 3, 3):
            blue, green, red = page.pixels[i:i + 3]
            if green > red and green > blue:
                page.pixels[i:i + 3] = bytes({"red": (blue, red, green), "yellow": (blue, green, green),
                                              "none": (255, 255, 255)}[colour])
    return page


def test_real_bulletin_is_all_green():
    assert {c for row in b.flags(FISHING).values() for c in row.values()} == {"green"}
    doc, here, elsewhere = b.fishing(FISHING, from_name("Kayar"), NOW)
    assert (doc.state, here, elsewhere) == ("current", [], [])
    assert doc.valid_to == datetime(2026, 12, 24, 12, tzinfo=timezone.utc)


@pytest.mark.parametrize("row", b.FLAG_ROWS)
@pytest.mark.parametrize("kind", list(b.FLAG_COLUMNS))
@pytest.mark.parametrize("colour", ["red", "yellow"])
def test_every_single_flag_is_noticed(row, kind, colour):
    changed = [(r, k, c) for r, cols in b.flags(recolour(row, kind, colour)).items() for k, c in cols.items() if c != "green"]
    assert changed == [(row, kind, colour)]


def test_flag_applies_to_its_own_coast():
    page = recolour("Grande Cote", "sea", "red")
    for place in (from_name("Saint-Louis"), from_name("Kayar"), from_name("Dakar"), from_coordinates(15.5, -17.4)):
        here = b.fishing(page, place, NOW)[1]
        assert [(a.types, a.severity) for a in here] == [(["sea"], "Extreme")], place.name
    assert "Cap Timiris" in b.rows_for(from_name("Saint-Louis"))
    assert b.rows_for(from_coordinates(13.45, -17.0)) == ["Petite Cote", "Casamance"]
    for name in ("Mbour", "Cap Skirring"):
        _, here, elsewhere = b.fishing(page, from_name(name), NOW)
        assert here == [] and len(elsewhere) == 1


def test_unreadable_flag_is_reported_only_where_it_matters():
    page = recolour("Casamance", "sea", "none")
    assert b.fishing(page, from_name("Cap Skirring"), NOW)[0].state == "unreadable"
    assert b.fishing(page, from_name("Kayar"), NOW)[0].state == "current"


def test_changed_layout_is_refused():
    page = copy.deepcopy(FISHING)
    del page.labels["Petite Cote"]
    with pytest.raises(SourceError):
        b.fishing(page, from_name("Mbour"), NOW)


@pytest.mark.parametrize("now,state", [(datetime(2026, 12, 23, 11, 10), "current"), (datetime(2026, 12, 23, 9), "upcoming"),
                                       (datetime(2026, 12, 24, 11, 59), "current"), (datetime(2026, 12, 24, 12), "expired")])
def test_validity_limits(now, state):
    assert b.fishing(FISHING, from_name("Kayar"), now.replace(tzinfo=timezone.utc))[0].state == state


@pytest.mark.parametrize("text", ["", "valable du 45/12/26 au 46/12/26", "du 24/12/26 à 12h au 23/12/26 à 12h",
                                  "du 01/01/26 au 31/12/26"])
def test_bad_validity(text):
    with pytest.raises(SourceError):
        b.validity(text)


def test_daily_text_quiet_and_with_hazards():
    doc, here, elsewhere = b.daily(DAILY, from_name("Touba"), NOW)
    assert (doc.state, here, elsewhere) == ("current", [], [])

    def with_text(old, new):
        assert old in DAILY.text
        return b.Page(DAILY.text.replace(old, new))
    windy = with_text("avec une intensité faible à modérée", "avec une intensité modérée à assez forte")
    assert b.daily(windy, from_name("Touba"), NOW)[1][0].types == ["wind"]
    dusty = with_text("seront généralement bonnes sur tout le territoire", "seront réduites par la poussière au Nord (Podor, Matam)")
    assert b.daily(dusty, from_name("Podor"), NOW)[1][0].types == ["dust"]
    _, here, elsewhere = b.daily(dusty, from_name("Kolda"), NOW)
    assert here == [] and elsewhere[0].types == ["dust"]
    card = b.Page(DAILY.text + "\nLigne de grains\n")
    assert b.daily(card, from_name("Touba"), NOW)[1][0].severity == "Minor"


def test_notice():
    during = datetime(2026, 12, 14, 20, tzinfo=timezone.utc)
    doc, here, _ = b.notice(NOTICE, from_name("Louga"), during)
    assert doc.state == "current" and here[0].severity == "Minor" and set(here[0].types) == {"rain", "cold"}
    assert b.notice(NOTICE, from_name("Louga"), NOW)[0].state == "expired"
    serious = b.Page(NOTICE.text.replace("Fraicheur et pluie faible hors saison", "Houle dangereuse et vents forts"))
    alert = b.notice(serious, from_name("Kayar"), during)[1][0]
    assert alert.severity == "Unknown" and {"sea", "wind"} <= set(alert.types)


RSS = (FIX / "rss_empty.xml").read_bytes()


def site(monkeypatch, **over):
    """A fake anacim.sn. A page, or an error text, per file."""
    pages = {"fishing": FISHING, "daily": DAILY, "notice": NOTICE, "feed": RSS, **over}
    by_url = {b.BASE + f: n for n, f in b.FILES.items()} | {FEED_URL: "feed"}

    def getter(url):
        page = pages[by_url[url]]
        if isinstance(page, str):
            raise SourceError(page)
        return page
    monkeypatch.setattr(b, "read_pdf", lambda body, labels=(): body)
    return getter


@pytest.mark.parametrize("town,over,status", [
    ("Kayar", {}, "CHECKED"), ("Touba", {}, "CHECKED"),
    ("Kayar", {"notice": "HTTP 404: Not Found"}, "CHECKED"), ("Kayar", {"notice": "timeout"}, "PARTIAL"),
    ("Kayar", {"fishing": "timeout"}, "STALE"), ("Touba", {"fishing": "timeout"}, "CHECKED"),
    ("Kayar", {"daily": "timeout"}, "STALE"), ("Kayar", {"feed": "timeout"}, "CHECKED"),
    ("Kayar", {"fishing": b.Page("rien")}, "PARTIAL"),
    ("Kayar", dict.fromkeys(["fishing", "daily", "notice", "feed"], "timeout"), "UNAVAILABLE")])
def test_overall_status(monkeypatch, town, over, status):
    assert b.official(from_name(town), NOW, site(monkeypatch, **over)).status == status


def test_yesterdays_bulletins_do_not_confirm_today(monkeypatch):
    report = b.official(from_name("Kayar"), NOW + timedelta(days=1), site(monkeypatch))
    assert report.status == "STALE" and report.alerts == []


def test_red_flag_survives_other_failures(monkeypatch):
    getter = site(monkeypatch, fishing=recolour("Grande Cote", "sea", "red"), daily="timeout", feed="timeout", notice="timeout")
    assert b.official(from_name("Kayar"), NOW, getter).alerts[0].types == ["sea"]


def test_not_a_pdf():
    with pytest.raises(SourceError):
        b.read_pdf(b"<html>maintenance</html>")
