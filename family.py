"""
family.py
=========

Everyday household state for the Family app: people, chores (who did what, with
stars), the shopping list, and what's for dinner. Kept in data/family.json,
which is gitignored: it holds names and habits, and this repo is public.

The front end sends one action at a time to apply(), and gets the whole view()
back, so there is a single code path for reading and no client-side merging.
"""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import date, datetime, timedelta

import calendar_feed
import scheduler
import storage

DATA_FILE = os.path.join(storage.DATA_DIR, "family.json")
KEEP_DONE_DAYS = 60   # chore history; only this week's is shown
KEEP_MEAL_DAYS = 120  # long enough to suggest old favourites
MAX_ITEMS = 200       # per list, so a stuck key can't fill the SD card

_lock = threading.Lock()


def _blank() -> dict:
    return {"version": 1, "people": [], "chores": [], "done": [],
            "shopping": [], "bought_before": {}, "meals": {}}


def _read() -> dict:
    try:
        with open(DATA_FILE, encoding="utf-8") as fh:
            return {**_blank(), **json.load(fh)}
    except FileNotFoundError:
        return _blank()


# --------------------------------------------------------------------------- #
# View
# --------------------------------------------------------------------------- #
def _is_on(chore: dict, day: date) -> bool:
    """Chores with no weekdays picked are daily."""
    return not chore["days"] or any(scheduler.WEEKDAYS[d] == day.weekday() for d in chore["days"])


def view(today: date | None = None, state: dict | None = None) -> dict:
    today = today or date.today()
    if state is None:
        with _lock:
            state = _read()
    monday = (today - timedelta(days=today.weekday())).isoformat()
    now = today.isoformat()

    stars: dict[str, int] = {}
    for d in state["done"]:
        if d["date"] >= monday and d["person"]:
            stars[d["person"]] = stars.get(d["person"], 0) + d["stars"]
    done_today = {d["chore"]: d["person"] for d in state["done"] if d["date"] == now}

    on_list = {i["text"].lower() for i in state["shopping"]}
    often = sorted(state["bought_before"].values(), key=lambda b: -b["count"])
    planned = {(today + timedelta(days=n)).isoformat() for n in range(7)}
    meals = state["meals"]
    ideas, seen = [], {meals[d].lower() for d in planned if d in meals}
    for day in sorted(meals, reverse=True):
        if meals[day].lower() not in seen:
            seen.add(meals[day].lower())
            ideas.append(meals[day])

    names = {p["name"].lower() for p in state["people"]}
    return {
        "today": now,
        "configured": any(state[k] for k in ("people", "chores", "shopping", "meals")),
        "people": [{**p, "stars": stars.get(p["id"], 0)} for p in state["people"]],
        "suggested_people": [{"name": c["name"], "color": c["color"]}
                             for c in calendar_feed.load_config() if c["name"].lower() not in names],
        "palette": calendar_feed.PALETTE,
        "chores": [{**c, "today": _is_on(c, today), "done": c["id"] in done_today,
                    "done_by": done_today.get(c["id"])} for c in state["chores"]],
        "shopping": state["shopping"],
        "often_bought": [b["text"] for b in often if b["text"].lower() not in on_list][:8],
        "meals": [{"date": d, "text": meals.get(d, "")} for d in sorted(planned)],
        "meal_ideas": ideas[:8],
    }


# --------------------------------------------------------------------------- #
# Actions. Each takes (state, payload, today) and raises ValueError on bad input.
# --------------------------------------------------------------------------- #
def _text(value, limit: int = 60) -> str:
    text = " ".join(str(value or "").split())[:limit]
    if not text:
        raise ValueError("text required")
    return text


def _find(items: list[dict], item_id) -> dict:
    for item in items:
        if item["id"] == item_id:
            return item
    raise ValueError("not found")


