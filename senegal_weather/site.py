"""Static pages: one per port or town, a list of places, and the radio page. No LLM text here."""
from __future__ import annotations

import math
import re
import urllib.parse
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

from . import clouds, radio
from .fuse import GUST_WARNING_KT, HEAT_ADVISORY_C, LIMITS, WAVE_ADVISORY_M, WAVE_WARNING_M, WIND_ADVISORY_KT
from .model import GOOGLE, NAMES
from .places import norm
from .render import FR, KMH, _direction, _num, current_text, models_text, next_text, notes, satellite_text, storm_cloud
from .verify import average
from .words import NBSP, clock, date, day_clock

WEB = Path(__file__).with_name("web")
FISHING_PDF = "https://www.anacim.sn/IMG/pdf/peche.pdf"
LEVEL = {"NONE": "Aucune alerte en cours", "UNKNOWN": "Situation non confirmée", "ADVISORY": "Prudence",
         "WARNING": "Alerte"}
SHORT = {"NONE": "Pas d'alerte", "UNKNOWN": "Non confirmé", "ADVISORY": "Prudence", "WARNING": "Alerte"}
FLAGS = {"sea": "Houle", "wind": "Vent", "fog": "Visibilité", "other": "Autres dangers"}
FLAG_WORD = {"green": ("#17843b", "Vert"), "yellow": ("#ffc524", "Jaune : risque élevé"),
             "red": ("#c4122f", "Rouge : risque très élevé"), None: ("#fff", "Illisible")}
_WA = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true">'
       '<path d="M4 20l1.3-4A8.5 8.5 0 1 1 8.500 19z"/><path d="M8.500 10h7M8.500 13.500h4.500" stroke-linecap="round"/></svg>')
_HULL = ('<svg viewBox="0 0 400 68" preserveAspectRatio="none" aria-hidden="true">'
         '<path fill="#0a2540" d="M0 0H400C392 44 350 68 262 68H112C50 68 14 54 0 34Z"/>'
         '<path fill="#ffc524" d="M0 0H400C390 36 346 57 260 57H114C54 57 16 45 0 25Z"/>'
         '<path fill="#fff" d="M0 0H400C388 27 342 45 258 45H116C58 45 18 35 0 16Z"/>'
         '<path class="fond" d="M0-1H400C386 18 338 34 256 34H118C62 34 20 26 0 8Z"/></svg>')


def slug(name: str) -> str:
    return norm(name).replace(" ", "-")


def whatsapp_link(text: str) -> str:
    return "https://wa.me/?text=" + urllib.parse.quote(text, safe="")


def _epoch(value: datetime) -> int:
    return int(value.timestamp())


def _nice(text: str) -> str:
    """French spacing: no line break before ':' or between a number and its unit."""
    text = re.sub(r" ([:;!?»])", NBSP + r"\1", text).replace("« ", "«" + NBSP)
    return re.sub(r"(\d) (h|m|km|km/h|Ko|nœuds|°C|secondes|heures)\b", rf"\1{NBSP}\2", text)


def _page(title: str, body: str, now: datetime, until: datetime, description: str, test: bool) -> str:
    banner = robots = ""
    if test:
        title, description = f"TEST. {title}", f"Site de test, à ne pas utiliser. {description}"
        banner = '<p class="essai">Site de test. Ne l\'utilisez pas pour décider de partir en mer.</p>\n'
        robots = '<meta name="robots" content="noindex">\n'
    # The preview text is deliberately neutral. WhatsApp keeps previews for days: a level shown there would go stale.
    policy = ("default-src 'none'; style-src 'self'; script-src 'self'; font-src 'self'; media-src 'self'; "
              "connect-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'")
    return f"""<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{policy}">
{robots}<title>{escape(title)}</title>
<meta name="description" content="{escape(description)}">
<meta property="og:title" content="{escape(title)}">
<meta property="og:description" content="{escape(description)}">
<link rel="icon" href="icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="style.css">
</head>
<body data-etabli="{_epoch(now)}" data-limite="{_epoch(until)}">
{banner}{_nice(body)}
<footer>
<p>{escape(FR['disclaimer'])}</p>
<p>Page indépendante, qui n'est pas un site de l'ANACIM. Avis : ANACIM.
Prévisions : Google WeatherNext 3, ECMWF, Météo-France, DWD, NOAA, Met Office et Copernicus Marine, par
<a href="https://open-meteo.com/">Open-Meteo</a> (CC BY 4.0), combinées par ce site. Mesures : aéroports, par la NOAA.
Nuages : satellite GOES-19 de la NOAA. Lieux : GeoNames. Carte : Natural Earth. Voix de synthèse : Piper, corpus SIWIS (CC BY 4.0). Heures du Sénégal (GMT).</p>
</footer>
<script src="page.js"></script>
</body>
</html>
"""


