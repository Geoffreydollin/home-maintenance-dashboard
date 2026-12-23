"""
alerts.py
=========

Active severe-weather alerts for the dashboard's location, from the US National
Weather Service (api.weather.gov) -- free, no API key.

Same pattern as weather.py: the Pi fetches server-side behind a short cache and
the kiosk browser only talks to localhost. Only the configured coordinates leave
the Pi. The location must be the real one from data/weather_config.json; the
committed example is ignored here, because showing another place's tornado
warning would be worse than showing nothing.

Each alert gets a display ``tier``:
  "takeover"  act-now, life-safety events: full-screen until acknowledged
  "banner"    other severe/extreme warnings and watches: a dismissible banner
  "info"      advisories and statements: listed in the Weather app only

This is a convenience display, not a warning system: it has no sound and the
panel sleeps overnight. Keep emergency alerts enabled on your phones.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import weather

_API = "https://api.weather.gov/alerts/active"
_TIMEOUT = 10
_CACHE_TTL = 120          # ask NWS at most every 2 minutes
_RETRY_AFTER_ERROR = 60   # ...and after a failure, wait this long
_UNAVAILABLE_AFTER = 1800  # tell the UI the feed is down after 30 min

# Act-now events. Deliberately short: Severe Thunderstorm and Flash Flood
# Warnings are routine in a Florida summer, so they stay banners unless NWS
# itself tags them as extreme (see classify()).
_TAKEOVER_EVENTS = {
    "Tornado Warning", "Extreme Wind Warning", "Hurricane Warning",
    "Storm Surge Warning", "Tsunami Warning", "Evacuation Immediate",
    "Shelter In Place Warning", "Civil Danger Warning",
}
_TIER_RANK = {"takeover": 0, "banner": 1, "info": 2}
_SEVERITY_RANK = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3}

_lock = threading.Lock()
_cache: dict = {"alerts": None, "ok_at": 0.0, "tried_at": 0.0, "started": time.time()}


def _param(props: dict, name: str) -> str:
    values = (props.get("parameters") or {}).get(name) or []
    return str(values[0]) if values else ""


def _threat(props: dict) -> str:
    """The strongest NWS damage-threat tag, e.g. CATASTROPHIC, or ''."""
    tags = {_param(props, n).upper() for n in (
        "tornadoDamageThreat", "flashFloodDamageThreat", "thunderstormDamageThreat")}
    for tag in ("CATASTROPHIC", "DESTRUCTIVE", "CONSIDERABLE"):
        if tag in tags:
            return tag
    return ""


def classify(props: dict) -> str:
    event = props.get("event") or ""
    if event in _TAKEOVER_EVENTS or _threat(props) in ("CATASTROPHIC", "DESTRUCTIVE"):
        return "takeover"
    if props.get("severity") in ("Extreme", "Severe"):
        return "banner"
    return "info"


def alert_key(props: dict) -> str:
    """An identity that survives updates.

    NWS re-issues an alert under a new id every time it is updated, so keying a
    dismissal on the id would re-alarm every few minutes. The VTEC string names
    the underlying event (office, phenomenon, significance, number). The threat
    tag is included so an escalation *does* alert again.
    """
    m = re.match(r"/[A-Z]\.[A-Z]{3}\.([A-Z]{4}\.[A-Z]{2}\.[A-Z]\.\d{4})\.",
                 _param(props, "VTEC"))
    base = m.group(1) if m else str(props.get("id") or props.get("event") or "")
    threat = _threat(props)
    return f"{base}:{threat}" if threat else base


def _unwrap(text) -> str:
    """NWS hard-wraps at ~69 columns; join lines but keep paragraphs/bullets."""
    paras = re.split(r"\n\s*\n", (text or "").strip())
    return "\n\n".join(re.sub(r"\n(?!- )", " ", p).strip() for p in paras if p.strip())


def _parse_time(value):
    try:
        dt = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _is_current(alert: dict, now: datetime) -> bool:
    until = _parse_time(alert.get("until"))
    return until is None or until > now


def shape(raw: dict) -> list[dict]:
    """Turn a NWS GeoJSON response into our compact, sorted, de-duped list."""
    if not isinstance(raw.get("features"), list):
        raise ValueError("unexpected NWS response")
    out: dict[str, dict] = {}
    for feature in raw["features"]:
        p = (feature or {}).get("properties") or {}
        if p.get("status") != "Actual" or p.get("messageType") == "Cancel":
            continue
        alert = {
            "key": alert_key(p),
            "event": p.get("event") or "Weather alert",
            "tier": classify(p),
            "severity": p.get("severity") or "Unknown",
            "onset": p.get("onset") or p.get("effective"),
            "until": p.get("ends") or p.get("expires"),
            "sender": p.get("senderName") or "",
            "description": _unwrap(p.get("description")),
            "instruction": _unwrap(p.get("instruction")),
            "_sent": p.get("sent") or "",
        }
        prev = out.get(alert["key"])
        if prev is None or alert["_sent"] > prev["_sent"]:
            out[alert["key"]] = alert
    alerts = sorted(out.values(), key=lambda a: (
        _TIER_RANK[a["tier"]], _SEVERITY_RANK.get(a["severity"], 9), a["onset"] or ""))
    for a in alerts:
        del a["_sent"]
    return alerts


def _fetch(cfg: dict) -> list[dict]:
    # NWS rejects coordinates with more than 4 decimals.
    point = f"{round(float(cfg['latitude']), 4)},{round(float(cfg['longitude']), 4)}"
    req = urllib.request.Request(
        _API + "?" + urllib.parse.urlencode({"point": point}),
        headers={"User-Agent": "home-dashboard/1.0", "Accept": "application/geo+json"})
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
        return shape(json.loads(resp.read().decode("utf-8")))


def get() -> dict:
    """Current alerts. Never raises.

    ``available`` is False once the feed has been unreachable for a while, so the
    UI can say "alerts unavailable" rather than implying all is calm. Meanwhile
    the last known alerts are still served until they expire.
    """
    cfg = weather.load_config(include_example=False)
    if not cfg:
        return {"ok": False, "error": "no_location", "available": True, "alerts": []}

    now = time.time()
    with _lock:
        wait = _CACHE_TTL if _cache["ok_at"] >= _cache["tried_at"] else _RETRY_AFTER_ERROR
        due = now - _cache["tried_at"] >= wait
        if due:
            _cache["tried_at"] = now   # claim this attempt
    if due:
        try:
            fresh = _fetch(cfg)
        except Exception:
            pass                       # keep serving the last good answer
        else:
            with _lock:
                _cache["alerts"], _cache["ok_at"] = fresh, now

    with _lock:
        known, ok_at = _cache["alerts"], _cache["ok_at"]
        down_for = now - (ok_at or _cache["started"])
    utc = datetime.now(timezone.utc)
    return {
        "ok": known is not None,
        "available": down_for < _UNAVAILABLE_AFTER,
        "checked": datetime.fromtimestamp(ok_at, tz=timezone.utc).isoformat(
            timespec="seconds") if ok_at else None,
        "alerts": [a for a in (known or []) if _is_current(a, utc)],
    }
