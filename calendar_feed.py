"""
calendar_feed.py
================

Read-only family calendar, from each person's private ICS link (Google, iCloud
and Outlook all offer one). No OAuth and no write access.

An ICS link is a SECRET: anyone who has it can read that calendar. The links
live only in data/calendar_config.json (gitignored, LOCAL to each Pi; write it
with add_calendar.py), are fetched server-side, and are never logged or included
in an API response. Event descriptions are deliberately left out too, since this
is shown on a wall.

Feeds are refreshed in a background thread, so a slow provider never holds up
the screen, and a feed that fails keeps showing its last good copy.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

import icalendar
import recurring_ical_events

_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(_DIR, "data", "calendar_config.json")

_TIMEOUT = 20
_MAX_BYTES = 20 * 1024 * 1024
_CACHE_TTL = 900           # refresh each feed at most every 15 minutes
_RETRY_AFTER_ERROR = 120
MAX_DAYS = 42

# Readable on the dark theme; used when a calendar has no colour of its own.
PALETTE = ["#4ac7f0", "#f6a721", "#45d99a", "#d79bef", "#f2808a", "#e8d44d"]

_lock = threading.Lock()
# url -> {"query", "ok_at", "tried_at", "busy", "error"}
_feeds: dict[str, dict] = {}


def load_config() -> list[dict]:
    """Configured calendars as [{name, color, url}], skipping unusable ones."""
    try:
        with open(CONFIG, encoding="utf-8") as f:
            entries = json.load(f).get("calendars") or []
    except (OSError, ValueError, AttributeError):
        return []
    out = []
    for entry in entries:
        url = normalize_url(entry.get("url") if isinstance(entry, dict) else None)
        if not url:
            continue
        color = str(entry.get("color") or "")
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            color = PALETTE[len(out) % len(PALETTE)]
        out.append({"name": str(entry.get("name") or f"Calendar {len(out) + 1}"),
                    "color": color, "url": url})
    return out


def normalize_url(url) -> str | None:
    """Accept http(s) and webcal links (webcal is just https); reject the rest."""
    url = re.sub(r"^webcals?://", "https://", str(url or "").strip(), flags=re.I)
    parts = urllib.parse.urlsplit(url)
    return url if parts.scheme in ("http", "https") and parts.netloc else None


def fetch(url: str):
    """Download and parse one feed into a queryable calendar. Raises on failure."""
    req = urllib.request.Request(url, headers={"User-Agent": "home-dashboard/1.0"})
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
        body = resp.read(_MAX_BYTES + 1)
    if len(body) > _MAX_BYTES:
        raise ValueError("calendar is too large")
    return parse(body)


def parse(body: bytes):
    if b"BEGIN:VCALENDAR" not in body[:2000]:
        raise ValueError("that link did not return a calendar")
    # skip_bad_series: one malformed event mustn't hide everybody's calendar.
    return recurring_ical_events.of(icalendar.Calendar.from_ical(body),
                                    skip_bad_series=True)


def _refresh(url: str) -> None:
    state = _feeds[url]
    try:
        query = fetch(url)
    except Exception as exc:
        # Type only: the message can contain the secret URL.
        with _lock:
            state.update(busy=False, error=type(exc).__name__)
        print(f"[calendar] a feed could not be refreshed ({type(exc).__name__})")
        return
    with _lock:
        state.update(query=query, ok_at=time.time(), busy=False, error=None)


def _refresh_if_due(url: str) -> dict:
    now = time.time()
    with _lock:
        state = _feeds.setdefault(
            url, {"query": None, "ok_at": 0.0, "tried_at": 0.0, "busy": False, "error": None})
        wait = _RETRY_AFTER_ERROR if state["error"] else _CACHE_TTL
        if state["busy"] or now - state["tried_at"] < wait:
            return state
        state.update(busy=True, tried_at=now)
    threading.Thread(target=_refresh, args=(url,), daemon=True).start()
    return state


def _local(value: datetime) -> datetime:
    """To the Pi's own timezone. A 'floating' time already means local time."""
    return value.astimezone()


def shape(component, index: int) -> dict | None:
    if str(component.get("STATUS", "")).upper() == "CANCELLED":
        return None
    start = component["DTSTART"].dt
    end = component["DTEND"].dt if "DTEND" in component else start
    all_day = not isinstance(start, datetime)
    if all_day:
        # ICS all-day ends are exclusive; report the last day actually covered.
        if isinstance(end, datetime):
            end = end.date()
        end = max(start, end - timedelta(days=1))
    else:
        start = _local(start)
        end = max(start, _local(end) if isinstance(end, datetime) else start)
    return {
        "title": str(component.get("SUMMARY") or "Busy"),
        "location": str(component.get("LOCATION") or ""),
        "all_day": all_day,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "calendar": index,
    }


def get(start: date, days: int) -> dict:
    """Events overlapping `days` days from `start`, across all calendars."""
    calendars = load_config()
    stop = start + timedelta(days=max(1, min(days, MAX_DAYS)))
    events, people, loading = [], [], False
    for i, cal in enumerate(calendars):
        state = _refresh_if_due(cal["url"])
        with _lock:
            query, error = state["query"], state["error"]
            found = []
            if query is not None:
                # Expansion isn't documented as thread-safe, so stay in the lock.
                # Widened by a day each side: the library compares in the event's
                # own timezone, and we re-check in local time below.
                found = query.between(start - timedelta(days=1), stop + timedelta(days=1))
        loading = loading or (query is None and error is None)
        people.append({"name": cal["name"], "color": cal["color"], "error": bool(error)})
        for component in found:
            try:
                event = shape(component, i)
            except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
                continue
            if event and event["start"][:10] < stop.isoformat() \
                    and _last_day(event) >= start.isoformat():
                events.append(event)
    events.sort(key=lambda e: (e["start"][:10], not e["all_day"], e["start"], e["title"]))
    return {"configured": bool(calendars), "loading": loading, "today": date.today().isoformat(),
            "start": start.isoformat(), "days": (stop - start).days,
            "calendars": people, "events": events}


def _last_day(event: dict) -> str:
    """Last local day an event touches; one ending at midnight doesn't touch the next."""
    if event["all_day"] or event["end"] == event["start"]:
        return event["end"][:10]
    return (datetime.fromisoformat(event["end"]) - timedelta(seconds=1)).date().isoformat()
