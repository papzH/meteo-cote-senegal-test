"""French dates and quantities, for the page (short) and for the voice (spoken)."""
from __future__ import annotations

from datetime import datetime

DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
NBSP = "\u00a0"  # keeps "16 h 30" on one line
MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
          "novembre", "décembre"]


def moment(value) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%MZ") if isinstance(value, str) else value


def date(value) -> str:
    m = moment(value)
    return f"{DAYS[m.weekday()]} {'1er' if m.day == 1 else m.day} {MONTHS[m.month - 1]}"


def clock(value) -> str:
    m = moment(value)
    return f"{m.hour}{NBSP}h" + (f"{NBSP}{m.minute:02d}" if m.minute else "")


def day_clock(value) -> str:
    return f"{DAYS[moment(value).weekday()]} {clock(value)}"


def say_clock(value) -> str:
    m = moment(value)
    if m.minute == 0 and m.hour in (0, 12):
        return "midi" if m.hour else "minuit"
    text = f"{m.hour} heure{'s' if m.hour > 1 else ''}"
    if m.minute:
        return f"{text} {m.minute}"
    return text + (" du matin" if 0 < m.hour < 6 else "")


def say_day_clock(value) -> str:
    return f"{DAYS[moment(value).weekday()]} {'à ' if say_clock(value)[0].isdigit() else ''}{say_clock(value)}"


def say_metres(value: float) -> str:
    cm = round(value * 100 / 10) * 10
    metres, rest = divmod(cm, 100)
    if not metres:
        return f"{rest} centimètres"
    return f"{metres} mètre{'s' if metres > 1 else ''}" + (f" {rest}" if rest else "")


def join(items) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} et {items[-1]}" if items else ""
