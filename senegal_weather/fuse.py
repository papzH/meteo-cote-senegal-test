"""The decisions: alert level, current conditions, disagreements. No LLM here."""
from __future__ import annotations

from datetime import datetime

from .anacim import AnacimReport
from .metar import Observation
from .model import GOOGLE, window
from .places import Place

# Automatic thresholds over the next 24 h. Starting values, to be reviewed with ANACIM and the
# coast guard. 2.5 m and 40 km/h (22 kt) are the figures ANACIM quotes in its own bulletins.
WAVE_WARNING_M, WAVE_ADVISORY_M = 2.5, 2.0
WIND_ADVISORY_KT, GUST_WARNING_KT = 22, 34
RAIN_ADVISORY_MM, VISIBILITY_ADVISORY_KM, HEAT_ADVISORY_C = 50, 1.0, 42
AHEAD_HOURS = 72  # length of the hour-by-hour table; the alert level covers the next 24 hours
MIN_HOURS = 18  # fewer valid hours than this out of 24 counts as missing data

LIMITS = {"wave_m": (WAVE_WARNING_M, WAVE_ADVISORY_M), "gust_kt": (GUST_WARNING_KT, None),
          "wind_kt": (None, WIND_ADVISORY_KT), "temp_c": (None, HEAT_ADVISORY_C)}  # (danger, caution)
# Models further apart than this over the day are reported, not averaged away.
SPREAD = {"wave_m": 0.7, "wind_kt": 8, "rain_mm": 10}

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


def _agreed(rows, key):
    """Two views of each hour: the main value, raised if two models go higher; and the highest single model."""
    agreed, alone = [], []
    for r in rows:
        values = sorted((v[key] for v in r.get("by", {}).values() if v.get(key) is not None), reverse=True)
        main = [v for v in (r.get(key), *values[1:2]) if v is not None]
        agreed.append({"time": r["time"], key: max(main, default=None)})
        alone.append({"time": r["time"], key: max(values[:1] + main, default=None)})
    return agreed, alone


def _who(rows, reaches) -> dict:
    """Which models say so, out of how many that could."""
    asked, saying = [], []
    for r in rows:
        for model, values in r.get("by", {}).items():
            answer = reaches(values)
            if answer is not None and model not in asked:
                asked.append(model)
            if answer and model not in saying:
                saying.append(model)
    return {"models": saying, "of": len(asked)}


def _over(value, limit) -> bool:
    return value is not None and round(value, 1) >= limit  # rounded first, so that level and shown number agree


def _steps(rows, key):
    """The danger limits in order. Full level if the main forecast or two models reach the limit; one model alone at
    the danger limit gives ADVISORY. Each step: hours to look at, limit, level, only one model."""
    agreed, alone = _agreed(rows, key)
    danger, caution = LIMITS[key]
    steps = ((agreed, danger, "WARNING", False), (alone, danger, "ADVISORY", True), (agreed, caution, "ADVISORY", False))
    return [step for step in steps if step[1] is not None]


def _signal(kind, rows, key, unit, **facts):
    for view, limit, level, single in _steps(rows, key):
        reached = [r["time"] for r in view if _over(r[key], limit)]
        if reached:
            value, when = _peak(view, key)
            who = _who(rows, lambda v: None if v.get(key) is None else _over(v[key], limit))
            return _hazard(kind, level, "model", value=round(value, 1), unit=unit, at=_iso(when),
                           starts=_iso(reached[0]), alone=single, **who, **facts)
    return None


def _stormy(row) -> bool:
    """Squall lines kill at sea and global models often miss them, so a single model is enough here."""
    return any(v.get("code") in STORM_CODES for v in (row, *row.get("by", {}).values()))


def _rain_totals(rows) -> dict:
    totals = {}
    for r in rows:
        for model, values in r.get("by", {}).items():
            if values.get("rain_mm") is not None:
                totals[model] = totals.get(model, 0) + values["rain_mm"]
    return totals


