import pytest
from senegal_weather.places import PlaceError, from_coordinates, from_name, load_places, stations_by_distance


@pytest.mark.parametrize("query", ["Saint-Louis", "saint louis", "SAINT-LOUIS", "Ndar", "St-Louis"])
def test_name_ignores_case_accents_and_aliases(query):
    assert from_name(query).name == "Saint-Louis"


def test_unknown_name_suggests_and_never_guesses():
    with pytest.raises(PlaceError, match="Kaolack"):
        from_name("Kaolak")


@pytest.mark.parametrize("name,icao", [("Matam", "GOSM"), ("Kaolack", "GOOK"), ("Kédougou", "GOTK"),
                                       ("Kolda", "GODK"), ("Dakar", "GOOY"), ("Mbour", "GOBD")])
def test_nearest_station(name, icao):
    assert stations_by_distance(from_name(name))[0][0] == icao


def test_positive_longitude_is_read_as_west():
    place = from_coordinates(16.03, 16.5)
    assert place.lon == -16.5 and place.note


@pytest.mark.parametrize("lat,lon", [(48.8, 2.3), (14.7, -40), (float("nan"), -16), (-16.5, 14.7)])
def test_outside_area_rejected(lat, lon):
    with pytest.raises(PlaceError):
        from_coordinates(lat, lon)


@pytest.mark.parametrize("lat,lon,coast", [(16.0, -17.2, "Grande Côte"), (14.7, -17.8, "Dakar"),
                                           (14.2, -17.3, "Petite Côte"), (12.6, -17.3, "Casamance")])
def test_offshore(lat, lon, coast):
    place = from_coordinates(lat, lon)
    assert place.coast == coast
    assert place.offshore and place.marine and place.region is None


@pytest.mark.parametrize("name,marine", [("Saint-Louis", True), ("Dakar", True), ("Kayar", True), ("Joal", True),
                                         ("Cap Skirring", True), ("Kafountine", True), ("Djiffer", True),
                                         ("Touba", False), ("Matam", False), ("Tambacounda", False), ("Louga", False)])
def test_coastal_towns(name, marine):
    place = from_name(name)
    assert place.marine is marine and not place.offshore


def test_every_listed_town_resolves_and_is_on_land():
    for p in load_places():
        assert not from_name(p["name"]).offshore, p["name"]


@pytest.mark.parametrize("coast,names", [
    ("Grande Côte", ["Saint-Louis", "Lompoul", "Fass Boye", "Mboro", "Kayar"]),
    ("Dakar", ["Dakar", "Yoff", "Ngor", "Hann", "Rufisque", "Pikine"]),
    ("Petite Côte", ["Toubab Dialaw", "Popenguine", "Saly", "Mbour", "Joal", "Djiffer", "Missirah"]),
    ("Casamance", ["Kafountine", "Elinkine", "Cap Skirring"])])
def test_fishing_ports_are_on_the_right_coast(coast, names):
    assert {n: from_name(n).coast for n in names} == dict.fromkeys(names, coast)
