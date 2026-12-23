"""Live airport observations from aviationweather.gov."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from .net import get, get_json
from .places import STATIONS, Place, stations_by_distance

URL = "https://aviationweather.gov/api/data/metar"
MAX_AGE = timedelta(hours=2)
MAX_KM = 250


@dataclass
class Observation:
    icao: str
    station: str
    distance_km: float
    time: datetime
    temp_c: float | None
    wind_kt: float | None
    gust_kt: float | None
    wind_dir: float | None  # None when variable or missing
    visibility_km: float | None  # 10 means "10 km or more"
    weather: str
    raw: str


def number(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def _visibility_km(record) -> float | None:
    raw = record.get("rawOb") or ""
    if "CAVOK" in raw:
        return 10.0
    metres = re.search(r"(?:KT|MPS)(?: \d{3}V\d{3})? (\d{4})(?:NDV)?(?= )", raw + " ")
    if metres:  # the report itself is in metres; prefer it to the converted value
        return 10.0 if metres[1] == "9999" else int(metres[1]) / 1000
    value = record.get("visib")
    miles = number(str(value).rstrip("+")) if value is not None else None
    if miles is None:
        return None
    return 10.0 if str(value).endswith("+") else round(min(miles * 1.609344, 10.0), 1)


def pick_observation(records, place: Place, now: datetime) -> Observation | None:
    """Nearest station with a report from the last 2 hours."""
    latest = {}
    for record in records or []:
        icao, stamp = record.get("icaoId"), number(record.get("obsTime"))
        if icao not in STATIONS or stamp is None:
            continue
        time = datetime.fromtimestamp(stamp, timezone.utc)
        if not -timedelta(minutes=10) <= now - time <= MAX_AGE:
            continue
        if icao not in latest or time > latest[icao][0]:
            latest[icao] = (time, record)
    for icao, km in stations_by_distance(place):
        if km > MAX_KM:
            break
        if icao in latest:
            time, r = latest[icao]
            return Observation(icao, STATIONS[icao][0], round(km, 1), time, number(r.get("temp")),
                               number(r.get("wspd")), number(r.get("wgst")), number(r.get("wdir")),
                               _visibility_km(r), r.get("wxString") or "", r.get("rawOb") or "")
    return None


def fetch_stations(now: datetime, getter=get) -> dict[str, Observation]:
    """The latest report of every airport that sent one."""
    records = get_json(URL, {"ids": ",".join(STATIONS), "format": "json", "hours": 3}, getter)
    found = {}
    for icao, (name, lat, lon) in STATIONS.items():
        own = [r for r in records if r.get("icaoId") == icao] if isinstance(records, list) else []
        report = pick_observation(own, SimpleNamespace(lat=lat, lon=lon), now)
        if report:
            found[icao] = report
    return found


def fetch(place: Place, now: datetime, getter=get) -> Observation | None:
    records = get_json(URL, {"ids": ",".join(STATIONS), "format": "json", "hours": 3}, getter)
    return pick_observation(records if isinstance(records, list) else [], place, now)
