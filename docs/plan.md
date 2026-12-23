# Senegal local forecast: implementation plan

**Goal:** build the CLI in `design.md`. **Stack:** Python 3.11+, standard library plus pypdfium2; pytest for tests. Times are UTC (= Senegal time).

## Tasks (test first, each)
1. `places.py`: `Place`, `resolve(name|lat,lon)`, `haversine_km`, `coast_distance_km`, `STATIONS`. Tests: accents/case, positive longitude read as west, outside area rejected, offshore accepted, Matam's nearest station is GOSM, Kaolack's is GOOK.
2. `anacim.py`: `parse_cap`, `relevant`, `parse_bulletin`, `fetch`. Tests on real archived ANACIM alerts: Test ignored, "Vagues de Chaleur" is heat, "Haute mer" is sea, September 2026 rain alert reaches Matam through its text, stale empty feed is STALE.
3. `metar.py`, `model.py`: `pick_observation`, `parse_forecast`, `parse_marine`. Tests: stale/future skipped, "6+" visibility, VRB wind, nulls.
4. `fuse.py`: `fuse(...) -> dict`. Tests: every rule in the design.
5. `render.py`, `llm.py`: `template_summary`, `to_text`, `summarize`. Tests: invented number, reassuring words, bad JSON, server down.
6. `forecast.py`, log, README. Tests: all sources down still prints and never says NONE.

7. `bulletins.py` (added during the build, once anacim.sn was reachable): `read_pdf`, `validity`, `flags`, `official`. Tests: every flag repainted yellow and red, validity limits, each source failing.

## Review focus (inputs most likely to bite)
1. ANACIM feed reachable but empty and months old -> UNKNOWN, not NONE.
2. Bulletin says "pas de houle dangereuse" -> no swell hazard; "Casamance: houle" does not alarm Podor.
3. Offshore coordinates with no wave data -> says so, never NONE.
4. One source times out -> the others are still shown.
5. All-null or short hourly arrays -> no crash, no fake zeros.
