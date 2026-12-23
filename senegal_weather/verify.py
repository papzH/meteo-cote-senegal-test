"""Keeps score: what each model said 24 hours earlier, against what the airports then measured."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from .blend import at

AHEAD = timedelta(hours=24)
ENOUGH = 50  # comparisons before an average is worth showing
SITE = "site"


def load(path: Path) -> dict:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        return {"pending": dict(state["pending"]), "scores": dict(state["scores"]), "since": state["since"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {"pending": {}, "scores": {}, "since": None}


def save(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state), encoding="utf-8")


def _key(icao: str, hour: datetime) -> str:
    return f"{icao} {hour:%Y-%m-%dT%H}"


def update(state: dict, now: datetime, observations: dict, forecasts: dict) -> dict:
    """observations: {icao: Observation}; forecasts: {icao: blended hours at that airport}."""
    for icao, obs in observations.items():
        hour = (obs.time + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
        if abs(obs.time - hour) > timedelta(minutes=15):
            continue
        said = state["pending"].pop(_key(icao, hour), None)
        for model, values in (said or {}).items():
            for name, seen in (("temp_c", obs.temp_c), ("wind_kt", obs.wind_kt)):
                if seen is not None and values.get(name) is not None:
                    score = state["scores"].setdefault(model, {}).setdefault(name, [0, 0.0])
                    score[0] += 1
                    score[1] = round(score[1] + abs(values[name] - seen), 3)
    target = now.replace(minute=0, second=0, microsecond=0) + AHEAD
    for icao, rows in forecasts.items():
        row = next((r for r in rows if r["time"] == target), None)
        if row and _key(icao, target) not in state["pending"]:
            state["pending"][_key(icao, target)] = {
                SITE: {k: at(rows, k, target) for k in ("temp_c", "wind_kt")},
                **{m: {k: v.get(k) for k in ("temp_c", "wind_kt")} for m, v in row["by"].items()}}
            state["since"] = state["since"] or now.strftime("%Y-%m-%dT%H:%MZ")
    oldest = f"{now - timedelta(hours=3):%Y-%m-%dT%H}"
    state["pending"] = {k: v for k, v in state["pending"].items() if k.split()[1] >= oldest}
    return state


def average(state: dict, model: str, name: str) -> float | None:
    count, total = state["scores"].get(model, {}).get(name, [0, 0.0])
    return total / count if count >= ENOUGH else None