def _automatic(outlook, sea, obs: Observation | None, rows, sea_rows, sky: dict | None = None):
    out = [_signal("sea", sea_rows, "wave_m", "m")] if sea else []
    if outlook:
        gust = _signal("wind", rows, "gust_kt", "kt", gusts=True)
        out.append(gust)
        if not gust or gust["alone"]:
            out.append(_signal("wind", rows, "wind_kt", "kt", gusts=False))
        storms = [r["time"] for r in rows if _stormy(r)]
        if storms:
            who = _who(rows, lambda v: None if v.get("code") is None else v["code"] in STORM_CODES)
            out.append(_hazard("storm", "ADVISORY", "model", value=None, unit="", at=_iso(storms[0]),
                               alone=len(who["models"]) == 1 and who["of"] > 1, **who))
        totals = _rain_totals(rows)
        rain = max([outlook["rain_mm"] or 0, *sorted(totals.values(), reverse=True)[1:2]])
        if rain >= RAIN_ADVISORY_MM:
            out.append(_hazard("rain", "ADVISORY", "model", value=round(rain, 1), unit="mm", at=None, alone=False,
                               models=[m for m, t in totals.items() if t >= RAIN_ADVISORY_MM], of=len(totals)))
        vis = outlook["visibility_min_km"]
        if vis is not None and vis < VISIBILITY_ADVISORY_KM:
            out.append(_hazard("fog", "ADVISORY", "model", value=vis, unit="km", at=outlook["visibility_min_km_at"]))
        out.append(_signal("heat", rows, "temp_c", "°C"))
    out = [h for h in out if h]
    if obs and obs.distance_km <= 50:
        codes = obs.weather.split()
        seen = {"source": obs.icao, "at": _iso(obs.time)}
        if any("TS" in c or "SQ" in c or "FC" in c for c in codes):
            out.append(_hazard("storm", "WARNING", value=None, unit="", **seen))
        peak = max(obs.wind_kt or 0, obs.gust_kt or 0)
        if peak >= GUST_WARNING_KT:
            out.append(_hazard("wind", "WARNING", value=peak, unit="kt", gusts=True, **seen))
        elif (obs.wind_kt or 0) >= WIND_ADVISORY_KT:
            out.append(_hazard("wind", "ADVISORY", value=obs.wind_kt, unit="kt", gusts=False, **seen))
        if obs.visibility_km is not None and obs.visibility_km < VISIBILITY_ADVISORY_KM:
            dusty = any(k in c for c in codes for k in ("DU", "SA", "DS", "SS", "HZ"))
            out.append(_hazard("dust" if dusty else "fog", "ADVISORY", value=obs.visibility_km, unit="km", **seen))
    if sky and sky["storm"]:
        out.append(_hazard("storm", "ADVISORY", "satellite", value=None, unit="", at=_iso(sky["time"]), **sky["storm"]))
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
        vis, before = hour0["visibility_m"], {**hour0, **hour0.get("raw", {})}  # compare with the forecast itself
        model = {"temp_c": before["temp_c"], "wind_kt": before["wind_kt"],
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


def _hourly(rows, sea_rows) -> list[dict]:
    """Weather and waves of the same hour in one row. "signals" holds, per value, the level and number that count for
    the danger limits: they can be higher than the main value when other models go higher."""
    keys = ("temp_c", "rain_mm", "wind_kt", "gust_kt", "wind_dir", "wave_m", "period_s")
    merged = {}
    for source, judged in ((rows, ("wind_kt", "gust_kt", "temp_c")), (sea_rows, ("wave_m",))):
        for r in source:
            row = merged.setdefault(r["time"], {"time": r["time"], **dict.fromkeys(keys), "storm": False, "signals": {}})
            row.update({k: r[k] for k in keys if r.get(k) is not None})
            row["storm"] = row["storm"] or _stormy(r)
        for key in judged:
            for view, limit, level, _ in _steps(source, key):
                for r in view:
                    if _over(r[key], limit):
                        merged[r["time"]]["signals"].setdefault(key, (level, round(r[key], 1)))
    return [merged[t] for t in sorted(merged)]


def _compared(rows, sea_rows) -> dict:
    """The highest value of each model over 24 hours, to show how far they agree."""
    out = {}
    for source, keys in ((rows, ("temp_c", "wind_kt", "gust_kt", "wind_high")), (sea_rows, ("wave_m",))):
        for model in dict.fromkeys(m for r in source for m in r.get("by", {})):
            for key in keys:
                values = [r["by"][model][key] for r in source if r.get("by", {}).get(model, {}).get(key) is not None]
                if len(values) >= MIN_HOURS:
                    out.setdefault(model, {})[key] = round(max(values), 1)
    for model, total in _rain_totals(rows).items():
        if model in out:
            out[model]["rain_mm"] = round(total, 1)
    return out


def _spread(models: dict) -> list[dict]:
    out = []
    for key, limit in SPREAD.items():
        values = [v[key] for v in models.values() if key in v]
        if values and max(values) - min(values) >= limit:
            out.append({"what": key, "low": min(values), "high": max(values)})
    return out


def fuse(place: Place, now: datetime, anacim: AnacimReport, obs: Observation | None,
         forecast: list[dict] | None, marine: list[dict] | None, errors: dict[str, str] | None = None,
         sky: dict | None = None) -> dict:
    rows = window(forecast or [], now)
    # Rounded first, so that a height shown as 2.5 m is always treated as 2.5 m.
    waves = [{**r, "wave_m": None if r["wave_m"] is None else round(r["wave_m"], 1)}
             for r in (marine or [] if place.marine else [])]
    sea_rows = window(waves, now)
    outlook, sea = _outlook(rows), _sea(sea_rows)
    current, gaps = _current(rows, obs)
    models = _compared(rows, sea_rows)

    missing = []
    if min((_count(rows, k) for k in ("temp_c", "wind_kt", "gust_kt", "rain_mm", "code")), default=0) < MIN_HOURS:
        missing.append("forecast")
    if place.marine and _count(sea_rows, "wave_m") < MIN_HOURS:
        missing.append("waves")
    if obs is None:
        missing.append("observation")
    if anacim.status != "CHECKED":
        missing.append("anacim")

    official, automatic = _official(anacim), _automatic(outlook, sea, obs, rows, sea_rows, sky)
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
        "current": current, "next_24h": outlook, "sea": sea, "observation": obs, "anacim": anacim,
        "hours": _hourly(window(forecast or [], now, AHEAD_HOURS), window(waves, now, AHEAD_HOURS)),
        "models": models, "spread": _spread(models), "google": "temp_c" in models.get(GOOGLE, {}),
        "corrected": any("raw" in r for r in rows), "satellite": sky,
        "errors": errors or {},
    }
