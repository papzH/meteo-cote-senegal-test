"""Static pages: one per port or town, a list of places, and the radio page. No LLM text here."""
from __future__ import annotations

import re
import urllib.parse
from datetime import datetime
from html import escape
from pathlib import Path

from . import radio
from .fuse import GUST_WARNING_KT, WAVE_ADVISORY_M, WAVE_WARNING_M, WIND_ADVISORY_KT
from .places import norm
from .render import FR, KMH, _num, current_text, next_text, notes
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
<p>Page indépendante, qui n'est pas un site de l'ANACIM. Sources : ANACIM, Open-Meteo, observations des aéroports (NOAA).
Lieux : GeoNames. Voix de synthèse : Piper, corpus SIWIS (CC BY 4.0). Heures du Sénégal (GMT).</p>
</footer>
<script src="page.js"></script>
</body>
</html>
"""


def _nav(here: str = "") -> str:
    links = [("index.html", "Tous les lieux"), ("radio.html", "Pour la radio")]
    return '<nav class="haut">' + "".join(f'<a href="{u}">{t}</a>' for u, t in links if u != here) + "</nav>"


def _hull(title: str, level: str, extra: str = "") -> str:
    return (f'<header class="coque frais-seul {level}"><div class="bord"><div><h1>{escape(title)}</h1>'
            f'<p class="niveau">{LEVEL[level]}</p>{extra}</div></div>{_HULL}</header>'
            f'<header class="coque perime-seul PERIME"><div class="bord"><div><h1>{escape(title)}</h1>'
            f'<p class="niveau">Page trop ancienne</p><p>Ne vous y fiez pas. Connectez-vous et rechargez la page.</p>'
            f"</div></div>{_HULL}</header>")


def _made(now: datetime, until: datetime) -> str:
    return (f'<p class="etabli">Établi {date(now)} à {clock(now)}. Les données changent : rouvrez la page avant de partir.</p>'
            f'<noscript><p class="manque">Regardez bien l\'heure ci-dessus. Après {day_clock(until)}, '
            "ne vous fiez plus à cette page.</p></noscript>")


def _signal(h) -> str:
    """An automatic warning in a few words: 'Rafales : jusqu'à 67 km/h'."""
    gusts = h["type"] == "wind" and h["level"] == "WARNING"  # that level is set by gusts, not by the mean wind
    name = "Rafales" if gusts else "Vagues" if h["type"] == "sea" else FR["type"][h["type"]]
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
            origin = "prévision automatique" if h["source"] == "model" else f"mesure de l'aéroport {escape(h['source'])}"
            lines.append(f'<p class="source">Signal automatique, non officiel ({origin}).</p>')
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


def _cell(value, text, red=None, yellow=None) -> str:
    if value is None:
        return "<td>?</td>"
    style = "r" if red is not None and value >= red else "j" if yellow is not None and value >= yellow else ""
    return f'<td class="{style}">{text}</td>' if style else f"<td>{text}</td>"


def _table(r) -> str:
    marine, rows = r["place"].marine, []
    has = {k: any(b[k] is not None for b in r["blocks"]) for k in ("wave_m", "wind_kt", "gust_kt")}
    if not any(has.values()):
        return ""
    has["wave_m"] = has["wave_m"] and marine
    day = None
    for b in r["blocks"]:
        begin, end = b["from"], b["to"]
        label = f"{begin.hour} à {clock(end)}"
        if begin.date() != day:
            day, label = begin.date(), f"<b>{date(begin).split()[0].capitalize()}</b><br>{label}"
        cells = [f'<th scope="row">{label}{" (orage possible)" if b["storm"] else ""}</th>']
        if has["wave_m"]:
            cells.append(_cell(b["wave_m"], b["wave_m"] is not None and f"{_num(b['wave_m'], 'fr')} m", WAVE_WARNING_M, WAVE_ADVISORY_M))
        if has["wind_kt"]:
            cells.append(_cell(b["wind_kt"], b["wind_kt"] is not None and f"{b['wind_kt'] * KMH:.0f}", None, WIND_ADVISORY_KT))
        if has["gust_kt"]:
            cells.append(_cell(b["gust_kt"], b["gust_kt"] is not None and f"{b['gust_kt'] * KMH:.0f}", GUST_WARNING_KT))
        rows.append(f"<tr>{''.join(cells)}</tr>")
    heads = [t for k, t in (("wave_m", "Vagues"), ("wind_kt", "Vent km/h"), ("gust_kt", "Rafales km/h")) if has[k]]
    windy = has["wind_kt"] or has["gust_kt"]
    title = " et ".join(t for t, shown in (("vagues", has["wave_m"]), ("vent", windy)) if shown).capitalize()
    yellow = [f"vagues de {_num(WAVE_ADVISORY_M, 'fr')} m"] * has["wave_m"] + [f"vent de {WIND_ADVISORY_KT * KMH:.0f} km/h"] * windy
    red = [f"vagues de {_num(WAVE_WARNING_M, 'fr')} m"] * has["wave_m"] + [f"rafales de {GUST_WARNING_KT * KMH:.0f} km/h"] * windy
    return (f'<h2>{title} sur 24 heures</h2><table><thead><tr><th scope="col">Heures</th>'
            + "".join(f'<th scope="col">{h}</th>' for h in heads) + f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
            f'<p class="petit">Le chiffre le plus fort de chaque tranche de 3 heures. Jaune à partir de {" ou ".join(yellow)}, '
            f'rouge à partir de {" ou ".join(red)}.</p>')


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
            line = _signal(h) + (f", à partir de {day_clock(begin)}" if begin and h["source"] == "model" else "") + " (automatique, non officiel)"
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
               test: bool = False) -> str:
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
{_warnings(r)}{_gaps(r)}{_flags(r)}{_table(r)}{listen}
<h2>Maintenant</h2><p>{escape(current_text(r, 'fr'))}</p>
{f"<h2>24 prochaines heures</h2><p>{escape(next_text(r, 'fr'))}</p>" if r['next_24h'] else ''}
{f"<h2>À noter</h2><p>{escape(remark)}</p>" if remark else ''}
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

