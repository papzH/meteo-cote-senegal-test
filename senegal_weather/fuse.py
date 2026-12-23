"""The decisions: alert level, current conditions, disagreements. No LLM here."""
from __future__ import annotations

from datetime import datetime, timedelta

from .anacim import AnacimReport
from .metar import Observation
from .model import window
from .places import Place

# Automatic thresholds over the next 24 h. Starting values, to be reviewed with ANACIM and the
# coast guard. 2.5 m and 40 km/h (22 kt) are the figures ANACIM quotes in its own bulletins.
WAVE_WARNING_M, WAVE_ADVISORY_M = 2.5, 2.0
WIND_ADVISORY_KT, GUST_WARNING_KT = 22, 34
RAIN_ADVISORY_MM, VISIBILITY_ADVISORY_KM, HEAT_ADVISORY_C = 50, 1.0, 42
MIN_HOURS = 18  # fewer valid hours than this out of 24 counts as missing data

ORDER = {"NONE": 0, "UNKNOWN": 0, "ADVISORY": 1, "WARNING": 2}
STORM_CODES = {95, 96, 99}


def metar_weight(km: float) -> float:
    """1 up to 30 km, 0 from 50 km, linear between."""
    return max(0.0, min(1.0, (50 - km) / 20))


def _peak(rows, key, pick=max):
    valid = [r for r in rows if r.get(key) is not None]
    if not valid:
        return None, None
    best = pick(valid, key=lambda r: r[key])
    return best[key], best["time"]


def _count(rows, key):
    return sum(r.get(key) is not None for r in rows)


def _iso(moment: datetime | None):
    return moment.strftime("%Y-%m-%dT%H:%MZ") if moment else None


def _hazard(kind, level, source, **facts):
    return {"type": kind, "level": level, "source": source, "official": source == "ANACIM", **facts}


def _official(report: AnacimReport):
    out = []
    for a in report.alerts:
        level = "ADVISORY" if a.severity == "Minor" else "WARNING"
        for kind in a.types:
            out.append(_hazard(kind, level, "ANACIM", headline=a.headline, area=a.area, severity=a.severity,
                               description=a.description, instruction=a.instruction, match=a.match,
                               onset=_iso(a.onset), expires=_iso(a.expires)))
    return out


def _outlook(rows):
    if not rows:
        return None
    keys = {"temp_max_c": ("temp_c", max), "temp_min_c": ("temp_c", min), "wind_max_kt": ("wind_kt", max),
            "gust_max_kt": ("gust_kt", max), "rain_prob_max": ("rain_prob", max)}
    out = {}
    for name, (key, pick) in keys.items():
        value, when = _peak(rows, key, pick)
        out[name] = None if value is None else round(value, 1)
        out[name + "_at"] = _iso(when)
    rain = [r["rain_mm"] for r in rows if r["rain_mm"] is not None]
    out["rain_mm"] = round(sum(rain), 1) if rain else None
    storms = [r["time"] for r in rows if r["code"] in STORM_CODES]
    out["storm_from"], out["storm_to"] = (_iso(storms[0]), _iso(storms[-1])) if storms else (None, None)
    low, when = _peak(rows, "visibility_m", min)
    out["visibility_min_km"] = None if low is None else round(min(low / 1000, 10), 1)
    out["visibility_min_km_at"] = _iso(when)
    return out


def _sea(rows):
    height, when = _peak(rows, "wave_m")
    if height is None:
        return None
    at_peak = next(r for r in rows if r["time"] == when)
    now_height = rows[0]["wave_m"]
    return {"wave_max_m": round(height, 1), "wave_max_at": _iso(when),
            "wave_now_m": None if now_height is None else round(now_height, 1),
            "period_s": None if at_peak["period_s"] is None else round(at_peak["period_s"]),
            "direction_deg": at_peak["wave_dir"]}


