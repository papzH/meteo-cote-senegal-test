"""Turns decisions into words (French, English, draft Wolof) and into the JSON schema."""
from __future__ import annotations

from datetime import datetime

from .fuse import _iso
from .model import NAMES

KMH = 1.852

FR = {
    "level": {"NONE": "AUCUNE ALERTE EN COURS", "UNKNOWN": "SITUATION NON CONFIRMÉE",
              "ADVISORY": "PRUDENCE", "WARNING": "ALERTE"},
    "type": {"sea": "Mer dangereuse / houle", "wind": "Vent fort", "storm": "Orage / ligne de grains",
             "rain": "Fortes pluies", "dust": "Poussière", "fog": "Mauvaise visibilité", "heat": "Forte chaleur",
             "cold": "Fraîcheur", "other": "Autre danger"},
    "dirs": ["nord", "nord-est", "est", "sud-est", "sud", "sud-ouest", "ouest", "nord-ouest"],
    "official": "ALERTE OFFICIELLE ANACIM", "auto": "Signal automatique (non officiel)", "none": "indisponible",
    "area_note": {"named in text": "lieu cité dans le texte de l'alerte", "no area given": "zone non précisée"},
    "until": "jusqu'au", "from": "du", "advice": "Consignes",
    "anacim": {
        "CHECKED": "Bulletins ANACIM du jour pris en compte : {docs}.",
        "STALE": "ALERTES ANACIM NON CONFIRMÉES : pas de bulletin en cours de validité ({docs}). "
                 "Une alerte peut exister. Vérifiez auprès de l'ANACIM.",
        "PARTIAL": "ALERTES ANACIM INCOMPLÈTES : une partie n'a pas pu être lue ({detail}). Vérifiez auprès de l'ANACIM.",
        "UNAVAILABLE": "ALERTES ANACIM NON VÉRIFIÉES : site inaccessible. Vérifiez auprès de l'ANACIM."},
    "docs": {"fishing": "pêche artisanale", "daily": "prévision 24 h", "notice": "avis spécial", "manual": "bulletin fourni"},
    "states": {"current": "valable jusqu'au {to}", "upcoming": "à partir du {start}", "expired": "expiré le {to}",
               "unreadable": "illisible", "unavailable": "inaccessible", "none": "aucun"},
    "elsewhere": "Alertes ANACIM ailleurs au Sénégal", "now": "Maintenant", "next": "24 prochaines heures", "sea": "Mer",
    "danger": "Dangers",
    "no_waves": "Hauteur des vagues inconnue : données indisponibles. Ne pas en déduire que la mer est calme.",
    "no_forecast": "Prévision indisponible.", "no_current": "Conditions actuelles indisponibles.",
    "why": {"forecast": "prévision indisponible ou incomplète", "waves": "hauteur des vagues inconnue",
            "anacim": "bulletins ANACIM non confirmés"}, "reason": "Motif",
    "disclaimer": "Outil automatique, ne remplace pas l'ANACIM. Aucune alerte affichée ne veut pas dire que la mer est sans danger.",
    "gap": {"temp_c": "température", "wind_kt": "vent", "visibility_km": "visibilité"},
}
EN = {
    "level": {"NONE": "NO CURRENT ALERT", "UNKNOWN": "SITUATION NOT CONFIRMED", "ADVISORY": "CAUTION", "WARNING": "WARNING"},
    "type": {"sea": "Dangerous sea / swell", "wind": "Strong wind", "storm": "Thunderstorm / squall line",
             "rain": "Heavy rain", "dust": "Dust", "fog": "Poor visibility", "heat": "Extreme heat",
             "cold": "Cold spell", "other": "Other hazard"},
    "dirs": ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"],
    "official": "OFFICIAL ANACIM WARNING", "auto": "Automatic signal (not official)", "none": "unavailable",
    "area_note": {"named in text": "place named in the warning text", "no area given": "area not specified"},
    "until": "until", "from": "from", "advice": "Advice",
    "anacim": {
        "CHECKED": "Today's ANACIM bulletins included: {docs}.",
        "STALE": "ANACIM WARNINGS NOT CONFIRMED: no bulletin currently valid ({docs}). "
                 "A warning may exist. Check with ANACIM.",
        "PARTIAL": "ANACIM WARNINGS INCOMPLETE: part could not be read ({detail}). Check with ANACIM.",
        "UNAVAILABLE": "ANACIM WARNINGS NOT CHECKED: site unreachable. Check with ANACIM."},
    "docs": {"fishing": "artisanal fishing", "daily": "24 h forecast", "notice": "special notice", "manual": "supplied bulletin"},
    "states": {"current": "valid until {to}", "upcoming": "from {start}", "expired": "expired {to}",
               "unreadable": "unreadable", "unavailable": "unreachable", "none": "none"},
    "elsewhere": "ANACIM warnings elsewhere in Senegal", "now": "Now", "next": "Next 24 hours", "sea": "Sea",
    "danger": "Hazards",
    "no_waves": "Wave height unknown: data unavailable. Do not assume the sea is calm.",
    "no_forecast": "Forecast unavailable.", "no_current": "Current conditions unavailable.",
    "why": {"forecast": "forecast unavailable or incomplete", "waves": "wave height unknown",
            "anacim": "ANACIM bulletins not confirmed"}, "reason": "Reason",
    "disclaimer": "Automatic tool, does not replace ANACIM. No alert shown does not mean the sea is free of danger.",
    "gap": {"temp_c": "temperature", "wind_kt": "wind", "visibility_km": "visibility"},
}
LANG = {"fr": FR, "en": EN}