def _nav(here: str = "") -> str:
    links = [("index.html", "Tous les lieux"), ("nuages.html", "Nuages"), ("radio.html", "Pour la radio")]
    return '<nav class="haut">' + "".join(f'<a href="{u}">{t}</a>' for u, t in links if u != here) + "</nav>"


def _hull(title: str, level: str, extra: str = "", words: str = "") -> str:
    return (f'<header class="coque frais-seul {level}"><div class="bord"><div><h1>{escape(title)}</h1>'
            f'<p class="niveau">{words or LEVEL[level]}</p>{extra}</div></div>{_HULL}</header>'
            f'<header class="coque perime-seul PERIME"><div class="bord"><div><h1>{escape(title)}</h1>'
            f'<p class="niveau">Page trop ancienne</p><p>Ne vous y fiez pas. Connectez-vous et rechargez la page.</p>'
            f"</div></div>{_HULL}</header>")


def _made(now: datetime, until: datetime) -> str:
    return (f'<p class="etabli">Établi {date(now)} à {clock(now)}. Les données changent : rouvrez la page avant de partir.</p>'
            f'<noscript><p class="manque">Regardez bien l\'heure ci-dessus. Après {day_clock(until)}, '
            "ne vous fiez plus à cette page.</p></noscript>")


def _signal(h) -> str:
    """An automatic warning in a few words: 'Rafales : jusqu'à 67 km/h'."""
    if h["source"] == "satellite":
        text = storm_cloud(h, "fr")
        return text[0].upper() + text[1:]
    name = "Rafales" if h.get("gusts") else "Vagues" if h["type"] == "sea" else FR["type"][h["type"]]
    if h["value"] is None:
        return name
    if h["type"] in ("fog", "dust"):
        return f"{name} : moins de 1 km"
    value = f"{_num(h['value'] * KMH, 'fr', 0)} km/h" if h["unit"] == "kt" else f"{_num(h['value'], 'fr')} {h['unit']}"
    about = "environ" if h["type"] == "rain" else "jusqu'à"
    return f"{name} : {about} {value}"


def _warnings(r) -> str:
    out, seen = [], set()
    for h in r["hazards"]:
        soft = "" if h["level"] == "WARNING" else " prudence"
        if h["official"]:
            if h["headline"] in seen:
                continue
            seen.add(h["headline"])
            lines = [f"<p>{escape(h['headline'])}</p>"]
            if h["expires"]:
                begin = f"De {day_clock(h['onset'])} à" if h["onset"] else "Jusqu'à"
                lines.append(f"<p>{begin} {day_clock(h['expires'])}.</p>")
            for text in (h["description"], h["instruction"]):
                if text:
                    lines.append(f"<p>{escape(' '.join(text.split()))}</p>")
            where = f" pour {escape(h['area'])}" if h["area"] else ""
            hint = FR["area_note"].get(h["match"])
            lines.append(f'<p class="source">Avis officiel de l\'ANACIM{where}{f" ({hint})" if hint else ""}.</p>')
        else:
            lines = [f"<p>{_signal(h)}</p>"]
            if h["source"] == "model" and h["at"]:
                begin = h.get("starts") or h["at"]
                peak = f", au plus fort {day_clock(h['at'])}" if begin != h["at"] else ""
                lines.append(f"<p>À partir de {day_clock(begin)}{peak}.</p>")
            if h["source"] == "satellite":
                lines.append(f"<p>Image de {clock(h['at'])}. Une ligne de grains peut avancer de 50 km en une heure.</p>")
            origin = "Satellite GOES-19 de la NOAA" if h["source"] == "satellite" else models_text(h, "fr").lstrip(", ") if h["source"] == "model" else f"mesure de l'aéroport {h['source']}"
            origin = f" {escape(origin[0].upper() + origin[1:])}." if origin else ""
            lines.append(f'<p class="source">Signal automatique, non officiel.{origin}</p>')
        out.append(f'<div class="danger{soft}">{"".join(lines)}</div>')
    return "".join(out)


