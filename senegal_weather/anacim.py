"""Official ANACIM warnings: the public CAP feed, or bulletin text pasted by the operator."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from .net import SourceError, get
from .places import Place, haversine_km, in_polygon, load_places, norm, segment_distance_km

FEED_URL = "https://cap-sources.s3.amazonaws.com/sn-anacim-fr/rss.xml"
FRESH = timedelta(hours=48)
BULLETIN_FRESH = timedelta(hours=24)
BUFFER_KM = 10
MAX_ITEMS = 60

# Patterns run on norm()-alised text (no accents, no punctuation). Heat comes first and is
# removed, because ANACIM's "vagues de chaleur" are not waves.
_HEAT = r"vagues? de chaleur|canicules?|fortes? chaleurs?|chaleur (?:extreme|intense)|heat ?wave"
_TYPES = {
    "sea": r"houles?|haute mer|vagues?|swell|waves?|mer (?:tres )?(?:agitee|forte|houleuse|dangereuse)|^mer$",
    "wind": r"vents? (?:tres |assez )?(?:forts?|violents?)|forts? vents?|rafales?|intensite (?:\w+ a )?(?:assez |tres )?forte|strong winds?|tempetes?",
    "storm": r"orages?|orageu\w+|lignes? de grains?|tornades?|thunderstorms?|squalls?",
    "rain": r"pluies?|pluvi\w+|inondations?|rain|floods?",
    "dust": r"poussieres?|dust|vents? de sable",
    "fog": r"brouillards?|brumes?|fog",
    "cold": r"fraicheur|froid|cold",
}
# A routine bulletin mentions swell or rain every day; only alarming wording counts there.
_BULLETIN_TYPES = {
    "sea": r"houles?(?: \w+){0,4} danger\w+|fortes? houles?|houles? (?:tres )?fortes?|haute mer"
           r"|mer (?:tres )?(?:agitee|forte|houleuse|dangereuse)|vagues? dangereuses?",
    "wind": _TYPES["wind"],
    "storm": _TYPES["storm"],
    "rain": r"(?:fortes?|grosses?) (?:pluies?|precipitations?)|pluies? (?:\w+ a )?(?:tres |assez )?"
            r"(?:fortes?|intenses?|extremes?|diluviennes?|abondantes?)|inondations?",
    "dust": r"poussieres?|vents? de sable",
    "fog": r"brouillards?|brumes? (?:epaisses?|denses?)",
    "cold": r"vagues? de froid",
}
_NEGATION = r"(?:pas|plus|absence|sans|aucune?|ni)(?: de| d)?(?: risques?)?(?: de| d)?(?: \w+)? "
_WHOLE_COUNTRY = r"tout le senegal|ensemble du (?:pays|territoire|senegal)|tout le (?:pays|territoire)|totalite du (?:pays|territoire)"
_WHOLE_COAST = r"toutes? les cotes|toute la cote|ensemble (?:du littoral|des cotes)|tout le littoral"
_ANY_COAST = r"cotes? senegalaises?|littoral senegalais"  # ANACIM headline boilerplate: weak evidence
_COASTS = {"Grande Côte": ["grande cote"], "Dakar": ["dakar", "cap vert"], "Petite Côte": ["petite cote"],
           "Casamance": ["casamance", "cote casamancaise"]}


@dataclass
class Alert:
    headline: str
    types: list[str]
    severity: str = "Unknown"  # CAP: Minor, Moderate, Severe, Extreme, Unknown
    description: str = ""
    instruction: str = ""
    area: str = ""
    onset: datetime | None = None
    expires: datetime | None = None
    sent: datetime | None = None
    identifier: str = ""
    references: list[str] = field(default_factory=list)
    status: str = "Actual"
    msg_type: str = "Alert"
    shapes: list = field(default_factory=list)  # ("polygon", points) | ("circle", lat, lon, km)
    match: str = ""  # why it applies here: area, named in text, no area given


@dataclass
class AnacimReport:
    status: str  # CHECKED, STALE, PARTIAL, UNAVAILABLE
    alerts: list[Alert] = field(default_factory=list)  # apply here
    elsewhere: list[Alert] = field(default_factory=list)
    updated: datetime | None = None
    source: str = "feed"
    detail: str = ""
    docs: list = field(default_factory=list)  # bulletins.Doc: what was read, and its validity


def detect_types(text: str, patterns=None) -> list[str]:
    text = norm(text)
    found = []
    if re.search(rf"\b(?:{_HEAT})\b", text):
        found.append("heat")
        text = re.sub(rf"\b(?:{_HEAT})\b", " ", text).strip()
    for kind, pattern in (patterns or _TYPES).items():
        if re.search(rf"\b(?:{pattern})(?!\w)", text):
            found.append(kind)
    return found


# --- CAP ---------------------------------------------------------------------------------------

def _xml(data: bytes) -> ET.Element:
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise SourceError("unsafe XML refused")
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, ValueError, LookupError) as exc:
        raise SourceError(f"invalid XML: {exc}") from exc
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    return root


def _text(element, tag) -> str:
    return (element.findtext(tag) or "").strip()


def _time(value: str) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SourceError(f"invalid date {value!r}") from exc
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _shapes(area) -> list:
    shapes = []
    try:
        for polygon in area.findall("polygon"):
            points = [tuple(map(float, p.split(","))) for p in (polygon.text or "").split()]
            if len(points) >= 4:
                shapes.append(("polygon", points))
        for circle in area.findall("circle"):
            centre, radius = (circle.text or "").split()
            lat, lon = map(float, centre.split(","))
            if float(radius) > 0:  # ANACIM's tool sometimes adds an empty zero-km circle
                shapes.append(("circle", lat, lon, float(radius)))
    except ValueError:
        return []  # unreadable geometry: fall back to the text rules
    return shapes


def parse_cap(data: bytes) -> Alert:
    root = _xml(data)
    if root.tag != "alert":
        raise SourceError("not a CAP alert")
    infos = root.findall("info")
    info = next((i for i in infos if _text(i, "language").lower().startswith("fr")), infos[0] if infos else None)
    alert = Alert(
        headline="", types=[], identifier=_text(root, "identifier"), sent=_time(_text(root, "sent")),
        status=_text(root, "status"), msg_type=_text(root, "msgType"),
        references=[r.split(",")[1] for r in _text(root, "references").split() if r.count(",") >= 2],
    )
    if info is None:
        if alert.msg_type != "Cancel":
            raise SourceError("alert without content")
        return alert
    event = _text(info, "event")
    alert.headline = _text(info, "headline") or event
    alert.description = _text(info, "description")
    alert.instruction = _text(info, "instruction")
    alert.severity = _text(info, "severity") or "Unknown"
    alert.onset = _time(_text(info, "onset")) or _time(_text(info, "effective")) or alert.sent
    alert.expires = _time(_text(info, "expires"))
    areas = info.findall("area")
    alert.area = " ; ".join(filter(None, (_text(a, "areaDesc") for a in areas)))
    alert.shapes = [s for a in areas for s in _shapes(a)]
    types = [t for part in (event, alert.headline, alert.description) for t in detect_types(part)]
    alert.types = list(dict.fromkeys(types)) or ["other"]
    return alert


def _names_for(place: Place) -> set[str]:
    names = set()
    if place.region:
        names.add(norm(place.region))
        names.update(norm(n) for p in load_places() if p["name"] == place.name for n in [p["name"], *p["aliases"]])
        if place.region in ("Ziguinchor", "Sédhiou", "Kolda"):
            names.add("casamance")
    if place.coast:
        names.update(_COASTS[place.coast])
    return names


def _mentions(text: str, names) -> bool:
    return any(re.search(rf"\b{re.escape(n)}\b", text) for n in names)


def _named(text: str, place: Place, weak: bool = True) -> bool:
    text = norm(text)
    coast = f"{_WHOLE_COAST}|{_ANY_COAST}" if weak else _WHOLE_COAST
    return bool(_mentions(text, _names_for(place)) or re.search(_WHOLE_COUNTRY, text)
                or (place.marine and re.search(coast, text)))


def _covers(shape, place: Place) -> bool:
    if shape[0] == "circle":
        return haversine_km(place.lat, place.lon, shape[1], shape[2]) <= shape[3] + BUFFER_KM
    points = shape[1]
    return in_polygon(place.lat, place.lon, points) or any(
        segment_distance_km(place.lat, place.lon, a, b) <= BUFFER_KM for a, b in zip(points, points[1:]))


def match(alert: Alert, place: Place) -> str:
    """Why the alert applies to the place, or '' if it does not. When in doubt it applies."""
    if alert.types == ["sea"] and not place.marine:
        return ""
    if any(_covers(s, place) for s in alert.shapes):
        return "area"
    if _named(f"{alert.area} . {alert.headline} . {alert.description}", place, weak=not alert.shapes):
        return "named in text"
    return "" if alert.shapes else "no area given"


def select(alerts: list[Alert], place: Place, now: datetime) -> tuple[list[Alert], list[Alert]]:
    """Current official alerts, split into (here, elsewhere)."""
    actual = [a for a in alerts if a.status == "Actual"]
    replaced = {ref for a in actual if a.msg_type in ("Update", "Cancel") for ref in a.references}
    here, elsewhere = [], []
    for alert in actual:
        # Without an end time, treat an alert as current for 48 h after it was sent.
        end = alert.expires or (alert.sent + timedelta(hours=48) if alert.sent else None)
        if alert.msg_type not in ("Alert", "Update") or alert.identifier in replaced or (end and end <= now):
            continue
        alert.match = match(alert, place)
        (here if alert.match else elsewhere).append(alert)
    return here, elsewhere


def fetch(place: Place, now: datetime, getter=get) -> AnacimReport:
    try:
        channel = _xml(getter(FEED_URL)).find("channel")
        if channel is None:
            raise SourceError("not an RSS feed")
    except SourceError as exc:
        return AnacimReport("UNAVAILABLE", detail=str(exc))

    dates = []
    for tag in ("pubDate", "lastBuildDate"):
        try:
            moment = parsedate_to_datetime(_text(channel, tag))
            dates.append(moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc))
        except (TypeError, ValueError):
            pass
    updated = max(dates, default=None)

    items = channel.findall("item")

    def read(item):
        try:
            return parse_cap(getter(_text(item, "link")))
        except SourceError as exc:
            return f"{_text(item, 'title') or '?'} ({exc})"

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(read, items[:MAX_ITEMS]))
    alerts = [r for r in results if isinstance(r, Alert)]
    unread = [r for r in results if isinstance(r, str)]
    if len(items) > MAX_ITEMS:
        unread.append(f"{len(items) - MAX_ITEMS} more alerts not read")

    here, elsewhere = select(alerts, place, now)
    if unread:
        status = "PARTIAL"
    elif updated and now - updated <= FRESH:
        status = "CHECKED"
    else:
        status = "STALE"
    return AnacimReport(status, here, elsewhere, updated, detail="; ".join(unread))


# --- Pasted bulletin ---------------------------------------------------------------------------

def _sentences(text: str) -> list[str]:
    text = re.sub(r"\n(?=[^:\n]{1,60}:)", ". ", text)  # "Casamance : ..." starts a new part
    text = re.sub(r"\n\s*\n", ". ", text)
    text = re.sub(r"\s+", " ", text)  # PDFs wrap lines mid-sentence
    return [s.strip() for s in re.split(r"[.;!?](?=\s|$)", text) if s.strip(" .")]


def _bulletin_types(sentence: str) -> list[str]:
    text = norm(sentence)
    for pattern in [_HEAT, *_BULLETIN_TYPES.values()]:
        text = re.sub(rf"\b{_NEGATION}(?:{pattern})(?!\w)", " ", text)
    kinds = detect_types(text, _BULLETIN_TYPES)
    if "sea" not in kinds and re.search(r"\b(?:houles?|vagues?)\b", text):
        metres = [float(m.replace(",", ".")) for m in re.findall(r"(\d+(?:[.,]\d+)?)\s*m(?:[eè]tres?)?\b", sentence)]
        if any(2.5 <= m < 20 for m in metres):
            kinds.append("sea")
    if not kinds and re.search(r"\bvigilance (?:orange|rouge)\b|\balerte (?:orange|rouge)\b", text):
        kinds.append("other")
    return kinds


def parse_bulletin(text: str, place: Place, now: datetime, written: datetime) -> AnacimReport:
    """Read pasted ANACIM text sentence by sentence. A sentence naming only other places is 'elsewhere'."""
    if not text.strip():
        return AnacimReport("UNAVAILABLE", source="bulletin", detail="empty bulletin")
    known = {norm(p["region"]) for p in load_places()} | {n for v in _COASTS.values() for n in v}
    known |= {norm(p["name"]) for p in load_places() if len(p["name"]) > 4}
    here, elsewhere = [], []
    for sentence in _sentences(text):
        types = _bulletin_types(sentence)
        if not types:
            continue
        # Plain thunderstorms are routine in the rainy season; squall lines and violent storms are not.
        routine = types == ["storm"] and not re.search(r"grains?|violent|tornade|fort", norm(sentence))
        alert = Alert(sentence, types, "Minor" if routine else "Unknown")
        if types == ["sea"] and not place.marine:
            elsewhere.append(alert)
        elif _named(sentence, place):
            alert.match = "named in text"
            here.append(alert)
        elif _mentions(norm(sentence), known) or (re.search(f"{_WHOLE_COAST}|{_ANY_COAST}", norm(sentence)) and not place.marine):
            elsewhere.append(alert)
        else:
            alert.match = "no area given"
            here.append(alert)
    age = now - written
    status = "CHECKED" if timedelta(minutes=-10) <= age <= BULLETIN_FRESH else "STALE"
    return AnacimReport(status, here, elsewhere, written, source="bulletin")


def combine(feed: AnacimReport, bulletin: AnacimReport | None) -> AnacimReport:
    """A bulletin adds to the feed. It never hides a feed alert."""
    if bulletin is None or bulletin.status == "UNAVAILABLE":
        return feed
    status = "CHECKED" if bulletin.status == "CHECKED" and feed.status != "PARTIAL" else feed.status
    if feed.status == "UNAVAILABLE" and bulletin.status == "STALE":
        status = "STALE"
    newest = max((d for d in (feed.updated, bulletin.updated) if d), default=None)
    return AnacimReport(status, feed.alerts + bulletin.alerts, feed.elsewhere + bulletin.elsewhere,
                        newest, feed.source + "+manual", feed.detail, feed.docs + bulletin.docs)
