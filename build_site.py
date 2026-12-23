#!/usr/bin/env python3
"""Build the web pages and voice messages into site/ :  python build_site.py --url https://your-address/

Everything is marked as a test unless --live is given.
Run it every 30 minutes. Pages hide their content by themselves once they are 3 hours old."""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from forecast import gather
from senegal_weather import audio, blend, clouds, metar, model, radio, site, verify
from senegal_weather.model import NAMES
from senegal_weather.net import SharedFetcher
from senegal_weather.places import from_name

ROOT = Path(__file__).resolve().parent
# (name shown, name looked up), north to south.
GROUPS = [
    ("Grande Côte, de Saint-Louis à Kayar", ["Saint-Louis", "Lompoul", "Fass Boye", "Mboro", "Kayar"]),
    ("Dakar et le Cap-Vert", ["Yoff", "Ngor", "Dakar", "Hann", "Rufisque", "Bargny"]),
    ("Petite Côte et Saloum", ["Toubab Dialaw", "Popenguine", "Saly", "Mbour", "Joal", "Palmarin", "Djiffer", "Missirah"]),
    ("Côte de Casamance", ["Kafountine", "Elinkine", "Cap Skirring"]),
    ("Villes de l'intérieur", ["Thiès", "Diourbel", "Touba", "Louga", "Podor", "Matam", "Kaolack", "Fatick", "Kaffrine",
                               "Tambacounda", "Bakel", "Kédougou", "Kolda", "Sédhiou", "Ziguinchor"]),
]


KEEP_AUDIO = radio.LIFETIME + timedelta(minutes=1)


class BuildError(Exception):
    """Some pages could not be written. The others are up to date."""


def write(path: Path, data: str | bytes) -> None:
    """Replace in one step, so a visitor never gets half a page."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(handle, "wb") as file:
        file.write(data.encode("utf-8") if isinstance(data, str) else data)
    os.chmod(temporary, 0o644)
    os.replace(temporary, path)


def renamed(result: dict, name: str) -> dict:
    """Use the name people know ('Lompoul') instead of the database's ('Lompoul-sur-Mer')."""
    from dataclasses import replace
    return {**result, "place": replace(result["place"], name=name)}


def keep_score(path: Path, now: datetime, fetcher) -> str:
    """Compare yesterday's forecasts with the airports, note today's. Never stops the pages from being built."""
    state = verify.load(path)
    try:
        observed = metar.fetch_stations(now, fetcher)
        with ThreadPoolExecutor(4) as pool:
            planned = dict(zip(observed, pool.map(lambda icao: blend.station_forecast(icao, fetcher), observed)))
        state = verify.update(state, now, observed, planned)
        verify.save(path, state)
        return site.score_text(state)
    except Exception as exc:
        print(f"[comparaison avec les aéroports : {type(exc).__name__}: {exc}]", file=sys.stderr)
        return ""


