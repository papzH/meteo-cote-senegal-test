#!/usr/bin/env python3
"""Local forecast for Senegal: python forecast.py "Saint-Louis"   or   python forecast.py 16.0 -17.2"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from senegal_weather import anacim, blend, bulletins, clouds, llm, metar, model, render
from senegal_weather.fuse import fuse, metar_weight
from senegal_weather.net import get
from senegal_weather.places import PlaceError, from_coordinates, from_name

LOG = Path(__file__).resolve().parent / "data" / "log.jsonl"


def find_place(words: list[str]):
    text = " ".join(words).replace("°", " ").strip()
    numbers = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)[\s,;]+([+-]?\d+(?:\.\d+)?)", text)
    if numbers:
        return from_coordinates(float(numbers[1]), float(numbers[2]))
    return from_name(text)


def read_bulletin(path: str, place, now):
    if path == "-":
        text, written = sys.stdin.read(), now
    else:
        file = Path(path)
        written = datetime.fromtimestamp(file.stat().st_mtime, timezone.utc)
        text = file.read_text(encoding="utf-8", errors="replace")
    report = anacim.parse_bulletin(text, place, now, written)
    state = {"CHECKED": "current", "STALE": "expired"}.get(report.status, "unreadable")
    report.docs = [bulletins.Doc("manual", state, written, written + anacim.BULLETIN_FRESH)]
    return report


def gather(place, now, bulletin=None, getter=get, sky=None) -> dict:
    """Fetch every source at once. One failing never stops the others. sky() gives the satellite picture."""
    jobs = {"anacim": lambda: bulletins.official(place, now, getter),
            "observation": lambda: metar.fetch(place, now, getter),
            "weathernext": lambda: model.fetch_google(place, getter),
            "centres": lambda: model.fetch_centres(place, getter)}
    if place.marine:
        jobs["waves"] = lambda: model.fetch_marine(place, getter)
    if sky:
        jobs["satellite"] = lambda: clouds.near(sky(), place)
    results, errors = {}, {}
    with ThreadPoolExecutor(len(jobs)) as pool:
        futures = {name: pool.submit(job) for name, job in jobs.items()}
        for name, future in futures.items():
            try:
                results[name] = future.result()
            except Exception as exc:  # deliberate: an unforeseen fault in one source must not hide a warning
                errors[name] = f"{type(exc).__name__}: {exc}"
    official = results.get("anacim") or anacim.AnacimReport("UNAVAILABLE", detail=errors.get("anacim", ""))
    if official.status == "UNAVAILABLE" and official.detail:
        errors["anacim"] = official.detail
    obs, rows = results.get("observation"), blend.weather(results.get("weathernext"), results.get("centres"))
    if obs and rows and metar_weight(obs.distance_km):
        rows = blend.nudge(rows, obs, blend.station_forecast(obs.icao, getter))
    return fuse(place, now, anacim.combine(official, bulletin), obs, rows, blend.sea(results.get("waves")), errors,
                results.get("satellite"))


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles are not always UTF-8
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Prévision locale pour le Sénégal et ses eaux.")
    parser.add_argument("--lang", choices=["fr", "en", "wo"], default="fr", help="wo = unreviewed draft, with French")
    parser.add_argument("--json", action="store_true", help="JSON output")
    parser.add_argument("--bulletin", metavar="FILE", help="ANACIM bulletin as a text file ('-' = paste on stdin)")
    parser.add_argument("--llm", metavar="MODEL", help="rewrite the summary with a local Ollama model, e.g. gemma3:4b")
    parser.add_argument("--no-log", action="store_true")
    args, words = parser.parse_known_args(argv)  # known_args: lets "-17.2" through as a longitude
    unknown = [w for w in words if w.startswith("-") and not re.match(r"-\d", w)]
    if unknown or not words:
        parser.error(f"option inconnue : {unknown[0]}" if unknown else "indiquez un lieu ou latitude longitude")

    now = datetime.now(timezone.utc)
    try:
        place = find_place(words)
        bulletin = read_bulletin(args.bulletin, place, now) if args.bulletin else None
    except (PlaceError, OSError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 2

    result = gather(place, now, bulletin, sky=lambda: clouds.fetch(now))
    text_lang = "en" if args.lang == "en" else "fr"
    summary, writer = llm.summarize(render.template_summary(result, text_lang), text_lang, args.llm)
    record = render.to_json(result, text_lang, summary, writer)
    print(json.dumps(record, ensure_ascii=False, indent=2) if args.json else render.to_text(result, args.lang, summary))
    if args.llm and writer != args.llm:
        print(f"[LLM non utilisé : {writer}]", file=sys.stderr)
    for name, error in result["errors"].items():
        print(f"[source {name} : {error}]", file=sys.stderr)
    if not args.no_log:
        try:
            LOG.parent.mkdir(exist_ok=True)
            with LOG.open("a", encoding="utf-8") as log:
                log.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as exc:
            print(f"[journal non écrit : {exc}]", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