# DRAFT. Not checked by a Wolof speaker. Always printed with the French text, never alone.
WOLOF_DRAFT = {
    "sea": "Géej gi dafa aay. Buleen génn géej.", "wind": "Ngelaw lu bare doole.", "storm": "Dënnu ak melax.",
    "rain": "Taw bu bare.", "dust": "Pënd bu bare.", "fog": "Gis dafa jafe.", "heat": "Tàngoor wu metti.",
    "unknown": "Xibaari ANACIM yi wóoraguñu. Laajleen ANACIM.",
}


def _num(value, lang, digits=1) -> str:
    text = f"{value:.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",") if lang == "fr" else text


def _when(moment, lang) -> str:
    if isinstance(moment, str):
        moment = datetime.strptime(moment, "%Y-%m-%dT%H:%MZ")
    if moment is None:
        return "?"
    return moment.strftime("%d/%m/%Y à %Hh%M" if lang == "fr" else "%d %b %Y %H:%M")


def _hour(stamp, lang) -> str:
    moment = datetime.strptime(stamp, "%Y-%m-%dT%H:%MZ")
    return moment.strftime("le %d/%m vers %Hh" if lang == "fr" else "on %d %b around %H:00")


def _direction(degrees, lang) -> str:
    return LANG[lang]["dirs"][round(degrees / 45) % 8]


def _wind(knots, lang) -> str:
    return f"{_num(knots, lang, 0)} {'nœuds' if lang == 'fr' else 'kt'} ({_num(knots * KMH, lang, 0)} km/h)"


def current_text(r, lang) -> str:
    c, fr = r["current"], lang == "fr"
    o = r["observation"]
    station = f"{o.station} ({o.icao}, {_num(o.distance_km, lang, 0)} km, {o.time:%H:%M} UTC)" if o else ""
    trend = ""
    if o and c["basis"] in ("model", "none") and o.temp_c is not None and o.wind_kt is not None:
        trend = (f" Tendance régionale à {station} : " if fr else f" Regional trend at {station}: ")
        trend += f"{_num(o.temp_c, lang)} °C, {_wind(o.wind_kt, lang)}."
    if c["temp_c"] is None and c["wind_kt"] is None:
        return LANG[lang]["no_current"] + trend
    parts = []
    if c["temp_c"] is not None:
        parts.append(f"{_num(c['temp_c'], lang)} °C")
    if c["wind_kt"] is not None:
        wind = ("vent " if fr else "wind ") + _wind(c["wind_kt"], lang)
        if c["wind_dir"] is not None and c["wind_kt"] >= 3:
            wind += (", de secteur " if fr else ", from the ") + _direction(c["wind_dir"], lang)
        parts.append(wind)
    if c["visibility_km"] is not None:
        more = c["visibility_km"] >= 10
        vis = ("plus de 10" if fr else "over 10") if more else _num(c["visibility_km"], lang)
        parts.append(f"{'visibilité' if fr else 'visibility'} {vis} km")
    basis = {
        "METAR": f"mesuré à {station}" if fr else f"measured at {station}",
        "blend": f"mesure de {station} combinée au modèle" if fr else f"{station} blended with the model",
        "model": "estimation du modèle, pas de mesure proche" if fr else "model estimate, no measurement nearby",
    }[c["basis"]]
    return f"{', '.join(parts)}. Source{' :' if fr else ':'} {basis}." + trend