def _gaps(r) -> str:
    lines = []
    status = r["anacim"].status
    if status != "CHECKED":
        why = {"STALE": "Aucun bulletin de l'ANACIM en cours de validité n'a été trouvé.",
               "PARTIAL": "Une partie des bulletins de l'ANACIM n'a pas pu être lue.",
               "UNAVAILABLE": "Le site de l'ANACIM ne répond pas."}[status]
        lines.append(f"<b>{why}</b> Une alerte peut exister. Vérifiez auprès de l'ANACIM avant de partir.")
    if r["place"].marine and "waves" in r["missing"]:
        lines.append("<b>Hauteur des vagues inconnue ou incomplète.</b> Cela ne veut pas dire que la mer est calme."
                     if status == "CHECKED" or not r["sea"] else "<b>Hauteur des vagues incomplète.</b>")
    if "forecast" in r["missing"]:
        lines.append("<b>Prévision du vent et des orages indisponible ou incomplète.</b> Revenez plus tard.")
    return "".join(f'<p class="manque">{x}</p>' for x in lines)


def _flag_doc(r):
    return next((d for d in r["anacim"].docs if d.name == "fishing" and d.flags), None)


def _flags(r) -> str:
    doc = _flag_doc(r)
    if not doc:
        return ""
    items = []
    for kind, label in FLAGS.items():
        fill, word = FLAG_WORD[doc.flags.get(kind)]
        items.append(f'<li><svg viewBox="0 0 48 48" aria-hidden="true"><path d="M9 4v41" stroke="#0a2540" stroke-width="4" '
                     f'stroke-linecap="round"/><path d="M11 6c10-5 16 5 31 0v20c-15 5-21-5-31 0z" fill="{fill}" stroke="#0a2540" '
                     f'stroke-width="2"/></svg><b>{label}</b>{word}</li>')
    return (f'<h2>Drapeaux de l\'ANACIM</h2><ul class="drapeaux">{"".join(items)}</ul>'
            f'<p class="petit">Valables jusqu\'à {day_clock(doc.valid_to)}. Vert veut dire « pas de vigilance particulière » '
            f'pour l\'ANACIM. <a href="{FISHING_PDF}">Bulletin pêche et marées (PDF)</a></p>')


COLUMNS = {"wave_m": "Vagues m", "wind_kt": "Vent km/h", "gust_kt": "Rafales km/h", "temp_c": "Temp. °C", "rain_mm": "Pluie mm"}
COMPASS = ("N", "NE", "E", "SE", "S", "SO", "O", "NO")


def _figure(key, value) -> str:
    if key in ("wind_kt", "gust_kt"):
        return f"{value * KMH:.0f}"
    return _num(value, "fr", 0 if key == "temp_c" else 1)


def _cell(hour, key) -> str:
    level, value = hour["signals"].get(key, (None, hour[key]))  # past a limit: the number the alert goes by
    if value is None:
        return "<td>?</td>"
    text = _figure(key, value)
    if key == "wind_kt" and hour["wind_dir"] is not None:
        text += f" <small>{COMPASS[round(hour['wind_dir'] / 45) % 8]}</small>"
    style = {"WARNING": "r", "ADVISORY": "j", None: ""}[level]
    return f'<td class="{style}">{text}</td>' if style else f"<td>{text}</td>"


def _hour_rows(hours, keys) -> str:
    rows, day = [], None
    for h in hours:
        if h["time"].date() != day:
            day = h["time"].date()
            rows.append(f'<tr class="jour"><th scope="rowgroup" colspan="{len(keys) + 1}">{" ".join(date(h["time"]).split()[:3]).capitalize()}</th></tr>')
        storm = '<br><b>Orage</b>' if h["storm"] else ""
        rows.append(f'<tr><th scope="row">{h["time"].hour} h{storm}</th>{"".join(_cell(h, k) for k in keys)}</tr>')
    heads = "".join(f'<th scope="col">{COLUMNS[k].replace(" ", "<br>", 1)}</th>' for k in keys)
    return f'<table class="heures"><thead><tr><th scope="col">Heure</th>{heads}</tr></thead><tbody>{"".join(rows)}</tbody></table>'


