"""ANACIM's bulletins on anacim.sn: daily fishing flags, daily 24 h text, and the latest special notice.

The files keep the same address and are overwritten, so the validity period printed inside each one
decides whether it counts. Whatever cannot be read is reported as unread, never as "nothing"."""
from __future__ import annotations

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from . import anacim
from .anacim import Alert, AnacimReport
from .net import SourceError, get
from .places import BANJUL_LAT, Place, norm

BASE = "https://www.anacim.sn/IMG/pdf/"
FILES = {"fishing": "peche.pdf", "daily": "bulletin_24h.pdf", "notice": "bms.pdf"}
FLAG_COLUMNS = {"sea": "Houle", "wind": "Vent", "fog": "Visibilit", "other": "Phénom"}
FLAG_ROWS = ["Cap Timiris", "Grande Cote", "Petite Cote", "Casamance"]
FLAG_LABEL = {"sea": "Houle", "wind": "Vent", "fog": "Visibilité", "other": "Phénomènes significatifs"}
ROW_NAME = {"Grande Cote": "Grande Côte", "Petite Cote": "Petite Côte"}  # the PDF omits the accents
FLAG_RISK = {"yellow": ("Risque élevé", "Severe"), "red": ("Risque très élevé", "Extreme")}  # ANACIM's legend
SCALE = 2
_pdfium_lock = threading.Lock()  # PDFium is not thread-safe


@dataclass
class Doc:
    name: str  # fishing, daily, notice, manual
    state: str  # current, upcoming, expired, unreadable, unavailable, none
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    title: str = ""
    detail: str = ""
    flags: dict = field(default_factory=dict)  # fishing: {"sea": "green", ...} for this coast


@dataclass
class Page:
    """First page as pixels, plus the text of every page."""
    text: str
    width: int = 0
    height: int = 0
    pixels: bytearray = field(default_factory=bytearray)  # BGR, 3 bytes per pixel
    labels: dict = field(default_factory=dict)  # label -> (left, top, right, bottom) in pixels


def read_pdf(data: bytes, labels=()) -> Page:
    return _read_pdf(data, tuple(labels))


@lru_cache(maxsize=8)  # the same three files serve every place
def _read_pdf(data: bytes, labels: tuple) -> Page:
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise SourceError("PDF reader missing, run: pip install pypdfium2") from exc
    with _pdfium_lock:
        try:
            pdf = pdfium.PdfDocument(data)
            try:
                text = "\n".join(pdf[i].get_textpage().get_text_range() for i in range(min(len(pdf), 10)))
                page = Page(text.replace("\r\n", "\n").replace("\r", "\n"))
                if labels:
                    _render(pdf[0], page, labels)
                return page
            finally:
                pdf.close()
        except pdfium.PdfiumError as exc:
            raise SourceError(f"unreadable PDF: {exc}") from exc


def _render(source, page: Page, labels) -> None:
    bitmap = source.render(scale=SCALE)
    page.width, page.height = bitmap.width, bitmap.height
    raw, channels = bytes(bitmap.buffer), bitmap.n_channels
    if channels < 3:
        raise SourceError("unexpected page format")
    for y in range(bitmap.height):
        row = raw[y * bitmap.stride: y * bitmap.stride + bitmap.width * channels]
        line = bytearray(bitmap.width * 3)
        for c in range(3):
            line[c::3] = row[c::channels]
        page.pixels += line
    textpage, top = source.get_textpage(), source.get_height()
    for label in labels:
        found = textpage.search(label, match_case=True).get_next()
        if found:
            boxes = [textpage.get_charbox(i) for i in range(found[0], found[0] + found[1])]
            page.labels[label] = (min(b[0] for b in boxes) * SCALE, (top - max(b[3] for b in boxes)) * SCALE,
                                  max(b[2] for b in boxes) * SCALE, (top - min(b[1] for b in boxes)) * SCALE)


# --- Validity ----------------------------------------------------------------------------------

_DATE = r"(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})(?:\s*à\s*(\d{1,2})\s*[hH:]\s*(\d{2})?)?"


def validity(text: str) -> tuple[datetime, datetime]:
    found = re.search(rf"\bdu\s+{_DATE}\s+au\s+{_DATE}", text, re.IGNORECASE)
    if not found:
        raise SourceError("validity period not found")
    g = found.groups()

    def moment(day, month, year, hour, minute, end):
        year = int(year) + (2000 if len(year) == 2 else 0)
        base = datetime(year, int(month), int(day), tzinfo=timezone.utc)
        if hour is None:  # "au 14/12/2026" includes the whole of the 14th
            return base + timedelta(days=1 if end else 0)
        return base + timedelta(hours=int(hour), minutes=int(minute or 0))
    try:
        start, stop = moment(*g[:5], end=False), moment(*g[5:], end=True)
    except ValueError as exc:
        raise SourceError("invalid validity period") from exc
    if not timedelta(0) < stop - start <= timedelta(days=31):
        raise SourceError("implausible validity period")
    return start, stop