def next_text(r, lang) -> str:
    n, fr = r["next_24h"], lang == "fr"
    if not n:
        return LANG[lang]["no_forecast"]
    out = []
    if n["temp_max_c"] is not None:
        a, b = _num(n["temp_min_c"], lang, 0), _num(n["temp_max_c"], lang, 0)
        out.append(f"Températures de {a} à {b} °C." if fr else f"Temperatures {a} to {b} °C.")
    if n["wind_max_kt"] is not None:
        text = ("Vent maximal " if fr else "Strongest wind ") + _wind(n["wind_max_kt"], lang)
        text += " " + _hour(n["wind_max_kt_at"], lang)
        if n["gust_max_kt"] is not None:
            text += (", rafales " if fr else ", gusts ") + _wind(n["gust_max_kt"], lang)
        out.append(text + ".")
    if n["rain_mm"] is not None:
        dry = n["rain_mm"] < 0.1 and (n["rain_prob_max"] or 0) < 20
        if dry:
            out.append("Pas de pluie prévue par le modèle." if fr else "The model shows no rain.")
        else:
            text = f"Pluie : {_num(n['rain_mm'], lang)} mm" if fr else f"Rain: {_num(n['rain_mm'], lang)} mm"
            if n["rain_prob_max"] is not None:
                text += f" ({'probabilité maximale' if fr else 'highest probability'} {_num(n['rain_prob_max'], lang, 0)} %)"
            out.append(text + ".")
    if n["storm_from"]:
        out.append((f"Orages possibles {_hour(n['storm_from'], lang)}." if fr
                    else f"Thunderstorms possible {_hour(n['storm_from'], lang)}."))
    if n["visibility_min_km"] is not None and n["visibility_min_km"] < 5:
        out.append(f"{'Visibilité minimale' if fr else 'Lowest visibility'} {_num(n['visibility_min_km'], lang)} km.")
    return " ".join(out) or LANG[lang]["no_forecast"]


def sea_text(r, lang) -> str:
    if not r["place"].marine:
        return ""
    s, fr = r["sea"], lang == "fr"
    if not s:
        return LANG[lang]["no_waves"]
    text = ""
    if s["wave_now_m"] is not None:
        text = f"Vagues {_num(s['wave_now_m'], lang)} m maintenant. " if fr else f"Waves {_num(s['wave_now_m'], lang)} m now. "
    text += (f"Maximum {_num(s['wave_max_m'], lang)} m " if fr else f"Highest {_num(s['wave_max_m'], lang)} m ")
    text += _hour(s["wave_max_at"], lang)
    if s["direction_deg"] is not None:
        text += (", venant du secteur " if fr else ", from the ") + _direction(s["direction_deg"], lang)
    if s["period_s"] is not None:
        text += f", {'période' if fr else 'period'} {s['period_s']} s"
    text += "."
    if "waves" in r["missing"]:
        text += (" Données de vagues incomplètes." if fr else " Wave data incomplete.")
    return text


def hazard_text(r, lang) -> str:
    t = LANG[lang]
    parts = [f"{t['type'][h['type']]} ({'ANACIM' if h['official'] else t['auto'].lower()})" for h in r["hazards"]]
    return "; ".join(dict.fromkeys(parts)) + "." if parts else ""


def anacim_text(r, lang) -> str:
    a, t = r["anacim"], LANG[lang]
    docs = [f"{t['docs'][d.name]} ({t['states'][d.state].format(to=_when(d.valid_to, lang), start=_when(d.valid_from, lang))})"
            for d in a.docs if d.state != "none"]
    return t["anacim"][a.status].format(docs=", ".join(docs) or "?", detail=a.detail)


def _how_far(h, lang) -> str:
    if h["km"] < 10:
        return "au-dessus ou tout près" if lang == "fr" else "overhead or very near"
    where = _direction(h["direction_deg"], lang)
    if lang == "fr":
        to = "à l'" if where in ("est", "ouest") else "au "
        return f"à {h['km']} km {to}{where}"
    return f"{h['km']} km to the {where}"


def storm_cloud(h, lang) -> str:
    """'nuages d'orage vus par satellite, à 35 km à l'est', for a storm the satellite shows."""
    return f"{'nuages d' + chr(39) + 'orage vus par satellite' if lang == 'fr' else 'storm clouds seen by satellite'}, {_how_far(h, lang)}"