def _start(rows, key, limit):
    """When the threshold is first reached: more useful to a crew than the time of the peak."""
    return _iso(next((r["time"] for r in rows if r.get(key) is not None and r[key] >= limit), None))


def _automatic(outlook, sea, obs: Observation | None, rows, sea_rows):
    out = []
    if sea:
        h, when = sea["wave_max_m"], sea["wave_max_at"]
        if h >= WAVE_ADVISORY_M:
            out.append(_hazard("sea", "WARNING" if h >= WAVE_WARNING_M else "ADVISORY", "model",
                               value=sea["wave_max_m"], unit="m", at=when, starts=_start(
                                   sea_rows, "wave_m", WAVE_WARNING_M if h >= WAVE_WARNING_M else WAVE_ADVISORY_M)))
    if outlook:
        wind, gust = outlook["wind_max_kt"] or 0, outlook["gust_max_kt"] or 0
        if gust >= GUST_WARNING_KT:
            out.append(_hazard("wind", "WARNING", "model", value=gust, unit="kt", at=outlook["gust_max_kt_at"],
                               starts=_start(rows, "gust_kt", GUST_WARNING_KT)))
        elif wind >= WIND_ADVISORY_KT:
            out.append(_hazard("wind", "ADVISORY", "model", value=wind, unit="kt", at=outlook["wind_max_kt_at"],
                               starts=_start(rows, "wind_kt", WIND_ADVISORY_KT)))
        if outlook["storm_from"]:
            out.append(_hazard("storm", "ADVISORY", "model", value=None, unit="", at=outlook["storm_from"]))
        if (outlook["rain_mm"] or 0) >= RAIN_ADVISORY_MM:
            out.append(_hazard("rain", "ADVISORY", "model", value=outlook["rain_mm"], unit="mm", at=None))
        vis = outlook["visibility_min_km"]
        if vis is not None and vis < VISIBILITY_ADVISORY_KM:
            out.append(_hazard("fog", "ADVISORY", "model", value=vis, unit="km", at=outlook["visibility_min_km_at"]))
        if (outlook["temp_max_c"] or 0) >= HEAT_ADVISORY_C:
            out.append(_hazard("heat", "ADVISORY", "model", value=outlook["temp_max_c"], unit="°C",
                               at=outlook["temp_max_c_at"]))
    if obs and obs.distance_km <= 50:
        codes = obs.weather.split()
        seen = {"source": obs.icao, "at": _iso(obs.time)}
        if any("TS" in c or "SQ" in c or "FC" in c for c in codes):
            out.append(_hazard("storm", "WARNING", value=None, unit="", **seen))
        peak = max(obs.wind_kt or 0, obs.gust_kt or 0)
        if peak >= GUST_WARNING_KT:
            out.append(_hazard("wind", "WARNING", value=peak, unit="kt", **seen))
        elif (obs.wind_kt or 0) >= WIND_ADVISORY_KT:
            out.append(_hazard("wind", "ADVISORY", value=obs.wind_kt, unit="kt", **seen))
        if obs.visibility_km is not None and obs.visibility_km < VISIBILITY_ADVISORY_KM:
            dusty = any(k in c for c in codes for k in ("DU", "SA", "DS", "SS", "HZ"))
            out.append(_hazard("dust" if dusty else "fog", "ADVISORY", value=obs.visibility_km, unit="km", **seen))
    return out


def _current(rows, obs: Observation | None):
    hour0 = rows[0] if rows else None
    weight = metar_weight(obs.distance_km) if obs else 0.0
    basis = "none"
    if hour0:
        basis = "model"
    if weight:
        basis = "METAR" if weight == 1 or not hour0 else "blend"
    model = {}
    if hour0:
        vis = hour0["visibility_m"]
        model = {"temp_c": hour0["temp_c"], "wind_kt": hour0["wind_kt"],
                 "visibility_km": None if vis is None else min(vis / 1000, 10)}
    values, gaps = {}, []
    for key, limit in (("temp_c", 1.5), ("wind_kt", 5), ("visibility_km", 3)):
        m, o = model.get(key), getattr(obs, key) if obs else None
        if o is not None and m is not None and abs(o - m) > limit:
            gaps.append({"what": key, "metar": round(o, 1), "model": round(m, 1)})
        if o is None or not weight:
            value = m
        elif m is None:
            value = o
        else:
            value = weight * o + (1 - weight) * m
        values[key] = None if value is None else round(value, 1)
    use_obs_dir = obs and obs.wind_dir is not None and weight >= 0.5
    values["wind_dir"] = obs.wind_dir if use_obs_dir else (hour0 or {}).get("wind_dir")
    return {"basis": basis, **values}, gaps