def _state(start, stop, now) -> str:
    # ANACIM posts an hour or so before the period starts, replacing the previous file.
    return "expired" if now >= stop else "upcoming" if now < start - timedelta(hours=2) else "current"


# --- Fishing bulletin: coloured flags ----------------------------------------------------------

def _colour(page: Page, left, top, right, bottom) -> str | None:
    """Most serious flag colour in the box; None if there is no clear flag."""
    count = {"green": 0, "yellow": 0, "red": 0}
    for y in range(max(0, int(top)), min(page.height, int(bottom))):
        for x in range(max(0, int(left)), min(page.width, int(right))):
            i = (y * page.width + x) * 3
            b, g, r = page.pixels[i:i + 3]
            high, low = max(r, g, b), min(r, g, b)
            if high < 90 or high - low < 0.45 * high or b == high:
                continue  # grey, black, white, pale or blue
            if g >= r:
                hue = 120 - 60 * (r - b) / (high - low) if r > b else 120
            else:
                hue = 60 * (g - b) / (high - low) if g > b else 0
            count["red" if hue < 20 else "yellow" if hue < 75 else "green"] += 1
    total = sum(count.values())
    if total < 150 * SCALE * SCALE / 4:
        return None
    for colour in ("red", "yellow", "green"):
        if count[colour] >= 0.2 * total:
            return colour
    return None


def flags(page: Page) -> dict[str, dict[str, str | None]]:
    """{'Grande Cote': {'sea': 'green', ...}, ...}"""
    missing = [n for n in [*FLAG_COLUMNS.values(), *FLAG_ROWS] if n not in page.labels]
    if missing:
        raise SourceError(f"layout changed, not found: {', '.join(missing)}")
    tops = [page.labels[r][1] for r in FLAG_ROWS]
    lefts = [page.labels[c][0] for c in FLAG_COLUMNS.values()]
    if tops != sorted(tops) or lefts != sorted(lefts) or min(b - a for a, b in zip(tops, tops[1:])) < 25 * SCALE:
        raise SourceError("layout changed")
    bottoms = tops[1:] + [tops[-1] + (tops[-1] - tops[-2])]
    out = {}
    for row, top, bottom in zip(FLAG_ROWS, tops, bottoms):
        out[row] = {}
        for kind, label in FLAG_COLUMNS.items():
            left, _, right, _ = page.labels[label]
            centre = (left + right) / 2
            out[row][kind] = _colour(page, centre - 28 * SCALE, top - 3 * SCALE, centre + 28 * SCALE, bottom - 5 * SCALE)
    return out


def rows_for(place: Place) -> list[str]:
    rows = {"Grande Côte": ["Grande Cote"], "Dakar": ["Grande Cote", "Petite Cote"],
            "Petite Côte": ["Petite Cote"], "Casamance": ["Casamance"]}[place.coast]
    if abs(place.lat - BANJUL_LAT) < 0.1:  # on the boundary: heed both
        rows = ["Petite Cote", "Casamance"]
    return ["Cap Timiris", *rows] if place.lat > 15.95 else rows  # so does Saint-Louis


def fishing(page: Page, place: Place, now: datetime) -> tuple[Doc, list[Alert], list[Alert]]:
    start, stop = validity(page.text)
    doc = Doc("fishing", _state(start, stop, now), start, stop)
    if doc.state != "current":
        return doc, [], []
    here, elsewhere, wanted = [], [], rows_for(place) if place.marine else []
    grid = flags(page)
    for kind in FLAG_COLUMNS if wanted else ():
        shown = [grid[row][kind] for row in wanted]
        doc.flags[kind] = next((c for c in ("red", "yellow", None, "green") if c in shown), None)
    for row, colours in grid.items():
        for kind, colour in colours.items():
            if colour is None and row in wanted:
                doc.state, doc.detail = "unreadable", f"drapeau illisible : {FLAG_LABEL[kind]}, {ROW_NAME.get(row, row)}"
            if colour in FLAG_RISK:
                risk, severity = FLAG_RISK[colour]
                alert = Alert(f"{FLAG_LABEL[kind]} : {risk.lower()} ({ROW_NAME.get(row, row)})", [kind], severity, area=ROW_NAME.get(row, row), onset=start,
                              expires=stop, description=f"Bulletin Pêche Artisanale de l'ANACIM : {risk.lower()}.")
                if row in wanted:
                    alert.match = "area"
                (here if row in wanted else elsewhere).append(alert)
    return doc, here, elsewhere


# --- Text bulletins ----------------------------------------------------------------------------

