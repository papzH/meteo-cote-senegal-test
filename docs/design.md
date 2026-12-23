# Senegal local forecast: design

**Why.** One dependable forecast for any place in Senegal or its waters, for the public, fishers and the
coast guard. An ANACIM warning must never be lost, and missing data must never look like good weather.

**Goals.** `python forecast.py "Saint-Louis"` or `python forecast.py 16.0 -17.2` (also offshore); French by default,
English on request, Wolof as an unreviewed draft; text or JSON; works without an LLM.
**Not goals (yet).** SMS, automatic posting to WhatsApp or radio stations, WeatherNext, Meteosat, bias-correction training.
**Anti-goals.** Saying or implying "safe to go out"; the LLM choosing an alert level; claiming "no alert" when ANACIM was not confirmed.

## Approaches
1. *LLM reconciles everything* (original prompt). Simple, but a small model can drop a warning or invent a number.
2. **Code decides, LLM only phrases (chosen).** Rules are testable; the LLM is optional and its text is checked.
3. *Templates only.* Safest, stiff prose. Kept as the fallback for 2.

## Sources (each may fail independently)
| Source | Use |
|---|---|
| ANACIM daily fishing bulletin, 24 h bulletin, special notice (anacim.sn PDFs) | official flags, text and warnings; the daily ones confirm the day |
| ANACIM CAP feed, `cap-sources.s3.amazonaws.com/sn-anacim-fr/rss.xml` | official warnings |
| `--bulletin FILE` | ANACIM text pasted by the operator, as a backup |
| aviationweather.gov METAR | current conditions |
| Open-Meteo forecast + marine | hourly weather, waves |

## Rules
- **ANACIM status:** CHECKED (every daily bulletin needed here is inside its printed validity: fishing on the coast and at sea, 24 h on land; or a pasted bulletin under 24 h old), STALE, PARTIAL (something could not be read), UNAVAILABLE. The CAP feed adds warnings but never confirms a quiet day: it has had gaps of years. Only CHECKED may give level NONE; otherwise a quiet result is UNKNOWN.
- **Fishing flags:** one per coast zone and hazard. Yellow ("risque élevé") and red ("très élevé") = WARNING. The Cap-Vert peninsula heeds both neighbouring zones. Unreadable flag = PARTIAL.
- **CAP:** use only `status=Actual`; drop expired, cancelled and superseded. An alert applies if the point is inside or within 10 km of its polygon/circle. If the place, its region or its coast is only *named* in the text, it still applies, marked "named in text". No usable area: it applies. Others are listed as "elsewhere".
- **Level:** ANACIM Moderate/Severe/Extreme/Unknown = WARNING, Minor = ADVISORY. Automatic signals below also raise the level, always labelled as automatic, not official.
- **Automatic thresholds (24 h, starting values, to be reviewed by ANACIM/coast guard):** waves >= 2.5 m WARNING (figure used in ANACIM swell bulletins), >= 2.0 m ADVISORY; wind >= 22 kt ADVISORY (~40 km/h, as in ANACIM wind bulletins); gust >= 34 kt WARNING; thunderstorm forecast ADVISORY, observed WARNING; rain >= 50 mm ADVISORY; visibility < 1 km ADVISORY; temperature >= 42 C ADVISORY.
- **METAR:** newest within 2 h, nearest first, at most 250 km. Weight 1 up to 30 km, falling linearly to 0 at 50 km; beyond that regional trend only.
- **Sea:** shown for offshore points and places within 25 km of the coast. Missing wave data at sea is stated and prevents NONE.
- **Alignment:** HIGH, MODERATE, CONFLICT, or NOT_ASSESSED when ANACIM is not CHECKED and gave no warning.
- **LLM:** writes three summary strings. Rejected, with fallback to the template, if JSON is invalid, a number is not in the facts, or it uses reassuring words ("safe", "sans danger"...).
- **Log:** each run appends to `data/log.jsonl`.
- **Rounding:** wave heights are rounded to 0.1 m before comparison, so the number, its colour and the level always agree.

## Web pages, WhatsApp and radio
- Static French pages built by `build_site.py`; no server, no tracking, readable without JavaScript. No LLM text on them.
- Each source is downloaded once per build. A forecast up to 6 h old may be reused if the service refuses; ANACIM data never.
- A page carries its end time: 3 h, or the end of the ANACIM bulletin if sooner. After that the script hides every level, message and button. Without JavaScript the page states the time after which it must not be used.
- Pages, messages and recordings are marked as a test by default; only `--live` removes the marks.
- Link previews never carry the level, because WhatsApp keeps previews for days.
- Voice messages are built from the same facts by code. They state who is speaking (an automatic message), when it was made and when to stop using it, at both ends; warnings come first and are repeated; automatic signals are said to be unofficial.
- WhatsApp links can carry only text, so the MP3 goes through the phone's share sheet, with a link as fallback.
- One failed page does not stop the others; its old version expires by itself.

The original JSON schema is kept, with added fields: `UNKNOWN` level, `NOT_ASSESSED`, `anacim_status`, `hazards`, `sea`, `sources`, `generated_at`, `disclaimer`.
