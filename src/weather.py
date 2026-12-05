"""Step 7d: add today's and tomorrow's weather to the edition (no AI, no key).

"Today" is the morning the edition is read: the day after the edition date.
Data: Open-Meteo's free forecast API (no key, non-commercial use).

Location comes from the environment so it isn't committed to the public repo:
  WEATHER_PLACE   label shown on the page (default: New York)
  WEATHER_LAT     latitude  (default: 40.71)
  WEATHER_LON     longitude (default: -74.01)
  WEATHER_UNITS   fahrenheit (default) or celsius

  python src/weather.py                 edition for EDITION_DATE / yesterday
  python src/weather.py --file PATH     another edition file
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import httpx

from common import (EDITIONS, IN_ACTIONS, WHERE_TO_SET, edition_date, env_status,
                    load_env, read_json, warn, write_json)

API = "https://api.open-meteo.com/v1/forecast"
UA = f"NewsCooBriefing/1.0 python-httpx/{httpx.__version__}"

# WMO weather codes -> (short description, icon)
WMO = {
    0: ("Clear", "☀️"), 1: ("Mostly clear", "🌤️"), 2: ("Partly cloudy", "⛅"), 3: ("Cloudy", "☁️"),
    45: ("Fog", "🌫️"), 48: ("Freezing fog", "🌫️"),
    51: ("Light drizzle", "🌦️"), 53: ("Drizzle", "🌦️"), 55: ("Heavy drizzle", "🌧️"),
    56: ("Freezing drizzle", "🌧️"), 57: ("Freezing drizzle", "🌧️"),
    61: ("Light rain", "🌦️"), 63: ("Rain", "🌧️"), 65: ("Heavy rain", "🌧️"),
    66: ("Freezing rain", "🌧️"), 67: ("Freezing rain", "🌧️"),
    71: ("Light snow", "🌨️"), 73: ("Snow", "🌨️"), 75: ("Heavy snow", "❄️"), 77: ("Snow grains", "🌨️"),
    80: ("Showers", "🌦️"), 81: ("Showers", "🌧️"), 82: ("Heavy showers", "🌧️"),
    85: ("Snow showers", "🌨️"), 86: ("Heavy snow showers", "❄️"),
    95: ("Thunderstorms", "⛈️"), 96: ("Thunderstorms, hail", "⛈️"), 99: ("Thunderstorms, hail", "⛈️"),
}


def get(client: httpx.Client, params: dict, tries: int = 4) -> httpx.Response:
    """GET with retries: Open-Meteo sometimes times out (e.g. a slow TLS handshake on
    the 2026-12-03 build) or answers 5xx/429 for a moment."""
    for attempt in range(1, tries + 1):
        try:
            r = client.get(API, params=params)
            if r.status_code < 500 and r.status_code != 429:
                return r
            why = f"HTTP {r.status_code}"
        except httpx.TransportError as e:
            if attempt == tries:
                raise
            why = type(e).__name__
        if attempt == tries:
            return r
        wait = 5 * attempt
        print(f"  Open-Meteo try {attempt}/{tries} failed ({why}); retrying in {wait}s")
        time.sleep(wait)
    raise AssertionError("unreachable")


def forecast(client: httpx.Client, lat: float, lon: float, units: str, days: list[date]) -> list[dict]:
    r = get(client, {
        "latitude": lat, "longitude": lon, "timezone": "auto",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                 "precipitation_probability_max,wind_speed_10m_max",
        "temperature_unit": units, "wind_speed_unit": "mph" if units == "fahrenheit" else "kmh",
        "start_date": days[0].isoformat(), "end_date": days[-1].isoformat()})
    r.raise_for_status()
    d = r.json()["daily"]
    out = []
    for i, day in enumerate(d["time"]):
        code = d["weather_code"][i]
        text, icon = WMO.get(code, ("Mixed", "🌡️"))
        out.append({"date": day, "code": code, "summary": text, "icon": icon,
                    "hi": round(d["temperature_2m_max"][i]), "lo": round(d["temperature_2m_min"][i]),
                    "rain": d["precipitation_probability_max"][i],
                    "wind": round(d["wind_speed_10m_max"][i])})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--file", type=Path)
    args = ap.parse_args()
    load_env()
    path = args.file or EDITIONS / f"{edition_date().isoformat()}.json"
    for name in ("WEATHER_PLACE", "WEATHER_LAT", "WEATHER_LON", "WEATHER_UNITS"):
        print(f"{name}: {env_status(name)}")
    if not path.exists():
        warn(f"No edition at {path}, so there is nothing to add weather to. Did the "
             "Summarize step fail?", "Weather skipped")
        return 1
    ed = read_json(path)
    place = os.environ.get("WEATHER_PLACE") or "New York"
    try:
        lat = float(os.environ.get("WEATHER_LAT") or 40.71)
        lon = float(os.environ.get("WEATHER_LON") or -74.01)
    except ValueError:
        warn("WEATHER_LAT / WEATHER_LON must be plain decimal numbers, e.g. 40.71 and "
             "-74.01 (no degree signs or N/W letters). Weather skipped.", "Weather: bad location")
        return 0
    if not os.environ.get("WEATHER_LAT") or not os.environ.get("WEATHER_LON"):
        warn("WEATHER_LAT / WEATHER_LON not set: showing New York's weather. "
             + ("To use your city, add WEATHER_PLACE, WEATHER_LAT and WEATHER_LON under "
                + WHERE_TO_SET if IN_ACTIONS else "Add them to .env to use your city."),
             "Weather: using default location")
    elif not (-90 <= lat <= 90 and -180 <= lon <= 180):
        warn(f"WEATHER_LAT/LON out of range (lat {lat}, lon {lon}): latitude must be -90..90 "
             "and longitude -180..180. Were they swapped?", "Weather: bad location")
        return 0
    units = "celsius" if (os.environ.get("WEATHER_UNITS") or "").lower().startswith("c") else "fahrenheit"
    read_day = date.fromisoformat(ed["date"]) + timedelta(days=1)
    try:
        with httpx.Client(headers={"User-Agent": UA}, timeout=httpx.Timeout(30, connect=15)) as client:
            days = forecast(client, lat, lon, units, [read_day, read_day + timedelta(days=1)])
    except httpx.HTTPStatusError as e:
        warn(f"Open-Meteo answered HTTP {e.response.status_code}: {e.response.text[:200]!r}. "
             "400 usually means a bad location or date; 429 means rate-limited (retry later).",
             "Weather unavailable")
        return 0
    except httpx.HTTPError as e:
        warn(f"Could not reach Open-Meteo: {type(e).__name__}: {str(e)[:200]}", "Weather unavailable")
        return 0
    except (KeyError, IndexError, TypeError, ValueError) as e:
        warn(f"Unexpected reply from Open-Meteo ({type(e).__name__}: {str(e)[:200]}); "
             "the API format may have changed.", "Weather unavailable")
        return 0
    for label, day in zip(("Today", "Tomorrow"), days):
        day["label"] = label
    ed["weather"] = {"place": place, "units": "F" if units == "fahrenheit" else "C",
                     "wind_units": "mph" if units == "fahrenheit" else "km/h", "days": days}
    write_json(path, ed)
    for d in days:
        print(f"  {d['label']:<8} {d['date']}  {d['summary']:<16} {d['hi']}/{d['lo']}  rain {d['rain']}%")
    print(f"Weather: {place}, {len(days)} days.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
