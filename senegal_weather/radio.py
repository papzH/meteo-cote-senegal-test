"""Short scripts to read on air or turn into a voice message, one per stretch of coast.

A recording keeps circulating, so every script says when it was made and when to stop using it, at the
start and again at the end. Built by code from checked facts, never by the LLM."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from .render import KMH
from .words import date, join, moment, say_clock, say_day_clock, say_metres

LIFETIME = timedelta(hours=3)
_FLAG = re.compile(r"^(.+?) : (risque (?:très )?élevé) \((.+)\)$")
_SUBJECT = {"Houle": "pour la houle", "Vent": "pour le vent", "Visibilité": "pour la visibilité",
            "Phénomènes significatifs": "de phénomènes météo dangereux"}


@dataclass
class Script:
    title: str
    sentences: list[str]
    until: datetime
    level: str
    problem: str = ""  # why this must not be broadcast
    test: bool = False

    @property
    def ready(self) -> bool:
        return not self.problem

    @property
    def text(self) -> str:
        return "\n".join(self.sentences)


def expiry(results, now) -> datetime:
    ends = [d.valid_to for r in results for d in r["anacim"].docs
            if d.state == "current" and d.name in ("fishing", "daily") and d.valid_to]
    return min([now + LIFETIME, *ends])


def _official(results) -> list[str]:
    found = {}
    for r in results:
        for h in r["hazards"]:
            if h["official"]:
                found.setdefault(h["headline"], (h, []))[1].append(r["place"].name)
    out = []
    for headline, (h, names) in found.items():
        names = list(dict.fromkeys(names))
        where = "" if len(names) == len(results) else f" Lieux concernés : {join(names)}."
        flag = _FLAG.match(headline)
        if flag:
            north = ", au nord de Saint-Louis" if flag[3] == "Cap Timiris" else ""
            out.append(f"L'ANACIM signale un {flag[2]} {_SUBJECT[flag[1]]}{north}.{where}")
        else:
            end = f", jusqu'à {say_day_clock(h['expires'])}" if h["expires"] else ""
            if h["onset"] and moment(h["onset"]).replace(tzinfo=None) > results[0]["now"].replace(tzinfo=None):
                end = f", à partir de {say_day_clock(h['onset'])}{end}"
            words = " ".join(headline.split()).rstrip(".")
            words = words.capitalize() if words.isupper() else words  # capitals would be spelled out by the voice
            out.append(f"L'ANACIM a publié ceci : {words}{end}.{where}")
    return list(dict.fromkeys(out))


def _automatic(results) -> list[str]:
    groups = {}
    for r in results:
        for h in r["hazards"]:
            if not h["official"]:
                groups.setdefault("satellite" if h["source"] == "satellite" else h["type"], []).append((h, r["place"].name))
    out = []
    for kind, found in groups.items():
        worst = max((h for h, _ in found), key=lambda h: (h["level"] == "WARNING", not h.get("alone"), h["value"] or 0))
        starts = [h.get("starts") or h["at"] for h, _ in found if h["source"] == "model" and (h.get("starts") or h["at"])]
        since = f", à partir de {say_day_clock(min(starts)).replace(' à ', ' vers ')}" if starts else ""
        seen = worst["source"] != "model"
        kmh = f"{(worst['value'] or 0) * KMH:.0f} kilomètres à l'heure"
        names = list(dict.fromkeys(n for _, n in found))
        where = "sur toute la zone" if len(names) == len(results) > 1 else f"à {join(names)}"
        wind = "Rafales" if worst.get("gusts") else "Vent"
        since += ", selon un seul modèle de prévision" if worst.get("alone") else ""
        out.append({
            "sea": lambda: f"Vagues jusqu'à {say_metres(worst['value'])}, {where}{since}.",
            "wind": lambda: f"{wind} jusqu'à {kmh}, {where}{'' if seen else since}.",
            "storm": lambda: f"Orage observé : {join(names)}." if seen else f"Orages possibles {where}{since}.",
            "satellite": lambda: (f"Nuages d'orage vus par satellite à {say_clock(worst['at'])}, à moins de 100 kilomètres"
                                  + (" de tous les lieux de cette zone." if len(names) == len(results) > 1
                                     else f". Lieux concernés : {join(names)}.")),
            "rain": lambda: f"Fortes pluies possibles, environ {worst['value']:.0f} millimètres, {where}.",
            "fog": lambda: f"Mauvaise visibilité, moins d'un kilomètre, {where}.",
            "dust": lambda: f"Poussière et mauvaise visibilité, moins d'un kilomètre, {where}.",
            "heat": lambda: f"Forte chaleur, jusqu'à {worst['value']:.0f} degrés, {where}{since}.",
        }[kind]())
    return out


def _extremes(results, section, key):
    values = [(r[section][key], r["place"].name) for r in results if r[section] and r[section][key] is not None]
    return (min(values), max(values)) if values else (None, None)


def _conditions(results, marine) -> list[str]:
    out = []
    warned = {h["type"] for r in results for h in r["hazards"] if not h["official"]}
    if marine and "sea" not in warned:  # otherwise the warning has just given the height
        low, high = _extremes(results, "sea", "wave_max_m")
        if high is None:
            out.append("La hauteur des vagues n'est pas connue. Cela ne veut pas dire que la mer est calme.")
        elif say_metres(low[0]) == say_metres(high[0]):
            out.append(f"Vagues : au maximum {say_metres(high[0])} dans les prochaines 24 heures.")
        else:
            out.append(f"Vagues, au maximum dans les prochaines 24 heures : {say_metres(high[0])} à {high[1]}, "
                       f"{say_metres(low[0])} à {low[1]}.")
    elif not marine:
        low, high = _extremes(results, "next_24h", "temp_max_c")
        if high:
            out.append(f"Températures maximales : {high[0]:.0f} degrés à {high[1]}, {low[0]:.0f} degrés à {low[1]}.")
    if marine and any(r["sea"] for r in results) and any("waves" in r["missing"] for r in results):
        out.append("Les données de vagues sont incomplètes.")
    calm, wind = _extremes(results, "next_24h", "wind_max_kt")
    if wind and "wind" not in warned:
        out.append(f"Vent : au maximum {wind[0] * KMH:.0f} kilomètres à l'heure"
                   + (f", à {wind[1]}." if wind[0] != calm[0] else "."))
    if any("forecast" in r["missing"] for r in results):
        out.append("La prévision du vent et des orages n'est pas disponible pour le moment." if not wind
                   else "La prévision est incomplète pour certains lieux.")
    return out


def _anacim(results, marine) -> list[str]:
    if any(r["anacim"].status != "CHECKED" for r in results):
        return ["Attention, les bulletins de l'ANACIM n'ont pas pu être confirmés. Une alerte peut exister."]
    if not marine or _official(results):
        return []
    ends = [d for r in results for d in r["anacim"].docs if d.name == "fishing" and d.flags]
    if ends and all(c == "green" for d in ends for c in d.flags.values()):
        return [f"Bulletin pêche de l'ANACIM, valable jusqu'à {say_day_clock(ends[0].valid_to)} : pas de vigilance "
                "particulière pour la houle, le vent, la visibilité et les phénomènes significatifs."]
    return []


TEST = "Ceci est un test. Ne diffusez pas ce message."


def write(title: str, results: list[dict], now: datetime, test: bool = False) -> Script:
    marine = results[0]["place"].marine
    official, automatic = _official(results), _automatic(results)
    confirmed = all(r["anacim"].status == "CHECKED" for r in results)
    until = expiry(results, now)
    stop = f"Ne plus le diffuser après {say_day_clock(until).replace(' à ', ' ') if until.date() != now.date() else say_clock(until)}."
    levels = [r["alert_level"] for r in results]
    level = next(x for x in ("WARNING", "ADVISORY", "UNKNOWN", "NONE") if x in levels)

    body = []
    if official or automatic:
        body.append("Attention, danger." if level == "WARNING" else "Prudence.")
        body += official
        if automatic:
            body.append("Nos données automatiques, qui ne sont pas un avis officiel, indiquent ceci.")
            body += automatic
    body += _anacim(results, marine) + _conditions(results, marine)
    if official or automatic:
        body.append("Nous répétons.")
        body += (official + automatic)[:3]
    kind = "de la mer" if marine else "du jour"
    sentences = [
        f"Message automatique. Météo {kind}, {title}.",
        f"Message établi {date(now)} à {say_clock(now)}. {stop}", *body,
        "Ce message ne remplace pas l'ANACIM." + (" Avant de partir en mer, vérifiez son dernier bulletin." if marine else ""),
        f"Fin du message établi {say_day_clock(now)}. {stop}"]
    if test:  # at both ends, so that a cut or forwarded recording still says it
        sentences = [TEST, *sentences, TEST]
    known = any((r["sea"] and r["sea"]["wave_max_m"] is not None)
                or (r["next_24h"] and r["next_24h"]["wind_max_kt"] is not None) for r in results)
    problem = ("" if official or automatic else "les bulletins de l'ANACIM ne sont pas confirmés" if not confirmed
               else "" if known else "la prévision n'est pas disponible")
    return Script(title, sentences, until, level, problem, test)


def whatsapp_text(script: Script, now: datetime, url: str = "") -> str:
    head = {"WARNING": "⚠️ *ALERTE*", "ADVISORY": "⚠️ *Prudence*"}.get(script.level, "*Message météo*")
    head = f"*TEST, NE PAS DIFFUSER*\n{head}" if script.test else head
    text = f"{head}, {script.title}\n\n{script.text}"
    return text + (f"\n\nDernière version : {url}" if url else "")