def _hours(r) -> str:
    """Hour by hour: 24 hours in view, the two days after in a fold that opens by itself when a limit is reached."""
    hours = r["hours"]
    keys = [k for k in COLUMNS if any(h[k] is not None or k in h["signals"] for h in hours)]
    dry = "rain_mm" in keys and all((h["rain_mm"] or 0) < 0.05 for h in hours)
    if dry:
        keys.remove("rain_mm")
    if not keys:
        return ""
    edge = hours[0]["time"] + timedelta(hours=24)
    first, later = [h for h in hours if h["time"] < edge], [h for h in hours if h["time"] >= edge]
    yellow = [text for key, text in (("wave_m", f"vagues dès {_num(WAVE_ADVISORY_M, 'fr')} m"),
                                     ("wind_kt", f"vent dès {WIND_ADVISORY_KT * KMH:.0f} km/h"),
                                     ("temp_c", f"chaleur dès {HEAT_ADVISORY_C} °C")) if key in keys]
    red = [text for key, text in (("wave_m", f"vagues dès {_num(WAVE_WARNING_M, 'fr')} m"),
                                  ("gust_kt", f"rafales dès {GUST_WARNING_KT * KMH:.0f} km/h")) if key in keys]
    legend = "".join(f"{colour} : {', '.join(items)}. " for colour, items in (("Jaune", yellow), ("Rouge", red)) if items)
    many = len(r["models"]) > 1
    alone = any(level == "ADVISORY" and LIMITS[k][0] and value >= LIMITS[k][0] for h in hours for k, (level, value) in h["signals"].items())
    out = [f"<h2>Heure par heure</h2>{_hour_rows(first, keys)}",
           f'<p class="petit">{legend}{"En couleur, le chiffre le plus prudent des modèles. " if many else ""}'
           f'{"Jaune aussi quand un seul modèle atteint le seuil rouge. " if alone else ""}'
           f'{"Orage : possible à cette heure. " if any(h["storm"] for h in hours) else ""}'
           f'{"Pas de pluie prévue." if dry else ""}</p>']
    if later:
        risky = any(h["signals"] or h["storm"] for h in later)
        title = "Les 2 jours suivants" + (" : seuil de danger atteint" if risky else "")
        out.append(f'<details{" open" if risky else ""}><summary>{title}</summary>{_hour_rows(later, keys)}</details>')
    return "".join(out)


def _models(r, scores: str = "") -> str:
    """Where the numbers come from, and each centre's own maximum."""
    if not r["models"]:
        return ""
    others = [m for m in r["models"] if m != GOOGLE and "temp_c" in r["models"][m]]
    if r["google"]:
        main = "Vent, température et pluie : Google WeatherNext 3."
    else:
        main = "Google WeatherNext 3 ne répond pas. " + (
            f"Vent, température et pluie : valeur du milieu de {len(others)} autres modèles." if len(others) > 1 else "")
    lines = [main]
    if r["corrected"]:
        lines.append(f"Les prochaines heures sont corrigées avec la mesure de l'aéroport : {escape(r['observation'].station)}.")
    merged = {}
    for model, values in r["models"].items():
        merged.setdefault(NAMES[model].split(" (")[0].replace(" WeatherNext 3", ""), {}).update(values)
    keys = [k for k in COLUMNS if any(k in v for v in merged.values())]
    if "rain_mm" in keys and all(v.get("rain_mm", 0) < 0.1 for v in merged.values()):
        keys.remove("rain_mm")
    rows = "".join(f'<tr><th scope="row">{escape(name)}</th>'
                   + "".join(f"<td>{_figure(k, v[k]) if k in v else '–'}</td>" for k in keys) + "</tr>" for name, v in merged.items())
    heads = "".join(f'<th scope="col">{COLUMNS[k].replace(" ", "<br>", 1)}</th>' for k in keys)
    high = r["models"].get(GOOGLE, {}).get("wind_high")
    chance = (f"<p>À l'heure la plus ventée, un scénario de Google sur dix dépasse {high * KMH:.0f} km/h.</p>" if high is not None else "")
    return (f'<h2>D\'où viennent ces chiffres</h2><p>{" ".join(lines)}</p><details><summary>Comparer les modèles</summary>'
            f'<table class="heures modeles"><thead><tr><th scope="col">Modèle</th>{heads}</tr></thead><tbody>{rows}</tbody></table>'
            f'<p class="petit">Le plus fort de chaque modèle sur 24 heures{", et le total pour la pluie" if "rain_mm" in keys else ""}. '
            f"Un tiret : ce modèle ne donne pas cette valeur.</p>{chance}{scores}</details>")