def satellite_text(r, lang) -> str:
    """Never reassuring: seeing no storm cloud says nothing about the next hour."""
    sky, fr = r["satellite"], lang == "fr"
    if not sky:
        return ("Image satellite indisponible : les nuages d'orage n'ont pas pu être vérifiés." if fr
                else "No satellite picture: storm clouds could not be checked.")
    head = f"Satellite, {sky['time']:%H:%M} UTC{' :' if fr else ':'} "
    if sky["storm"]:
        return head + ("nuages d'orage " if fr else "storm clouds ") + _how_far(sky["storm"], lang) + "."
    return head + ("aucun nuage d'orage vu à moins de 100 km. Un orage peut se former en moins d'une heure." if fr
                   else "no storm cloud seen within 100 km. A storm can form in less than an hour.")


def models_text(h, lang) -> str:
    """How many models say so: ', 3 modèles sur 6'."""
    if h["official"] or h["source"] != "model" or not h.get("of"):
        return ""
    names, fr = [NAMES.get(m, m) for m in h["models"]], lang == "fr"
    if not names:
        return ", corrigé avec la mesure de l'aéroport" if fr else ", corrected with the airport measurement"
    if h["of"] == 1:
        return f", {names[0]}"
    if len(names) == 1:
        return f", un seul modèle sur {h['of']} : {names[0]}" if fr else f", only one model out of {h['of']}: {names[0]}"
    return f", {len(names)} modèles sur {h['of']}" if fr else f", {len(names)} models out of {h['of']}"


def notes(r, lang) -> str:
    t, fr, out = LANG[lang], lang == "fr", []
    if r["anacim_only"]:
        kinds = ", ".join(t["type"][k].lower() for k in r["anacim_only"])
        out.append(f"L'ANACIM alerte sur : {kinds}. Le modèle ne le montre pas. Suivez l'ANACIM." if fr
                   else f"ANACIM warns of: {kinds}. The model does not show it. Follow ANACIM.")
    if r["auto_only"]:
        kinds = ", ".join(t["type"][k].lower() for k in r["auto_only"])
        out.append(f"Signalé par les données automatiques mais pas par l'ANACIM : {kinds}." if fr
                   else f"Shown by automatic data but not by ANACIM: {kinds}.")
    for s in r["spread"]:
        low, high = ((f"{_num(s[k] * KMH, lang, 0)}" if s["what"] == "wind_kt" else _num(s[k], lang)) for k in ("low", "high"))
        name, unit = {"wave_m": ("vagues", "waves"), "wind_kt": ("vent", "wind"), "rain_mm": ("pluie", "rain")}[s["what"]], \
            {"wave_m": "m", "wind_kt": "km/h", "rain_mm": "mm"}[s["what"]]
        out.append(f"Les modèles ne sont pas d'accord sur 24 heures, {name[0]} : de {low} à {high} {unit}." if fr
                   else f"The models disagree over 24 hours, {name[1]}: from {low} to {high} {unit}.")
    units = {"temp_c": "°C", "wind_kt": "nœuds" if fr else "kt", "visibility_km": "km"}
    for g in r["gaps"]:
        name, unit = t["gap"][g["what"]], units[g["what"]]
        a, b = _num(g["metar"], lang), _num(g["model"], lang)
        out.append(f"Écart de {name} : mesure {a} {unit}, modèle {b} {unit}." if fr
                   else f"Difference in {name}: measured {a} {unit}, model {b} {unit}.")
    return " ".join(out)


def template_summary(r, lang) -> dict:
    return {"current_conditions": current_text(r, lang), "next_24h": next_text(r, lang),
            "local_hazard_note": " ".join(filter(None, [hazard_text(r, lang), sea_text(r, lang)]))}


def to_json(r, lang, summary, writer) -> dict:
    p, a, o = r["place"], r["anacim"], r["observation"]
    return {
        "location": p.name, "coordinates": f"{p.lat}, {p.lon}", "anacim_zone": p.coast or p.region,
        "alert_level": r["alert_level"],
        "active_hazards": list(dict.fromkeys(LANG[lang]["type"][h["type"]] for h in r["hazards"])),
        "model_anacim_alignment": r["alignment"], "discrepancy_notes": notes(r, lang) or "None",
        "forecast_summary": summary, "hazards": r["hazards"],
        "anacim_status": {"status": a.status, "updated": _iso(a.updated), "source": a.source, "message": anacim_text(r, lang),
                          "bulletins": [{"name": d.name, "state": d.state, "valid_from": _iso(d.valid_from),
                                         "valid_to": _iso(d.valid_to), "title": d.title, "detail": d.detail} for d in a.docs],
                          "elsewhere": [{"headline": e.headline, "area": e.area, "expires": _iso(e.expires)} for e in a.elsewhere]},
        "satellite": r["satellite"] and {**r["satellite"], "time": _iso(r["satellite"]["time"])},
        "current": r["current"], "next_24h": r["next_24h"], "sea": r["sea"],
        "hourly": [{**h, "time": _iso(h["time"]), "signals": {k: v[0] for k, v in h["signals"].items()}} for h in r["hours"]],
        "models": {NAMES[m]: v for m, v in r["models"].items()},
        "sources": {"metar": {"icao": o.icao, "distance_km": o.distance_km, "time": _iso(o.time), "raw": o.raw} if o else None,
                    "forecast": [NAMES[m] for m in r["models"]], "summary_written_by": writer},
        "missing": r["missing"], "errors": r["errors"], "generated_at": _iso(r["now"]), "language": lang,
        "disclaimer": LANG[lang]["disclaimer"],
    }


