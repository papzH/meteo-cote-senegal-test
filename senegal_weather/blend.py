"""Several forecasts into one, hour by hour. Each hour keeps every model's own values under "by"."""
from __future__ import annotations

from datetime import timedelta
from statistics import median, median_high, median_low
from types import SimpleNamespace

from .fuse import STORM_CODES, metar_weight
from .model import GOOGLE, fetch_centres, fetch_google
from .places import STATIONS

NUDGE_HOURS = 6
MAX_TEMP_FIX, MAX_WIND_FIX = 5.0, 10.0


def _by_time(models: dict[str, list[dict]]) -> dict:
    out = {}
    for model, rows in models.items():
        for row in rows:
            out.setdefault(row["time"], {})[model] = {k: v for k, v in row.items() if k != "time"}
    return dict(sorted(out.items()))


def _values(by, key) -> list[float]:
    return [v[key] for v in by.values() if v.get(key) is not None]


def _code(by):
    codes = _values(by, "code")
    if sum(c in STORM_CODES for c in codes) >= 2:
        return 95.0
    return median_low(codes) if codes else None


def weather(google: list[dict] | None, centres: dict[str, list[dict]] | None) -> list[dict]:
    """WeatherNext 3 gives temperature, wind and rain; the middle value of the centres gives the rest, and stands in
    for WeatherNext 3 where it is missing."""
    out = []
    for time, by in _by_time({**({GOOGLE: google} if google else {}), **(centres or {})}).items():
        main = by.get(GOOGLE, {})
        row = {"time": time, "by": by}
        for key in ("temp_c", "wind_kt", "rain_mm"):
            values = _values(by, key)
            row[key] = main[key] if main.get(key) is not None else median(values) if values else None
        for key in ("gust_kt", "visibility_m", "rain_prob"):
            values = _values(by, key)
            row[key] = median(values) if values else None
        if row["gust_kt"] is not None and row["wind_kt"] is not None:
            row["gust_kt"] = max(row["gust_kt"], row["wind_kt"])
        directions = _values(by, "wind_dir")  # Google's first, else the first centre that has one
        row["wind_dir"] = directions[0] if directions else None
        row["code"] = _code(by)
        out.append(row)
    return out


def sea(models: dict[str, list[dict]] | None) -> list[dict]:
    """The middle wave height; between two models, the higher one."""
    out = []
    for time, by in _by_time(models or {}).items():
        by = {m: {**v, "wave_m": None if v["wave_m"] is None else round(v["wave_m"], 1)} for m, v in by.items()}
        heights = _values(by, "wave_m")
        height = median_high(heights) if heights else None
        source = next((v for v in by.values() if height is not None and v["wave_m"] == height), {})
        out.append({"time": time, "by": by, "wave_m": height, "period_s": source.get("period_s"), "wave_dir": source.get("wave_dir")})
    return out


def at(rows: list[dict], key: str, time):
    """The value at an exact time, between two hours if needed."""
    hour = time.replace(minute=0, second=0, microsecond=0)
    values = {r["time"]: r.get(key) for r in rows if r["time"] in (hour, hour + timedelta(hours=1))}
    first, second = values.get(hour), values.get(hour + timedelta(hours=1))
    share = (time - hour) / timedelta(hours=1)
    if first is None or (second is None and share):
        return None
    return first + share * (second - first) if share else first


def station_forecast(icao: str, getter) -> list[dict]:
    """The forecast at the airport itself, to compare with what it measures."""
    _, lat, lon = STATIONS[icao]
    point = SimpleNamespace(lat=lat, lon=lon)
    found = []
    for fetch in (fetch_google, fetch_centres):
        try:
            found.append(fetch(point, getter))
        except Exception:  # without it there is simply no correction
            found.append(None)
    return weather(*found)


def nudge(rows: list[dict], obs, station_rows: list[dict]) -> list[dict]:
    """Correct the next hours by the error just measured at the nearest airport.

    The error is measured where the airport is, not at the place, so a hot inland airport does not heat the coast.
    It fades out over 6 hours and with distance. Wind is only ever corrected upwards: a calm airport must not hide wind
    at sea. "raw" keeps the values before the correction."""
    weight = metar_weight(obs.distance_km) if obs else 0
    if not weight:
        return rows
    errors = {}
    for key, limit in (("temp_c", MAX_TEMP_FIX), ("wind_kt", MAX_WIND_FIX)):
        seen, expected = getattr(obs, key), at(station_rows, key, obs.time)
        if seen is not None and expected is not None:
            errors[key] = max(-limit, min(limit, seen - expected))
    errors["wind_kt"] = max(0.0, errors.get("wind_kt", 0.0))
    out = []
    for row in rows:
        age = abs((row["time"] - obs.time) / timedelta(hours=1))
        share = weight * max(0.0, 1 - age / NUDGE_HOURS)
        fixed = {k: row[k] + share * e for k, e in errors.items() if row.get(k) is not None}
        if row.get("gust_kt") is not None and "wind_kt" in fixed:
            fixed["gust_kt"] = max(row["gust_kt"], fixed["wind_kt"])
        changed = {k: row[k] for k, v in fixed.items() if round(v, 1) != round(row[k], 1)}
        out.append({**row, **fixed, "raw": changed} if changed else row)
    return out
