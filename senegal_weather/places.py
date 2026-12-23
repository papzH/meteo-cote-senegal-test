"""Where is the user asking about? Names, coordinates, coast and weather stations."""
from __future__ import annotations

import difflib
import json
import math
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

LAT_RANGE = (12.0, 17.0)
LON_RANGE = (-20.5, -11.2)
COASTAL_KM = 25
BANJUL_LAT = 13.46  # ANACIM splits Petite Côte and Casamance at Banjul

# ICAO: (name, lat, lon). Source: OurAirports (public domain).
STATIONS = {
    "GOBD": ("Dakar-Diass (AIBD)", 14.6709, -17.0728),
    "GOOY": ("Dakar-Yoff", 14.7423, -17.4792),
    "GOSS": ("Saint-Louis", 16.0498, -16.4610),
    "GOSP": ("Podor", 16.6782, -14.9650),
    "GOSM": ("Matam / Ouro Sogui", 15.5936, -13.3228),
    "GOOG": ("Linguère", 15.4021, -15.0806),
    "GOOK": ("Kaolack", 14.1469, -16.0513),
    "GOTB": ("Bakel", 14.8473, -12.4683),
    "GOTT": ("Tambacounda", 13.7368, -13.6531),
    "GOTK": ("Kédougou", 12.5723, -12.2203),
    "GODK": ("Kolda", 12.8986, -14.9683),
    "GOGG": ("Ziguinchor", 12.5556, -16.2833),
    "GOGS": ("Cap Skirring", 12.3953, -16.7480),
}

# Simplified shoreline, north to south. Good to a few km: enough for "is this coastal?".
COAST = [
    (16.35, -16.45), (16.03, -16.51), (15.80, -16.55), (15.45, -16.74), (15.15, -16.94),
    (14.92, -17.13), (14.77, -17.42), (14.77, -17.50), (14.74, -17.54), (14.65, -17.44),
    (14.71, -17.28), (14.60, -17.15), (14.55, -17.12), (14.41, -16.98), (14.16, -16.85),
    (14.02, -16.78), (13.90, -16.77), (13.70, -16.68), (13.46, -16.69), (13.07, -16.77),
    (12.93, -16.76), (12.57, -16.79), (12.38, -16.76), (12.30, -16.73),
]
_SEA = COAST + [(11.0, -16.75), (11.0, -30.0), (18.0, -30.0), (18.0, -16.1)]


class PlaceError(ValueError):
    """The requested place cannot be used. The message is shown to the user."""


@dataclass(frozen=True)
class Place:
    name: str
    lat: float
    lon: float
    region: str | None  # None when offshore
    coast: str | None  # stretch of coast, when coastal or offshore
    offshore: bool
    note: str = ""

    @property
    def marine(self) -> bool:
        return self.coast is not None


def norm(text: str) -> str:
    """Lower-case, no accents, punctuation to spaces: 'Thiès' -> 'thies'."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6371.0 * math.asin(math.sqrt(min(1.0, a)))


def segment_distance_km(lat, lon, a, b) -> float:
    """Distance from a point to segment a-b (flat-earth, fine at this scale)."""
    kx = 111.32 * math.cos(math.radians(lat))
    ax, ay = (a[1] - lon) * kx, (a[0] - lat) * 110.57
    bx, by = (b[1] - lon) * kx, (b[0] - lat) * 110.57
    dx, dy = bx - ax, by - ay
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length))
    return math.hypot(ax + t * dx, ay + t * dy)


def in_polygon(lat, lon, polygon) -> bool:
    inside = False
    for (y1, x1), (y2, x2) in zip(polygon, polygon[1:] + polygon[:1]):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def coast_distance_km(lat, lon) -> float:
    return min(segment_distance_km(lat, lon, a, b) for a, b in zip(COAST, COAST[1:]))


def _coast_name(lat, lon) -> str:
    if 14.62 <= lat <= 14.9 and lon <= -17.2:
        return "Dakar"  # the Cap-Vert peninsula, between the two coasts
    if lat >= 14.75:
        return "Grande Côte"
    if lat >= BANJUL_LAT:
        return "Petite Côte"
    return "Casamance"


def load_places() -> list[dict]:
    return json.loads(Path(__file__).with_name("places.json").read_text(encoding="utf-8"))


def _build(name, lat, lon, region, note="") -> Place:
    distance = coast_distance_km(lat, lon)
    offshore = in_polygon(lat, lon, _SEA) and distance > 3
    coast = _coast_name(lat, lon) if offshore or distance <= COASTAL_KM else None
    return Place(name, lat, lon, None if offshore else region, coast, offshore, note)


def from_name(query: str) -> Place:
    index = {}
    for p in load_places():
        for n in [p["name"], *p["aliases"]]:
            index.setdefault(norm(n), p)
    key = norm(query)
    if key in index:
        p = index[key]
        note = "Position approximative." if p.get("approx") else ""
        return _build(p["name"], p["lat"], p["lon"], p["region"], note)
    close = [index[k]["name"] for k in difflib.get_close_matches(key, index, n=3, cutoff=0.6)]
    hint = f" Vouliez-vous dire : {', '.join(dict.fromkeys(close))} ?" if close else ""
    raise PlaceError(f"Lieu inconnu : « {query} ».{hint} Vous pouvez aussi donner latitude et longitude.")


def from_coordinates(lat: float, lon: float) -> Place:
    if not (math.isfinite(lat) and math.isfinite(lon)):
        raise PlaceError("Coordonnées invalides.")
    note = ""
    if -LON_RANGE[1] <= lon <= -LON_RANGE[0]:  # "16.5" typed for 16.5 W
        lon, note = -lon, f"Longitude {lon} lue comme {lon}° Ouest."
    if not (LAT_RANGE[0] <= lat <= LAT_RANGE[1] and LON_RANGE[0] <= lon <= LON_RANGE[1]):
        raise PlaceError(f"{lat}, {lon} est hors de la zone couverte (Sénégal et ses eaux).")
    near = min(load_places(), key=lambda p: haversine_km(lat, lon, p["lat"], p["lon"]))
    km = haversine_km(lat, lon, near["lat"], near["lon"])
    if km < 3:
        return _build(near["name"], lat, lon, near["region"], note)
    place = _build("", lat, lon, near["region"], note)
    label = f"Point en mer à {km:.0f} km de {near['name']}" if place.offshore else f"{km:.0f} km de {near['name']}"
    return Place(label, lat, lon, place.region, place.coast, place.offshore, note)


def stations_by_distance(place: Place) -> list[tuple[str, float]]:
    pairs = [(icao, haversine_km(place.lat, place.lon, s[1], s[2])) for icao, s in STATIONS.items()]
    return sorted(pairs, key=lambda x: x[1])