def _official_lines(r, lang):
    t, seen, out = LANG[lang], set(), []
    for h in (h for h in r["hazards"] if h["official"]):
        key = (h["headline"], h["description"])
        if key in seen:
            continue
        seen.add(key)
        out.append(f"!! {t['official']} : {h['headline']}")
        if h["expires"]:
            out.append(f"   {t['from'].capitalize()} {_when(h['onset'], lang)} {t['until']} {_when(h['expires'], lang)} UTC")
        area = h["area"]
        if h["match"] in t["area_note"]:
            area = f"{area} ({t['area_note'][h['match']]})" if area else t["area_note"][h["match"]]
        if area:
            out.append(f"   Zone : {area}")
        if h["description"]:
            out.append("   " + " ".join(h["description"].split()))
        if h["instruction"]:
            out.append(f"   {t['advice']} : " + " ".join(h["instruction"].split()))
    return out


def to_text(r, lang, summary) -> str:
    """Warnings first, always written by code. `lang` 'wo' is draft Wolof above the French text."""
    wolof, lang = lang == "wo", "fr" if lang == "wo" else lang
    t, p = LANG[lang], r["place"]
    ns = f"{abs(p.lat):.2f}° N, {abs(p.lon):.2f}° {'O' if lang == 'fr' else 'W'}"
    out = [f"{p.name} ({ns}), {_when(r['now'], lang)} UTC"]
    if p.note and lang == "fr":
        out.append(p.note)
    out += ["", f"=== {t['level'][r['alert_level']]} ==="]
    if r["alert_level"] == "UNKNOWN":
        out.append(f"{t['reason']} : " + ", ".join(t["why"][m] for m in r["missing"] if m in t["why"]) + ".")
    if wolof:
        words = [WOLOF_DRAFT[k] for k in dict.fromkeys(h["type"] for h in r["hazards"]) if k in WOLOF_DRAFT]
        if r["anacim"].status != "CHECKED":
            words.append(WOLOF_DRAFT["unknown"])
        out += ["[Wolof : brouillon non vérifié, le texte français fait foi]"] + words
    out += _official_lines(r, lang)
    for h in (h for h in r["hazards"] if not h["official"]):
        if h["source"] == "satellite":
            out.append(f"!  {t['level'][h['level']].capitalize()} : {storm_cloud(h, lang)}. {t['auto']}.")
            continue
        value = "" if h["value"] is None else f" {_wind(h['value'], lang) if h['unit'] == 'kt' else _num(h['value'], lang) + ' ' + h['unit']}"
        when = f", {_hour(h['at'], lang)}" if h["at"] else ""
        if h.get("starts") and h["starts"] != h["at"]:
            when = (f" au maximum {_hour(h['at'], lang)}, seuil atteint dès {_hour(h['starts'], lang)}" if lang == "fr"
                    else f" at its peak {_hour(h['at'], lang)}, threshold reached {_hour(h['starts'], lang)}")
        out.append(f"!  {t['level'][h['level']].capitalize()} : {t['type'][h['type']]}{value}{when}. {t['auto']}{models_text(h, lang)}.")
    out.append(anacim_text(r, lang))
    out.append("")
    if p.marine:
        out.append(f"{t['sea']} : {sea_text(r, lang)}")
    out += [f"{t['now']} : {summary['current_conditions']}", satellite_text(r, lang),
            f"{t['next']} : {summary['next_24h']}"]
    if notes(r, lang):
        out.append(("À noter" if lang == "fr" else "Note") + f" : {notes(r, lang)}")
    if r["anacim"].elsewhere:
        out.append(f"{t['elsewhere']} : " + "; ".join(e.headline for e in r["anacim"].elsewhere) + ".")
    out += ["", t["disclaimer"]]
    text = "\n".join(out)
    return text if lang == "fr" else text.replace(" : ", ": ")
