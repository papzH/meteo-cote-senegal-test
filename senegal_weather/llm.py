"""Optional: a local Ollama model rewrites the summary in warmer language.

It never sees or sets the alert level, and its text is thrown away if it fails any check."""
from __future__ import annotations

import json
import re
import urllib.request

from .places import norm

URL = "http://127.0.0.1:11434/api/chat"
FIELDS = ("current_conditions", "next_24h", "local_hazard_note")
SCHEMA = {"type": "object", "properties": {f: {"type": "string"} for f in FIELDS}, "required": list(FIELDS)}
PROMPT = {
    "fr": "Tu réécris des textes météo pour le grand public et les pêcheurs du Sénégal, en français simple. "
          "Garde les mêmes trois champs JSON, une à trois phrases chacun. Utilise uniquement les faits et les nombres "
          "fournis, sans les modifier, les arrondir ni les convertir. N'ajoute aucun conseil. Ne dis jamais que c'est sûr, "
          "calme ou sans danger. Ne parle pas d'absence d'alerte. Garde tous les dangers cités. Réponds seulement en JSON.",
    "en": "You rewrite weather texts for the public and fishers in Senegal, in plain English. Keep the same three JSON "
          "fields, one to three sentences each. Use only the facts and numbers given, without changing, rounding or "
          "converting them. Add no advice. Never say it is safe, calm or free of danger. Do not mention an absence of "
          "alerts. Keep every hazard mentioned. Answer with JSON only.",
}
_REASSURING = (r"\b(?:sans (?:aucun )?(?:danger|risque)|aucun (?:danger|risque)|pas (?:de |d )?(?:danger|risque|alerte|probleme)"
               r"\w*|aucune alerte|en (?:toute )?securite|surs?|sures?|calmes?|favorables?|ideal\w*|parfait\w*|safe\w*|"
               r"no (?:danger|risk|alert|warning|hazard)s?|risk free|perfect|favou?rable)\b")


class Rejected(Exception):
    pass


def _numbers(text: str) -> set[float]:
    return {float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?", text)}


def check(answer: str, facts: dict) -> dict:
    try:
        data = json.loads(answer)
    except (TypeError, ValueError) as exc:
        raise Rejected("invalid JSON") from exc
    if not isinstance(data, dict) or not all(isinstance(data.get(f), str) for f in FIELDS):
        raise Rejected("missing fields")
    result = {f: data[f].strip() for f in FIELDS}
    for f in FIELDS:  # field by field, so a wave height cannot turn up as a temperature
        if bool(result[f]) != bool(facts[f]) or len(result[f]) > 900:
            raise Rejected(f"{f}: empty or too long")
        extra = _numbers(result[f]) - _numbers(facts[f])
        if extra:
            raise Rejected(f"{f}: number not in the data: {sorted(extra)}")
        if _numbers(facts[f]) and not _numbers(result[f]):
            raise Rejected(f"{f}: numbers dropped")
        if re.search(_REASSURING, norm(result[f])):
            raise Rejected(f"{f}: reassuring wording")
    return result


def _ask(model: str, lang: str, facts: dict) -> str:
    body = json.dumps({"model": model, "stream": False, "format": SCHEMA, "options": {"temperature": 0.2}, "messages": [
        {"role": "system", "content": PROMPT[lang]},
        {"role": "user", "content": json.dumps(facts, ensure_ascii=False)}]}).encode()
    request = urllib.request.Request(URL, body, {"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # local only, skip any proxy
    with opener.open(request, timeout=90) as response:
        return json.loads(response.read(200_000))["message"]["content"]


def summarize(facts: dict, lang: str, model: str | None, ask=_ask) -> tuple[dict, str]:
    """Return (summary, who wrote it). Falls back to the template on any problem."""
    if not model:
        return facts, "template"
    try:
        return check(ask(model, lang, facts), facts), model
    except Rejected as exc:
        return facts, f"template ({model} rejected: {exc})"
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return facts, f"template ({model} unavailable: {type(exc).__name__})"