def _save(items: list[dict], item_id, fields: dict, limit: int = MAX_ITEMS) -> None:
    """Update the item with this id, or add a new one if there is no id."""
    if item_id:
        _find(items, item_id).update(fields)
        return
    if len(items) >= limit:
        raise ValueError("list is full")
    items.append({"id": uuid.uuid4().hex[:10], **fields})


def _person_id(state: dict, value):
    return _find(state["people"], value)["id"] if value else None


def person_save(state, p, today):
    color = str(p.get("color") or "")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError("bad color")
    _save(state["people"], p.get("id"), {"name": _text(p.get("name"), 20), "color": color})


def person_delete(state, p, today):
    person = _find(state["people"], p.get("id"))
    state["people"].remove(person)
    for chore in state["chores"]:
        if chore["person"] == person["id"]:
            chore["person"] = None


def chore_save(state, p, today):
    days, stars = p.get("days") or [], p.get("stars", 1)
    if not isinstance(days, list) or any(d not in scheduler.WEEKDAYS for d in days):
        raise ValueError("bad days")
    if type(stars) is not int or not 1 <= stars <= 3:
        raise ValueError("bad stars")
    _save(state["chores"], p.get("id"), {
        "title": _text(p.get("title")), "person": _person_id(state, p.get("person")),
        "days": days, "stars": stars})


def chore_delete(state, p, today):
    state["chores"].remove(_find(state["chores"], p.get("id")))  # stars earned are kept


def chore_undo(state, p, today):
    state["done"] = [d for d in state["done"]
                     if not (d["chore"] == p.get("id") and d["date"] == today.isoformat())]


def chore_done(state, p, today):
    chore = _find(state["chores"], p.get("id"))
    person = _person_id(state, p.get("person"))
    chore_undo(state, p, today)  # one per day; a second tap can't earn twice
    state["done"].append({"chore": chore["id"], "date": today.isoformat(),
                          "person": person, "stars": chore["stars"]})
    oldest = (today - timedelta(days=KEEP_DONE_DAYS)).isoformat()
    state["done"] = [d for d in state["done"] if d["date"] >= oldest]


def item_add(state, p, today):
    text = _text(p.get("text"))
    for item in state["shopping"]:
        if item["text"].lower() == text.lower():
            item["bought"] = False
            return
    _save(state["shopping"], None, {"text": text, "bought": False})


def item_toggle(state, p, today):
    item = _find(state["shopping"], p.get("id"))
    item["bought"] = not item["bought"]


def items_clear(state, p, today):
    """Take bought items off the list, remembering them as suggestions."""
    before = state["bought_before"]
    for item in state["shopping"]:
        if item["bought"]:
            seen = before.setdefault(item["text"].lower(), {"count": 0})
            seen.update(text=item["text"], count=seen["count"] + 1,
                        last=datetime.now().isoformat(timespec="seconds"))
    state["shopping"] = [i for i in state["shopping"] if not i["bought"]]
    for key in sorted(before, key=lambda k: before[k]["last"])[:-MAX_ITEMS]:
        del before[key]


def meal_set(state, p, today):
    day = date.fromisoformat(str(p.get("date"))).isoformat()
    if str(p.get("text") or "").strip():
        state["meals"][day] = _text(p["text"])
    else:
        state["meals"].pop(day, None)
    oldest = (today - timedelta(days=KEEP_MEAL_DAYS)).isoformat()
    state["meals"] = {d: m for d, m in state["meals"].items() if d >= oldest}


ACTIONS = {f.__name__: f for f in (
    person_save, person_delete, chore_save, chore_delete, chore_done, chore_undo,
    item_add, item_toggle, items_clear, meal_set)}


def apply(payload: dict, today: date | None = None) -> dict:
    """Run one action and return the new view. Raises ValueError on bad input."""
    today = today or date.today()
    action = ACTIONS.get(str(payload.get("action")))
    if action is None:
        raise ValueError("unknown action")
    with _lock:
        state = _read()
        action(state, payload, today)
        storage._atomic_write(DATA_FILE, state)
    return view(today, state)
