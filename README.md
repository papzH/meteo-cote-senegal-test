# Senegal local forecast

> **Projet de test, sans lien avec l'ANACIM. Ne pas utiliser pour décider de partir en mer.**
> Test project, not connected to ANACIM. Do not use it to decide whether to go to sea.

One forecast for any place in Senegal or its waters, hour by hour for three days. ANACIM warnings come first; anything missing
is said out loud.

Needs Python 3.11 or newer, and two libraries, which read ANACIM's PDFs and the satellite files: `pip install -r requirements.txt`

```
python forecast.py "Saint-Louis"                       French (default)
python forecast.py 16.0 -17.2                          a point at sea (latitude, longitude)
python forecast.py Kayar --lang en                     English
python forecast.py Kayar --lang wo                     Wolof draft + French (see below)
python forecast.py Dakar --bulletin bulletin.txt       add an ANACIM bulletin you copied into a text file
python forecast.py Dakar --json                        JSON
python forecast.py Dakar --llm gemma3:4b               let a local Ollama model reword the summary
```

## Web pages, WhatsApp and radio

```
pip install -r requirements-web.txt
python build_site.py --install-voice --url https://your-address/      first time (downloads a 65 MB French voice)
python build_site.py --url https://your-address/                      every time after that
```

This writes the `site/` folder: a page for each of 37 ports and towns, a list of places, and `radio.html`. Put it on any web
host with an https address (phones only share audio files from secure pages). The pages are in French.

- **Everything is marked as a test**: every page, WhatsApp message and recording. `--live` removes the marks. Use it only once
  ANACIM has agreed.
- **Run it every 30 minutes.** On GitHub, `.github/workflows/site.yml` does this and publishes the result (see below).
- **WhatsApp button:** sends the warnings, the time they were made, when to stop using them, and the link.
- **Radio:** one voice message (MP3, about a minute) and one text to read aloud per stretch of coast. On phones that can share
  files the button hands the MP3 to WhatsApp; on others it sends a link. Nothing is offered when ANACIM is not confirmed and
  there is nothing to warn about.
- **Old pages switch themselves off** after 3 hours, or earlier when the ANACIM bulletin they rely on ends. Old recordings
  cannot, so each one says at the start and at the end when to stop using it.
- To change the list of places, edit `GROUPS` at the top of `build_site.py`.

## On GitHub

1. The repository must be public: GitHub's free plan does not publish pages from a private one.
   While it is private, the job skips itself.
2. In Settings, Pages, set Source to "GitHub Actions".
3. In Actions, Site, choose "Run workflow". The address appears there when it has finished, and under Settings, Pages.

After that it rebuilds itself about twice an hour. GitHub often starts scheduled jobs late and sometimes skips one; the pages
switch themselves off after 3 hours, so an interruption cannot leave an old forecast looking current. GitHub also stops the
schedule after 60 days without a change to the repository: open Actions, Site and choose "Enable workflow" to restart it.

## Before the public, fishers or the coast guard rely on it

1. **Agree it with ANACIM.** The tool reads the bulletins on anacim.sn: the daily fishing bulletin (flag colours), the 24 h
   forecast and the latest special notice, plus the public alert feed. If ANACIM changes a layout or address, or a bulletin
   is past its validity, the tool says "not confirmed", never "no alert". Ask them to tell you before changes, and whether
   you may republish. Red and yellow flags were tested by repainting a real bulletin: check the first real ones by eye.
   As a backup, paste any bulletin with `--bulletin` (counts as confirmation for 24 hours).
2. **The thresholds are starting values, not official ones.** Have ANACIM or the coast guard approve them (top of `senegal_weather/fuse.py`).
3. **The Wolof is an unreviewed draft.** A fluent speaker must correct `WOLOF_DRAFT` in `senegal_weather/render.py`.
4. **Someone from Senegal should listen to the voice messages**, above all to place names, before a station uses them.
   Spellings for the voice are in `SAY`, in `senegal_weather/audio.py`. The voice speaks French only.
5. The wave models are coarse. They do not describe surf, river-mouth bars (Saint-Louis breach, Saloum, Casamance) or currents.

## Where the numbers come from

**Google's WeatherNext 3 is the main forecast and must stay connected** (`fetch_google` in `senegal_weather/model.py`). It gives
temperature, wind and rain for every hour. It has no gusts, visibility, storms or waves, so other models give those:

| Values | Source |
|---|---|
| Temperature, wind, rain | Google WeatherNext 3 (average of its 64 scenarios) |
| Gusts, visibility, storms, and a check on the above | ECMWF, Météo-France, DWD, NOAA, Met Office: the middle value |
| Waves | Météo-France / Copernicus Marine, ECMWF, NOAA: the middle value, or the higher of two |
| Storm clouds, now | NOAA satellite GOES-19, a picture every 10 minutes: cloud tops at -60 °C or colder within 100 km give "Prudence" |
| The next 6 hours | corrected with what the nearest airport (within 50 km) measures now; wind is only ever corrected upwards |

All models are read through Open-Meteo: no key, free for non-commercial use up to 10,000 requests a day. All places go out
together in a few large requests. A build counts for about 270, and each forecast is kept for just under two hours, so a day
uses about a third of that. If WeatherNext 3 does not answer, the middle value of the other models takes its place and the page
says so.

Each build also notes what every model says for the next day at the airports, and compares it when the time comes
(`data/scores.json`). After 50 comparisons the average errors appear on the pages under "Comparer les modèles".

Google's own Maps Weather API is deliberately not used: its terms do not allow it in a page whose main purpose is weather.

## Alert levels

A model signal counts in full when the main forecast or at least two models reach the limit. One model alone at a WARNING limit
gives ADVISORY, and the page names it. One model is enough for storms.

| Level | Meaning |
|---|---|
| WARNING | ANACIM warning (moderate or above), yellow or red ANACIM fishing flag, waves >= 2.5 m, gusts >= 34 kt, or a storm observed nearby |
| ADVISORY | Minor ANACIM warning, waves >= 2 m, wind >= 22 kt, storms forecast, rain >= 50 mm, visibility < 1 km, >= 42 °C |
| UNKNOWN | Nothing dangerous found, but ANACIM, the forecast or the waves could not be confirmed |
| NONE | Everything was checked and nothing was found |

Wave heights are rounded to 10 cm first, so a height shown as 2.5 m always counts as 2.5 m.
Code sets the level. The LLM only rewords the summary; its text is dropped if it changes a number or sounds reassuring.
Each run is added to `data/log.jsonl`, for correcting local bias later.

## Tests

`pip install pytest`, then `python -m pytest`

Some tests use three real ANACIM bulletins (`peche.pdf`, `avis.pdf` and `bulletin_24h.txt` in `tests/fixtures/`). They are not
in the public repository, because ANACIM has not agreed to that. Without them those tests are left out.

## Data credits

ANACIM (bulletins on anacim.sn, public alert feed). Forecasts: Google WeatherNext 3, ECMWF, Météo-France, DWD, NOAA, UK Met
Office and E.U. Copernicus Marine Service, through [Open-Meteo](https://open-meteo.com) (CC BY 4.0; the free service is for
non-commercial use), combined by this project. Observations: NOAA aviationweather.gov. Clouds: NOAA GOES-19. Map outline: Natural Earth (public domain). Towns: GeoNames (CC BY 4.0). Airports: OurAirports.
Voice: Piper `fr_FR-siwis`, trained on the SIWIS corpus (CC BY 4.0), run with sherpa-onnx. Lettering: Lilita One (SIL Open Font Licence).
