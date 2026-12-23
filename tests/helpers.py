from datetime import datetime, timedelta, timezone

from senegal_weather import clouds
from senegal_weather.anacim import Alert, AnacimReport
from senegal_weather.metar import Observation

NOW = datetime(2026, 12, 23, 12, 20, tzinfo=timezone.utc)


def hours(n=48, **over):
    base = {"temp_c": 25.0, "rain_mm": 0.0, "rain_prob": 0.0, "wind_kt": 10.0, "gust_kt": 15.0,
            "wind_dir": 20.0, "visibility_m": 20000.0, "code": 1.0}
    start = NOW.replace(minute=0)
    return [{"time": start + timedelta(hours=i), **base, **over} for i in range(n)]


def waves(height=1.2, n=48):
    start = NOW.replace(minute=0)
    return [{"time": start + timedelta(hours=i), "wave_m": height, "period_s": 11.0, "wave_dir": 315.0}
            for i in range(n)]


def obs(km=5.0, **over):
    base = dict(icao="GOSS", station="Saint-Louis", distance_km=km, time=NOW - timedelta(minutes=20), temp_c=25.0,
                wind_kt=10.0, gust_kt=None, wind_dir=20.0, visibility_km=10.0, weather="", raw="")
    return Observation(**{**base, **over})


def report(status="CHECKED", *alerts):
    return AnacimReport(status, list(alerts), updated=NOW - timedelta(hours=3))


def sky_with(*storms, time=datetime(2026, 12, 23, 16, 54, tzinfo=timezone.utc)):
    """A clear sky with a small storm cloud at each (latitude, longitude)."""
    import numpy as np
    lats, lons = clouds.grid()
    tops = np.full((len(lats), len(lons)), 20.0)
    for lat, lon in storms:
        tops[np.ix_(abs(lats - lat) < 0.04, abs(lons - lon) < 0.04)] = -70.0
    return clouds.Sky(time, tops)


def alert(*types, severity="Moderate"):
    return Alert("Alerte ANACIM", list(types), severity, match="area")
