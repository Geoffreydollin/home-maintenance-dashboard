"""
weather.py
==========

Current conditions + a short daily forecast for the Home overview and the
Weather app.

Fetches from Open-Meteo (open-meteo.com) -- free, no API key -- behind a
server-side cache, so the kiosk browser only ever talks to localhost (the same
pattern as the eero integration). Only a coarse lat/long leaves the Pi; no
personal data is sent.

Location lives in ``data/weather_config.json`` (gitignored and LOCAL to each Pi
-- a city/coordinate pair is mildly identifying, so it is not committed to the
public repo). A committed ``data/weather_config.example.json`` documents the
shape and acts as a fallback.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

_DIR = os.path.dirname(os.path.abspath(__file__))
_CONFIG = os.path.join(_DIR, "data", "weather_config.json")
_CONFIG_EXAMPLE = os.path.join(_DIR, "data", "weather_config.example.json")

_API = "https://api.open-meteo.com/v1/forecast"
_AIR_API = "https://air-quality-api.open-meteo.com/v1/air-quality"
_TIMEOUT = 10          # seconds for the outbound call
_CACHE_TTL = 1200      # refresh at most every 20 minutes
_FORECAST_DAYS = 7

_lock = threading.Lock()
_cache: dict = {"data": None, "fetched_at": 0.0}


def load_config(include_example: bool = True) -> dict:
    """Return the first readable config with coordinates, else {}."""
    paths = (_CONFIG, _CONFIG_EXAMPLE) if include_example else (_CONFIG,)
    for path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(cfg, dict) and cfg.get("latitude") is not None \
                and cfg.get("longitude") is not None:
            return cfg
    return {}


def _at(seq, i):
    try:
        return seq[i]
    except (TypeError, IndexError, KeyError):
        return None


def _round(v):
    return round(v) if isinstance(v, (int, float)) else None


def _get_json(base: str, params: dict) -> dict:
    req = urllib.request.Request(base + "?" + urllib.parse.urlencode(params),
                                 headers={"User-Agent": "home-dashboard/1.0"})
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_aqi(cfg: dict):
    """US AQI right now, or None. A nice-to-have from a separate service, so its
    failure must never take the forecast down with it."""
    try:
        raw = _get_json(_AIR_API, {
            "latitude": cfg["latitude"], "longitude": cfg["longitude"],
            "current": "us_aqi", "timezone": "auto"})
        return _round((raw.get("current") or {}).get("us_aqi"))
    except Exception:
        return None


def _fetch(cfg: dict) -> dict:
    """One outbound Open-Meteo call, shaped into our compact payload."""
    params = {
        "latitude": cfg["latitude"],
        "longitude": cfg["longitude"],
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
                   "weather_code,wind_speed_10m,is_day,uv_index",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                 "precipitation_probability_max,sunrise,sunset,uv_index_max",
        "temperature_unit": cfg.get("temperature_unit", "fahrenheit"),
        "wind_speed_unit": cfg.get("wind_speed_unit", "mph"),
        "precipitation_unit": "inch",
        "timezone": "auto",
        "forecast_days": _FORECAST_DAYS,
    }
    raw = _get_json(_API, params)

    cur = raw.get("current", {}) or {}
    daily = raw.get("daily", {}) or {}
    days = []
    for i, d in enumerate(daily.get("time", []) or []):
        days.append({
            "date": d,
            "code": _at(daily.get("weather_code"), i),
            "hi": _round(_at(daily.get("temperature_2m_max"), i)),
            "lo": _round(_at(daily.get("temperature_2m_min"), i)),
            "precip": _at(daily.get("precipitation_probability_max"), i),
            # Local wall-clock times at the location, e.g. "2026-12-23T07:17".
            "sunrise": _at(daily.get("sunrise"), i),
            "sunset": _at(daily.get("sunset"), i),
            "uv": _round(_at(daily.get("uv_index_max"), i)),
        })
    return {
        "name": cfg.get("name", ""),
        "units": {
            "temp": cfg.get("temperature_unit", "fahrenheit"),
            "wind": cfg.get("wind_speed_unit", "mph"),
        },
        "current": {
            "temp": _round(cur.get("temperature_2m")),
            "feels": _round(cur.get("apparent_temperature")),
            "humidity": cur.get("relative_humidity_2m"),
            "wind": _round(cur.get("wind_speed_10m")),
            "code": cur.get("weather_code"),
            "is_day": bool(cur.get("is_day", 1)),
            "uv": _round(cur.get("uv_index")),
            "aqi": _fetch_aqi(cfg),
        },
        "daily": days,
    }


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds")


def get() -> dict:
    """Return cached weather, refreshing if older than _CACHE_TTL.

    On a fetch error, serves the last good data marked ``stale``; if there is
    none, returns ``{"ok": False, "error": ...}``. Never raises.
    """
    now = time.time()
    with _lock:
        if _cache["data"] is not None and (now - _cache["fetched_at"]) < _CACHE_TTL:
            out = dict(_cache["data"])
            out["stale"] = False
            out["updated"] = _iso(_cache["fetched_at"])
            return out

    cfg = load_config()
    if not cfg:
        return {"ok": False, "error": "no_location"}

    try:
        data = _fetch(cfg)
    except Exception:
        with _lock:
            if _cache["data"] is not None:
                out = dict(_cache["data"])
                out["stale"] = True
                out["updated"] = _iso(_cache["fetched_at"])
                return out
        return {"ok": False, "error": "fetch_failed"}

    data["ok"] = True
    with _lock:
        _cache["data"] = data
        _cache["fetched_at"] = now
    out = dict(data)
    out["stale"] = False
    out["updated"] = _iso(now)
    return out