def score_text(state: dict) -> str:
    """How far the forecasts made a day earlier were from what the airports measured. Empty until there is enough."""
    found = [(NAMES.get(m, "Ce site"), average(state, m, "wind_kt"), average(state, m, "temp_c")) for m in state["scores"]]
    rows = "".join(f'<tr><th scope="row">{escape(n)}</th><td>{w * KMH:.0f}</td><td>{_num(t, "fr")}</td></tr>'
                   for n, w, t in sorted((x for x in found if None not in x), key=lambda x: x[1]))
    return rows and ('<h3>Erreur moyenne, prévision faite la veille</h3><table class="heures modeles"><thead><tr><th scope="col">Modèle</th>'
                     f'<th scope="col">Vent<br>km/h</th><th scope="col">Temp.<br>°C</th></tr></thead><tbody>{rows}</tbody></table>'
                     '<p class="petit">Comparée aux mesures des aéroports du Sénégal.</p>')


def _here(name: str, r) -> str:
    """The airport can be far inland: give the estimate for the place itself next to the measurement."""
    o, h = r["observation"], next(iter(r["hours"]), None)
    if not o or o.distance_km < 10 or r["current"]["basis"] not in ("METAR", "blend") or not h or None in (h["temp_c"], h["wind_kt"]):
        return ""
    return f" À {name} même, estimation : {_num(h['temp_c'], 'fr', 0)} °C, vent {h['wind_kt'] * KMH:.0f} km/h."


def _seen_from_space(r) -> str:
    text = satellite_text(r, "fr")
    return text.replace(f"{r['satellite']['time']:%H:%M} UTC", clock(r["satellite"]["time"])) if r["satellite"] else text


def share_text(name: str, r, url: str = "", test: bool = False) -> str:
    """The WhatsApp message for one place. It carries its own time, because messages get forwarded."""
    mark = "⚠️ " if r["alert_level"] in ("WARNING", "ADVISORY") else ""
    until = radio.expiry([r], r["now"])
    out = ["*TEST, NE PAS UTILISER*"] * test + [f"{mark}*{name} : {LEVEL[r['alert_level']]}*", f"Établi {date(r['now'])} à {clock(r['now'])}. "
           f"Ne plus utiliser après {day_clock(until)}.", ""]
    seen = set()
    for h in r["hazards"]:
        if h["official"]:
            line = f"ANACIM : {' '.join(h['headline'].split())}" + (f", jusqu'à {day_clock(h['expires'])}" if h["expires"] else "")
        else:
            begin = h.get("starts") or h["at"]
            line = _signal(h) + (f", image de {clock(h['at'])}" if h["source"] == "satellite" else "") + (f", à partir de {day_clock(begin)}" if begin and h["source"] == "model" else "") + (
                " (un seul modèle, non officiel)" if h.get("alone") else " (automatique, non officiel)")
        if line not in seen:
            seen.add(line)
            out.append(f"- {line}")
    if r["anacim"].status != "CHECKED":
        out.append("- Bulletins de l'ANACIM non confirmés : une alerte peut exister")
    signalled = {h["type"] for h in r["hazards"] if not h["official"]}
    if r["place"].marine and "sea" not in signalled:
        out.append(f"- Vagues : maximum {_num(r['sea']['wave_max_m'], 'fr')} m en 24 h" if r["sea"]
                   else "- Hauteur des vagues inconnue")
    if "forecast" in r["missing"]:
        out.append("- Prévision du vent et des orages indisponible ou incomplète")
    elif "wind" not in signalled:
        out.append(f"- Vent : maximum {r['next_24h']['wind_max_kt'] * KMH:.0f} km/h en 24 h")
    out += ["", "Ne remplace pas l'ANACIM. Vérifiez avant de partir" + (" :" if url else ".")]
    return "\n".join(out) + (f"\n{url}" if url else "")


