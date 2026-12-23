"""Uses real ANACIM alerts from the public CAP archive (signature blocks removed)."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from senegal_weather import anacim
from senegal_weather.net import SourceError
from senegal_weather.places import from_coordinates, from_name

FIX = Path(__file__).parent / "fixtures"


def cap(name):
    return anacim.parse_cap((FIX / f"cap_{name}.xml").read_bytes())


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


@pytest.mark.parametrize("name,types", [("heatwave", ["heat"]), ("poly_circle", ["heat"]), ("sea_actual", ["sea"]),
                                        ("mer", ["sea", "wind"]), ("update", ["wind"])])
def test_types_from_real_alerts(name, types):
    assert cap(name).types == types


def test_rain_alert_includes_storms():
    assert set(cap("rain_sept").types) == {"rain", "storm"}


def test_test_alerts_are_ignored():
    now = utc(2026, 1, 4, 12)
    place = from_name("Saint-Louis")
    assert anacim.select([cap("sea_test")], place, now) == ([], [])
    here, _ = anacim.select([cap("sea_actual")], place, now)
    assert here[0].match in ("area", "named in text")


def test_rain_alert_reaches_towns_named_only_in_its_text():
    now = utc(2026, 9, 24, 18)
    alert = cap("rain_sept")
    assert anacim.match(alert, from_name("Dakar")) == "area"
    for town in ("Matam", "Tambacounda", "Saint-Louis", "Kédougou"):
        here, _ = anacim.select([alert], from_name(town), now)
        assert here and here[0].match == "named in text", town


def test_expired_and_boundaries():
    alert, place = cap("sea_actual"), from_name("Dakar")
    assert anacim.select([alert], place, alert.expires - timedelta(minutes=1))[0]
    assert anacim.select([alert], place, alert.expires) == ([], [])


def test_sea_alert_offshore_yes_inland_no_other_coast_no():
    alert = cap("sea_actual")
    assert anacim.match(alert, from_coordinates(16.0, -17.5)) == "area"
    assert anacim.match(alert, from_name("Touba")) == ""
    assert anacim.match(alert, from_name("Cap Skirring")) == ""


def test_whole_country_alert():
    alert = cap("cold_all")
    for town in ("Kédougou", "Podor", "Dakar"):
        assert anacim.match(alert, from_name(town))


def test_update_and_cancel_replace_earlier_alerts():
    update, place, now = cap("update"), from_name("Dakar"), utc(2023, 4, 20)
    old = cap("update")
    old.identifier, old.msg_type, old.references = update.references[0], "Alert", []
    here, _ = anacim.select([old, update], place, now)
    assert here == [update]
    update.msg_type = "Cancel"
    assert anacim.select([old, update], place, now) == ([], [])


def test_a_test_message_cannot_cancel_a_real_alert():
    real = cap("sea_actual")
    fake = cap("sea_test")
    fake.msg_type, fake.references = "Cancel", [real.identifier]
    assert anacim.select([real, fake], from_name("Dakar"), utc(2026, 1, 4, 12))[0] == [real]


def feed(items="", date="Thu, 24 Sep 2026 16:54:58 +0000"):
    return f"<rss><channel><pubDate>{date}</pubDate>{items}</channel></rss>".encode()


ITEM = "<item><title>Houle</title><link>https://x/a.xml</link></item>"


def test_real_empty_feed_is_stale_months_later():
    data = (FIX / "rss_empty.xml").read_bytes()
    report = anacim.fetch(from_name("Dakar"), utc(2026, 12, 23), lambda url: data)
    assert report.status == "STALE" and report.updated == utc(2026, 9, 24, 16, 54, 58)


def test_feed_statuses():
    place, now = from_name("Dakar"), utc(2026, 1, 4, 12)
    good = (FIX / "cap_sea_actual.xml").read_bytes()
    date = "Sat, 03 Jan 2026 19:44:08 +0000"

    def getter(url):
        return feed(ITEM, date) if url == anacim.FEED_URL else good
    report = anacim.fetch(place, now, getter)
    assert report.status == "CHECKED" and len(report.alerts) == 1

    def broken_item(url):
        if url == anacim.FEED_URL:
            return feed(ITEM, date)
        raise SourceError("timeout")
    report = anacim.fetch(place, now, broken_item)
    assert report.status == "PARTIAL" and "Houle" in report.detail

    def down(url):
        raise SourceError("timeout")
    assert anacim.fetch(place, now, down).status == "UNAVAILABLE"


@pytest.mark.parametrize("data", [b"", b"<html><body>Login</body></html>", b"not xml",
                                  b'<!DOCTYPE x [<!ENTITY a "b">]><rss><channel/></rss>'])
def test_garbage_feed_is_unavailable(data):
    assert anacim.fetch(from_name("Dakar"), utc(2026, 1, 1), lambda url: data).status == "UNAVAILABLE"


NOW = utc(2026, 12, 23, 12)


def bulletin(text, town, age_h=1):
    return anacim.parse_bulletin(text, from_name(town), NOW, NOW - timedelta(hours=age_h))


@pytest.mark.parametrize("text", ["Pas de houle dangereuse ni de vents forts attendus.",
                                  "Aucun risque d'orages sur le pays.",
                                  "Houle de secteur Nord-ouest de 1,2 m. Vent faible à modéré. Pluies faibles.",
                                  "Temps ensoleillé."])
def test_quiet_bulletin_has_no_hazard(text):
    report = bulletin(text, "Dakar")
    assert report.alerts == [] and report.status == "CHECKED"


@pytest.mark.parametrize("text,kind", [("Houle dangereuse dépassant 2.5m sur la Grande Côte et Dakar", "sea"),
                                       ("Houle de secteur Nord atteignant 2,7 m.", "sea"),
                                       ("Passage d'une ligne de grains en soirée.", "storm"),
                                       ("De fortes pluies sont\nattendues sur Dakar.", "rain"),
                                       ("Vents forts dépassant 40 km/h", "wind"),
                                       ("Vague de chaleur sur l'ensemble du pays", "heat"),
                                       ("Pas de pluie mais houle dangereuse", "sea")])
def test_bulletin_hazards(text, kind):
    assert kind in bulletin(text, "Dakar").alerts[0].types


def test_bulletin_is_split_by_zone():
    text = "Casamance : houle dangereuse\nPodor : poussière en suspension\n"
    assert [a.types for a in bulletin(text, "Cap Skirring").alerts] == [["sea"]]
    podor = bulletin(text, "Podor")
    assert [a.types for a in podor.alerts] == [["dust"]] and len(podor.elsewhere) == 1


def test_old_bulletin_is_stale_and_empty_is_unavailable():
    assert bulletin("Temps calme", "Dakar", age_h=30).status == "STALE"
    assert bulletin("  \n", "Dakar").status == "UNAVAILABLE"


def test_bulletin_never_hides_feed_alerts():
    feed_report = anacim.AnacimReport("PARTIAL", [cap("sea_actual")])
    both = anacim.combine(feed_report, bulletin("Temps calme", "Dakar"))
    assert len(both.alerts) == 1 and both.status == "PARTIAL"