def build(out: Path, now: datetime, fetcher, base: str = "", speaker=None, groups=GROUPS, test: bool = True,
          scores: Path | None = None, sky=None) -> dict:
    names = [n for _, members in groups for n in members]
    with ThreadPoolExecutor(6) as pool:
        found = pool.map(lambda n: renamed(gather(from_name(n), now, getter=fetcher, sky=(lambda: sky) if sky else None), n),
                         names)
        results = dict(zip(names, found))

    score = keep_score(scores, now, fetcher) if scores else ""  # after the pages' own requests

    for asset in ("style.css", "page.js", "lettrage.woff2", "lettrage-OFL.txt", "icon.svg"):
        write(out / asset, (site.WEB / asset).read_bytes())

    entries, audio_for, failed = [], {}, []
    for title, members in groups:
        script = radio.write(title, [results[n] for n in members], now, test)
        entry = {"script": script, "audio": None}
        if speaker and script.ready:
            try:
                data, seconds = speaker.mp3(script.sentences)
                file = "audio/" + site.audio_name(title, now, test)
                write(out / file, data)
                entry.update(audio=file, seconds=seconds, kb=round(len(data) / 1024))
                audio_for.update(dict.fromkeys(members, (file, title, int(script.until.timestamp()))))
            except Exception as exc:  # the pages matter more than the voice
                print(f"[audio {title} : {exc}]", file=sys.stderr)
        entries.append(entry)

    for name in names:  # one bad page must not stop the others; its old version expires by itself
        try:
            write(out / f"{site.slug(name)}.html", site.place_page(name, results[name], base, audio_for.get(name), test, score))
        except Exception as exc:
            failed.append(f"{name}: {type(exc).__name__}: {exc}")
    picture = ""
    if sky:
        picture = "images/" + site.picture_name(sky)
        write(out / picture, clouds.png(sky))
    write(out / "nuages.html", site.clouds_page([(n, results[n]) for n in names], sky, picture, now, test))
    write(out / "radio.html", site.radio_page(entries, now, base, test))
    write(out / "index.html", site.index_page([(t, [(n, results[n]) for n in m]) for t, m in groups], now, test))
    for folder, pattern in (("audio", site.AUDIO_NAME), ("images", site.PICTURE_NAME)):
        for old in (out / folder).iterdir() if (out / folder).is_dir() else ():  # kept while a page opened earlier may still use them
            made = pattern.match(old.name)
            if made and now - datetime.strptime(made[1], "%Y-%m-%d-%Hh%M").replace(tzinfo=timezone.utc) > KEEP_AUDIO:
                old.unlink()
    if failed:
        raise BuildError("; ".join(failed))
    return results


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="", help="public address of the site, used in the WhatsApp messages")
    parser.add_argument("--out", type=Path, default=ROOT / "site")
    parser.add_argument("--live", action="store_true", help="remove the test marks: only once ANACIM has agreed")
    parser.add_argument("--no-audio", action="store_true")
    parser.add_argument("--install-voice", action="store_true", help="download the French voice (65 MB, once)")
    args = parser.parse_args(argv)
    if args.url and not args.url.startswith("https://"):
        parser.error("--url must start with https:// (phones only share audio files from secure pages)")
    base = args.url.rstrip("/") + "/" if args.url else ""

    speaker = None
    try:
        if args.install_voice:
            audio.install()
        if not args.no_audio:
            speaker = audio.Speaker()
    except (audio.VoiceError, OSError) as exc:
        print(f"[pas d'audio : {exc}]", file=sys.stderr)

    now = datetime.now(timezone.utc)
    fetcher = SharedFetcher(now, ROOT / "data" / "forecasts.json")
    try:
        model.prefetch(fetcher, [from_name(n) for _, members in GROUPS for n in members])
    except Exception as exc:  # each page then asks for itself
        print(f"[demande groupée : {type(exc).__name__}: {exc}]", file=sys.stderr)
    sky = None
    try:
        sky = clouds.fetch(now)
        print(f"Satellite : image de {sky.time:%H:%M}, sommet le plus froid {sky.tops.min():.0f} °C")
    except Exception as exc:  # the pages then say that storm clouds could not be checked
        print(f"[satellite : {type(exc).__name__}: {exc}]", file=sys.stderr)
    try:
        results = build(args.out, now, fetcher, base, speaker, test=not args.live, scores=ROOT / "data" / "scores.json", sky=sky)
    except BuildError as exc:
        print(f"[pages non mises à jour : {exc}]", file=sys.stderr)
        return 1
    finally:
        fetcher.save()
    levels = [r["alert_level"] for r in results.values()]
    print(f"{len(levels)} lieux : " + ", ".join(f"{x} {levels.count(x)}" for x in ("WARNING", "ADVISORY", "UNKNOWN", "NONE")))
    with_google = sum(r["google"] for r in results.values())
    names = sorted({NAMES[m] for r in results.values() for m in r["models"]})
    print(f"Google WeatherNext 3 : {with_google} lieux sur {len(levels)}. Modèles : {', '.join(names) or 'aucun'}")
    if fetcher.reused:
        print(f"{len(fetcher.reused)} prévisions reprises de moins de 6 h", file=sys.stderr)
    for error in sorted({f"{k}: {v}" for r in results.values() for k, v in r["errors"].items()}):
        print(f"[{error}]", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