def place_page(name: str, r, base: str = "", audio: tuple[str, str, int] | None = None,
               test: bool = False, scores: str = "") -> str:
    now, until, file = r["now"], radio.expiry([r], r["now"]), slug(name) + ".html"
    share = whatsapp_link(share_text(name, r, base + file if base else "", test))
    listen = ""
    if audio:
        listen = (f'<section data-fin="{audio[2]}"><h2>Écouter</h2><div class="frais-seul"><p>{escape(audio[1])}, voix de synthèse.</p>'
                  f'<audio controls preload="none" src="{audio[0]}"></audio></div>'
                  '<p class="perime-seul">Ce message audio a expiré. Rechargez la page.</p></section>')
    remark = notes(r, "fr")
    elsewhere = "; ".join(dict.fromkeys(e.headline for e in r["anacim"].elsewhere))
    body = f"""{_nav()}
{_hull(name, r['alert_level'])}
<main>
{_made(now, until)}
<div class="frais-seul">
{_warnings(r)}{_gaps(r)}{_flags(r)}
<h2>Maintenant</h2><p>{escape(current_text(r, 'fr') + _here(name, r))}</p>
<p>{escape(_seen_from_space(r))} <a href="nuages.html">Voir les nuages</a></p>
{_hours(r)}{listen}
{f"<h2>24 prochaines heures</h2><p>{escape(next_text(r, 'fr'))}</p>" if r['next_24h'] else ''}
{f"<h2>À noter</h2><p>{escape(remark)}</p>" if remark else ''}
{_models(r, scores)}
{f"<h2>Avis de l'ANACIM ailleurs au Sénégal</h2><p>{escape(elsewhere)}</p>" if elsewhere else ''}
</div>
</main>
<div class="barre frais-seul"><a class="bouton" href="{escape(share)}">{_WA}<span>Envoyer sur WhatsApp</span></a></div>"""
    title = f"Météo de la mer : {name}" if r["place"].marine else f"Météo locale : {name}"
    return _page(title, body, now, until, "Ouvrez la page pour voir la situation actuelle.", test)


def index_page(groups: list[tuple[str, list[tuple[str, dict]]]], now: datetime, test: bool = False) -> str:
    until = radio.expiry([r for _, items in groups for _, r in items], now)
    sections = []
    for title, items in groups:
        rows = "".join(f'<li><a href="{slug(n)}.html">{escape(n)}<span class="{r["alert_level"]} frais-seul">'
                       f'{SHORT[r["alert_level"]]}</span></a></li>' for n, r in items)
        sections.append(f'<h2>{escape(title)}</h2><ul class="lieux">{rows}</ul>')
    levels = [r["alert_level"] for _, items in groups for _, r in items]
    worst = next(x for x in ("WARNING", "ADVISORY", "UNKNOWN", "NONE") if x in levels)
    count = levels.count(worst)
    extra = f"<p>{count} lieu{'x' if count > 1 else ''} sur {len(levels)}</p>" if worst != "NONE" else ""
    body = f"""{_nav('index.html')}
{_hull('Météo de la côte', worst, extra)}
<main>{_made(now, until)}<p>Choisissez votre port ou votre ville.</p>{''.join(sections)}</main>"""
    return _page("Météo de la côte, Sénégal", body, now, until, "Vagues, vent et avis de l'ANACIM, port par port.", test)


# Labels on the cloud map: name, latitude, longitude, side of the dot.
ON_MAP = [("Saint-Louis", 16.03, -16.5, "end"), ("Dakar", 14.7, -17.45, "end"), ("Cap Skirring", 12.39, -16.75, "end"),
          ("Matam", 15.66, -13.26, "start"), ("Tambacounda", 13.77, -13.67, "start")]
MAP_WIDTH = 400  # of the whole picture, as in web/carte.svg; the page shows the part below
VIEW = (-19.2, -10.4, 11.6, 17.4)  # west, east, south, north
CLOUD_TEST = ("Essai sur 59 moments de la saison des pluies 2026 : ce signal a repéré 8 fortes pluies sur 10. "
              "Mais 6 signaux sur 10 n'ont pas été suivis d'une forte pluie dans les 3 heures.")
PICTURE_LIFE = timedelta(hours=2)
PICTURE_NAME = re.compile(r"^nuages-(\d{4}-\d\d-\d\d-\d\dh\d\d)\.png$")


def picture_name(sky) -> str:
    return f"nuages-{sky.time:%Y-%m-%d-%Hh%M}.png"


