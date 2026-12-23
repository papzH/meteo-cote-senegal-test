"""Hourly forecast and waves from Open-Meteo (free, no key). All times UTC."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .metar import number
from .net import SourceError, get, get_json
from .places import Place, haversine_km

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"
FORECAST_VARS = {
    "temperature_2m": "temp_c", "precipitation": "rain_mm", "precipitation_probability": "rain_prob",
    "wind_speed_10m": "wind_kt", "wind_gusts_10m": "gust_kt", "wind_direction_10m": "wind_dir",
    "visibility": "visibility_m", "weather_code": "code",
}
MARINE_VARS = {"wave_height": "wave_m", "wave_period": "period_s", "wave_direction": "wave_dir"}
UNITS = {"wind_speed_10m": "kn", "temperature_2m": "°C", "wave_height": "m"}
MAX_SEA_CELL_KM = 40


def _hours(payload, names: dict[str, str]) -> list[dict]:
    hourly = payload.get("hourly") if isinstance(payload, dict) else None
    if not isinstance(hourly, dict) or not isinstance(hourly.get("time"), list):
        raise SourceError("unexpected answer from Open-Meteo")
    units = payload.get("hourly_units") or {}
    for name, unit in UNITS.items():
        if name in names and units.get(name, unit) != unit:
            raise SourceError(f"unexpected unit for {name}: {units[name]}")
    rows = []
    for i, stamp in enumerate(hourly["time"]):
        row = {"time": datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)}
        for name, key in names.items():
            series = hourly.get(name) or []
            row[key] = number(series[i]) if i < len(series) else None
        rows.append(row)
    return rows


def parse_forecast(payload) -> list[dict]:
    rows = _hours(payload, FORECAST_VARS)
    if all(r["temp_c"] is None and r["wind_kt"] is None for r in rows):
        raise SourceError("forecast contains no values")
    return rows


def parse_marine(payload, place: Place) -> list[dict]:
    rows = _hours(payload, MARINE_VARS)
    if all(r["wave_m"] is None for r in rows):
        raise SourceError("no wave data at this point")
    lat, lon = number(payload.get("latitude")), number(payload.get("longitude"))
    if lat is not None and lon is not None and haversine_km(place.lat, place.lon, lat, lon) > MAX_SEA_CELL_KM:
        raise SourceError("nearest wave data is too far away")
    return rows


def window(rows: list[dict], now: datetime, hours: int = 24) -> list[dict]:
    start = now.replace(minute=0, second=0, microsecond=0)
    return [r for r in rows if start <= r["time"] < start + timedelta(hours=hours)]


def fetch_forecast(place: Place, getter=get) -> list[dict]:
    return parse_forecast(get_json(FORECAST_URL, {
        "latitude": place.lat, "longitude": place.lon, "hourly": ",".join(FORECAST_VARS),
        "wind_speed_unit": "kn", "timezone": "GMT", "forecast_days": 3}, getter))


def fetch_marine(place: Place, getter=get) -> list[dict]:
    return parse_marine(get_json(MARINE_URL, {
        "latitude": place.lat, "longitude": place.lon, "hourly": ",".join(MARINE_VARS),
        "timezone": "GMT", "forecast_days": 3, "cell_selection": "sea"}, getter), place)
