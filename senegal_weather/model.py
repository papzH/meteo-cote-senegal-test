"""Hourly forecasts from several centres, through Open-Meteo (free for non-commercial use, no key). Times UTC.

Google's WeatherNext 3 is the main forecast. Five national centres check it and give what it lacks:
gusts, visibility and thunderstorms. Three wave models cover the sea."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .metar import number
from .net import SourceError, get, get_json
from .places import Place, haversine_km

GOOGLE_URL = "https://ensemble-api.open-meteo.com/v1/ensemble"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"
GOOGLE = "google_weathernext3_ensemble_mean"
CENTRES = {"ecmwf_ifs": "ECMWF (Europe)", "meteofrance_arpege_world": "Météo-France", "dwd_icon_global_native": "DWD (Allemagne)",
           "ncep_gfs_global": "NOAA (États-Unis)", "ukmo_global_deterministic_10km": "Met Office (Royaume-Uni)"}
WAVE_CENTRES = {"meteofrance_wave": "Météo-France", "ecmwf_wam": "ECMWF (Europe)", "ncep_gfswave016": "NOAA (États-Unis)"}
NAMES = {GOOGLE: "Google WeatherNext 3", **CENTRES, **WAVE_CENTRES}

GOOGLE_VARS = {
    "temperature_2m": "temp_c", "precipitation": "rain_mm", "wind_speed_10m": "wind_kt", "wind_direction_10m": "wind_dir",
    "wind_speed_10m_p90": "wind_high",
}
FORECAST_VARS = {
    "temperature_2m": "temp_c", "precipitation": "rain_mm", "precipitation_probability": "rain_prob",
    "wind_speed_10m": "wind_kt", "wind_gusts_10m": "gust_kt", "wind_direction_10m": "wind_dir",
    "visibility": "visibility_m", "weather_code": "code",
}
MARINE_VARS = {"wave_height": "wave_m", "wave_period": "period_s", "wave_direction": "wave_dir"}
UNITS = {"wind_speed_10m": "kn", "wind_gusts_10m": "kn", "temperature_2m": "°C", "wave_height": "m", "precipitation": "mm"}
MAX_SEA_CELL_KM = 40
DAYS = 4  # enough for 72 hours from any time of day


def _hours(payload, names: dict[str, str], suffix: str = "") -> list[dict]:
    hourly = payload.get("hourly") if isinstance(payload, dict) else None
    if not isinstance(hourly, dict) or not isinstance(hourly.get("time"), list):
        raise SourceError("unexpected answer from Open-Meteo")
    units = payload.get("hourly_units") or {}
    for name, unit in UNITS.items():
        found = units.get(name + suffix, unit)
        if name in names and found not in (unit, "undefined"):  # "undefined": this model has no such value
            raise SourceError(f"unexpected unit for {name}: {found}")
    rows = []
    for i, stamp in enumerate(hourly["time"]):
        row = {"time": datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)}
        for name, key in names.items():
            series = hourly.get(name + suffix) or []
            row[key] = number(series[i]) if i < len(series) else None
        rows.append(row)
    return rows


def _has(rows, *keys) -> bool:
    return any(r[k] is not None for r in rows for k in keys)


def parse_google(payload) -> list[dict]:
    rows = _hours(payload, GOOGLE_VARS)
    if not _has(rows, "temp_c", "wind_kt"):
        raise SourceError("WeatherNext 3 forecast contains no values")
    return rows


def parse_centres(payload, centres=CENTRES, names=FORECAST_VARS, needed=("temp_c", "wind_kt")) -> dict[str, list[dict]]:
    """One list of hours per model. A model without values is left out."""
    found = {m: _hours(payload, names, f"_{m}") for m in centres}
    found = {m: rows for m, rows in found.items() if _has(rows, *needed)}
    if not found:
        raise SourceError("forecast contains no values")
    return found


def parse_marine(payload, place: Place) -> dict[str, list[dict]]:
    try:
        found = parse_centres(payload, WAVE_CENTRES, MARINE_VARS, ("wave_m",))
    except SourceError as exc:
        raise SourceError("no wave data at this point") if "no values" in str(exc) else exc
    lat, lon = number(payload.get("latitude")), number(payload.get("longitude"))
    if lat is not None and lon is not None and haversine_km(place.lat, place.lon, lat, lon) > MAX_SEA_CELL_KM:
        raise SourceError("nearest wave data is too far away")
    return found


def window(rows: list[dict], now: datetime, hours: int = 24) -> list[dict]:
    start = now.replace(minute=0, second=0, microsecond=0)
    return [r for r in rows if start <= r["time"] < start + timedelta(hours=hours)]


def _query(place, variables, models, **more) -> dict:
    return {"latitude": place.lat, "longitude": place.lon, "hourly": ",".join(variables), "models": ",".join(models),
            "timezone": "GMT", "forecast_days": DAYS, **more}


def fetch_google(place, getter=get) -> list[dict]:
    return parse_google(get_json(GOOGLE_URL, _query(place, GOOGLE_VARS, [GOOGLE], wind_speed_unit="kn"), getter))


def fetch_centres(place, getter=get) -> dict[str, list[dict]]:
    return parse_centres(get_json(FORECAST_URL, _query(place, FORECAST_VARS, CENTRES, wind_speed_unit="kn"), getter))


def fetch_marine(place: Place, getter=get) -> dict[str, list[dict]]:
    return parse_marine(get_json(MARINE_URL, _query(place, MARINE_VARS, WAVE_CENTRES, cell_selection="sea"), getter), place)