def _blocks(rows, sea_rows, hours=3):
    """The next 24 h in 3-hour blocks, each showing its worst value so no peak is hidden."""
    merged = {}
    for r in [*rows, *sea_rows]:
        merged.setdefault(r["time"], {}).update(r)
    times = sorted(merged)
    out = []
    for i in range(0, len(times), hours):
        group = [merged[t] for t in times[i:i + hours]]
        out.append({"from": times[i], "to": times[min(i + hours, len(times)) - 1] + timedelta(hours=1),
                    **{k: _peak(group, k)[0] for k in ("wave_m", "wind_kt", "gust_kt")},
                    "storm": any(g.get("code") in STORM_CODES for g in group)})
    return out


def fuse(place: Place, now: datetime, anacim: AnacimReport, obs: Observation | None,
         forecast: list[dict] | None, marine: list[dict] | None, errors: dict[str, str] | None = None) -> dict:
    rows = window(forecast or [], now)
    # Rounded first, so that a height shown as 2.5 m is always treated as 2.5 m.
    sea_rows = [{**r, "wave_m": None if r["wave_m"] is None else round(r["wave_m"], 1)}
                for r in (window(marine or [], now) if place.marine else [])]
    outlook, sea = _outlook(rows), _sea(sea_rows)
    current, gaps = _current(rows, obs)

    missing = []
    if min((_count(rows, k) for k in ("temp_c", "wind_kt", "gust_kt", "rain_mm", "code")), default=0) < MIN_HOURS:
        missing.append("forecast")
    if place.marine and _count(sea_rows, "wave_m") < MIN_HOURS:
        missing.append("waves")
    if obs is None:
        missing.append("observation")
    if anacim.status != "CHECKED":
        missing.append("anacim")

    official, automatic = _official(anacim), _automatic(outlook, sea, obs, rows, sea_rows)
    hazards = sorted(official + automatic, key=lambda h: (-ORDER[h["level"]], not h["official"]))
    level = max((h["level"] for h in hazards), key=ORDER.get, default="NONE")
    if level == "NONE" and {"forecast", "waves", "anacim"} & set(missing):
        level = "UNKNOWN"

    # A disagreement is only claimed where the other side had the data to answer.
    said, seen = {h["type"] for h in official}, {h["type"] for h in automatic}
    checkable = set()
    if "forecast" not in missing:
        checkable |= {"wind", "storm", "rain", "heat"}
    if place.marine and "waves" not in missing:
        checkable.add("sea")
    anacim_only = sorted(said & checkable - seen)
    auto_only = sorted(seen - said) if anacim.status == "CHECKED" or said else []
    if anacim.status != "CHECKED" and not said:
        alignment = "NOT_ASSESSED"
    elif anacim_only:
        alignment = "CONFLICT"
    elif auto_only or gaps:
        alignment = "MODERATE"
    else:
        alignment = "HIGH"

    return {
        "place": place, "now": now, "alert_level": level, "hazards": hazards, "alignment": alignment,
        "anacim_only": anacim_only, "auto_only": auto_only, "gaps": gaps, "missing": missing,
        "current": current, "next_24h": outlook, "sea": sea, "blocks": _blocks(rows, sea_rows), "observation": obs, "anacim": anacim,
        "errors": errors or {},
    }