def _map(sky, picture: str, label: str) -> str:
    """The outline, the clouds over it, then the outline again so that the coast stays visible under the clouds."""
    narrow = math.cos(math.radians((clouds.NORTH + clouds.SOUTH) / 2))
    unit = MAP_WIDTH / ((clouds.EAST - clouds.WEST) * narrow)
    height, cell = (clouds.NORTH - clouds.SOUTH) * unit, clouds.STEP * unit
    names = ""
    for name, lat, lon, side in ON_MAP:
        x, y = (lon - clouds.WEST) * narrow * unit, (clouds.NORTH - lat) * unit
        names += (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2"/>'
                  f'<text x="{x + (5 if side == "start" else -5):.1f}" y="{y + 4:.1f}" text-anchor="{side}">{name}</text>')
    west, east, south, north = VIEW
    left, top, wide, high = (west - clouds.WEST) * narrow * unit, (clouds.NORTH - north) * unit, (east - west) * narrow * unit, (north - south) * unit
    bar = 100 / 111.2 * unit
    outline = (WEB / "carte.svg").read_text(encoding="utf-8")
    return (f'<svg class="ciel" viewBox="{left:.1f} {top:.1f} {wide:.1f} {high:.1f}" role="img" aria-label="{escape(label)}">'
            f'<rect class="mer" width="{MAP_WIDTH}" height="{height:.0f}"/>{outline}'
            f'<image href="{picture}" x="{-cell * narrow / 2:.2f}" y="{-cell / 2:.2f}" width="{MAP_WIDTH + cell * narrow:.2f}" '
            f'height="{height + cell:.2f}" preserveAspectRatio="none"/>'
            f'<g class="contour"><use href="#voisins"/><use href="#senegal"/></g>{names}'
            f'<path class="echelle" d="M{left + 9:.1f} {top + 24:.1f}h{bar:.1f}"/><text x="{left + 9:.1f}" y="{top + 19:.1f}">100 km</text></svg>')


def clouds_page(places: list[tuple[str, dict]], sky, picture: str, now: datetime, test: bool = False) -> str:
    """The satellite picture and the places close to a storm cloud."""
    title, description = "Nuages d'orage vus par satellite", "Carte des nuages d'orage au Sénégal et au large."
    if not sky:
        until = now + radio.LIFETIME
        body = f"""{_nav('nuages.html')}
{_hull('Nuages', 'UNKNOWN', words='Image satellite indisponible')}
<main>{_made(now, until)}<p class="manque frais-seul">Les nuages d'orage n'ont pas pu être vérifiés. Un orage peut exister. Revenez plus tard.</p></main>"""
        return _page(title, body, now, until, description, test)
    until, at = min(now + radio.LIFETIME, sky.time + PICTURE_LIFE), clock(sky.time)
    close = sorted(((r["satellite"]["storm"], n) for n, r in places if r["satellite"] and r["satellite"]["storm"]), key=lambda x: (x[0]["km"], x[1]))
    unseen = [n for n, r in places if not r["satellite"]]
    words = (f"Nuages d'orage près de {len(close)} lieu{'x' if len(close) > 1 else ''}" if close
             else "Situation non confirmée" if unseen else "Aucun nuage d'orage vu près de nos lieux")
    level = "ADVISORY" if close else "UNKNOWN" if unseen else "NONE"
    rows = "".join(f'<li><a href="{slug(n)}.html">{escape(n)}<span class="ADVISORY">'
                   + ("tout près" if s["km"] < 10 else f"{s['km']} km, {_direction(s['direction_deg'], 'fr')}") + "</span></a></li>" for s, n in close)
    listed = f'<h2>À moins de 100 km d\'un nuage d\'orage</h2><ul class="lieux">{rows}</ul>' if close else ""
    gap = f'<p class="manque">Non vérifié : {escape(", ".join(unseen))}.</p>' if unseen else ""
    body = f"""{_nav('nuages.html')}
{_hull('Nuages', level, f"<p>Image de {at}</p>", words)}
<main>{_made(now, until)}
<div class="frais-seul">
{_map(sky, picture, f"Carte du Sénégal à {at}. {words}.")}
<ul class="legende"><li class="orage">Nuage d'orage probable</li><li>Autre nuage élevé</li></ul>
<p>Les nuages bas, le vent et les éclairs ne se voient pas sur cette image. Un orage peut se former ou arriver entre deux images : une ligne de grains peut avancer de 50 km en une heure.</p>
{gap}{listed}
<details><summary>Ce que vaut ce signal</summary><p>Un nuage est compté comme orage quand son sommet est à −60 °C ou moins. {CLOUD_TEST}</p>
<p>C'est un signal automatique, non officiel. Il peut manquer un orage.</p></details>
</div></main>"""
    return _page(title, body, now, until, description, test)