def daily(page: Page, place: Place, now: datetime) -> tuple[Doc, list[Alert], list[Alert]]:
    start, stop = validity(page.text)
    doc = Doc("daily", _state(start, stop, now), start, stop)
    if doc.state != "current":
        return doc, [], []
    general, _, cards = page.text.partition("PRÉVISIONS PAR ZONES")
    begin = re.search(r"[ÉE]TAT DU CIEL", general)
    if not begin:
        raise SourceError("layout changed")
    # Section titles are lines in capitals; make each one end a sentence.
    body = re.sub(r"(?m)^\W*((?:[IVX]+\. )?[A-ZÀ-Ý' ]{4,})\s*$", r"\n\n", general[begin.end():])
    report = anacim.parse_bulletin(body, place, now, now)
    here, elsewhere = report.alerts, report.elsewhere
    # The per-town cards lose their layout as text: a hazard found only there is shown as "area not specified".
    seen = {t for a in here + elsewhere for t in a.types}
    extra = [t for t in anacim._bulletin_types(cards) if t not in seen]
    if extra:
        here.append(Alert("Danger signalé dans les prévisions par ville du bulletin 24 h", extra, "Minor",
                          match="no area given"))
    for alert in here + elsewhere:
        alert.onset, alert.expires = start, stop
    return doc, here, elsewhere


def notice(page: Page, place: Place, now: datetime) -> tuple[Doc, list[Alert], list[Alert]]:
    start, stop = validity(page.text)
    found = re.search(r"AVIS M[ÉE]T[ÉE]OROLOGIQUE(.*?)AVIS N", page.text, re.DOTALL)
    title = " ".join(found[1].split()) if found else ""
    doc = Doc("notice", _state(start, stop, now), start, stop, title or "Avis météorologique")
    if doc.state == "expired":
        return doc, [], []
    summary = re.search(r"EN RESUME(.*?)(?:\n\s*1 |\Z)", page.text, re.DOTALL | re.IGNORECASE)
    summary = " ".join(summary[1].split()) if summary else ""
    serious = anacim._bulletin_types(f"{title}. {summary}")
    types = serious or anacim.detect_types(title) or ["other"]
    alert = Alert(doc.title, types, "Unknown" if serious else "Minor", description=summary, onset=start, expires=stop)
    if types == ["sea"] and not place.marine:
        return doc, [], [alert]
    # A notice covers several areas in a table; if this place is not named, show it with the area unspecified.
    alert.match = "named in text" if anacim._named(page.text, place) else "no area given"
    return doc, [alert], []


READERS = {"fishing": fishing, "daily": daily, "notice": notice}


# --- Everything official together --------------------------------------------------------------

def official(place: Place, now: datetime, getter=get) -> AnacimReport:
    def download(name):
        try:
            return getter(BASE + FILES[name])
        except SourceError as exc:
            return exc

    names = [n for n in FILES if not (n == "fishing" and not place.marine)]
    with ThreadPoolExecutor(4) as pool:
        feed_job = pool.submit(anacim.fetch, place, now, getter)
        bodies = dict(zip(names, pool.map(download, names)))
        feed = feed_job.result()

    docs, here, elsewhere = [], list(feed.alerts), list(feed.elsewhere)
    for name, body in bodies.items():
        if isinstance(body, SourceError):
            gone = name == "notice" and "404" in str(body)  # no special notice posted
            docs.append(Doc(name, "none" if gone else "unavailable", detail=str(body)))
            continue
        try:
            labels = [*FLAG_COLUMNS.values(), *FLAG_ROWS] if name == "fishing" else ()
            doc, a, b = READERS[name](read_pdf(body, labels), place, now)
        except SourceError as exc:
            docs.append(Doc(name, "unreadable", detail=str(exc)))
            continue
        docs.append(doc)
        here += a
        elsewhere += b

    state = {d.name: d.state for d in docs}
    needed = (["fishing"] if place.marine else []) + ([] if place.offshore else ["daily"])
    unread = [f"{d.name}: {d.detail}" for d in docs if d.state == "unreadable"]
    if feed.status == "PARTIAL":
        unread.append(feed.detail)
    if unread:
        status = "PARTIAL"
    elif all(state[n] == "current" for n in needed):
        status = "PARTIAL" if state["notice"] == "unavailable" else "CHECKED"
        if status == "PARTIAL":
            unread.append("avis spécial inaccessible")
    elif feed.status == "UNAVAILABLE" and all(s == "unavailable" for s in state.values()):
        status = "UNAVAILABLE"
    else:
        status = "STALE"
    updated = max((d.valid_from for d in docs if d.valid_from and d.valid_from <= now), default=feed.updated)
    return AnacimReport(status, here, elsewhere, updated, "anacim.sn+cap", "; ".join(unread), docs)