def radio_page(entries: list[dict], now: datetime, base: str = "", test: bool = False) -> str:
    """entries: {'script': Script, 'audio': file or None, 'seconds': float, 'kb': int}."""
    parts = []
    for e in entries:
        s, anchor = e["script"], slug(e["script"].title.split(",")[0])
        head = f'<section id="{anchor}" data-fin="{_epoch(s.until)}"><h2>{escape(s.title)}</h2>'
        old = '<p class="manque perime-seul">Ce message a expiré. Ne le diffusez plus. Rechargez la page.</p>'
        if not s.ready:
            parts.append(f'{head}<p class="manque"><b>Pas de message à diffuser :</b> {s.problem}. '
                         "Appelez l'ANACIM avant d'annoncer la météo.</p></section>")
            continue
        link = f"{base}radio.html#{anchor}" if base else ""
        text_link = whatsapp_link(radio.whatsapp_text(s, now, link))
        caption = f"{s.title}. " + ("TEST, ne pas diffuser." if test else f"Ne plus diffuser après {day_clock(s.until)}.")
        use = f"Message de test, à ne pas diffuser. Expire {day_clock(s.until)}." if test else f"À diffuser avant {day_clock(s.until)}."
        audio = ""
        if e.get("audio"):
            direct = whatsapp_link(f"Message audio météo, {caption}\n{base}{e['audio']}") if base else text_link
            audio = (f'<audio controls preload="none" src="{e["audio"]}"></audio>'
                     f'<button class="bouton" type="button" data-audio="{e["audio"]}" data-texte="{escape(caption)}" '
                     f'data-lien="{escape(direct)}">{_WA}<span>Envoyer l\'audio sur WhatsApp</span></button>'
                     f'<p><a href="{e["audio"]}" download>Télécharger l\'audio</a> (MP3, {e["seconds"]:.0f} secondes, {e["kb"]} Ko)</p>')
        lines = "".join(f"<p>{escape(x)}</p>" for x in s.sentences)
        parts.append(f'{head}{old}<div class="frais-seul"><p>{"Données incomplètes, le message le précise" if s.level == "UNKNOWN" else SHORT[s.level]}. {use}</p>{audio}'
                     f'<details{"" if audio else " open"}><summary>Texte à lire à l\'antenne</summary><div class="script">{lines}</div>'
                     f'<a class="bouton second" href="{escape(text_link)}">{_WA}<span>Envoyer le texte sur WhatsApp</span></a></details>'
                     "</div></section>")
    until = min(e["script"].until for e in entries)
    levels = [e["script"].level for e in entries]
    worst = next(x for x in ("WARNING", "ADVISORY", "UNKNOWN", "NONE") if x in levels)
    intro = ("Écoutez les messages et relisez les textes, puis dites-nous ce qu'il faut corriger." if test
             else "Un message par zone, à passer tel quel ou à lire dans la langue de vos auditeurs.")
    intro += " La voix est une voix de synthèse."
    body = f"""{_nav('radio.html')}
{_hull('Pour la radio', worst)}
<main>{_made(now, until)}
<p>{intro}</p>
<div class="frais-seul">{''.join(parts)}</div></main>"""
    return _page("Météo de la mer : messages pour la radio", body, now, until, "Messages audio et textes à lire à l'antenne.", test)


AUDIO_NAME = re.compile(r"^(?:test-)?meteo-[a-z0-9-]+-(\d{4}-\d\d-\d\d-\d\dh\d\d)\.mp3$")


def audio_name(title: str, now: datetime, test: bool = False) -> str:
    """The time is in the file name, so an old recording can be recognised in a WhatsApp chat."""
    return f"{'test-' if test else ''}meteo-{slug(title.split(',')[0])}-{now:%Y-%m-%d-%Hh%M}.mp3"

