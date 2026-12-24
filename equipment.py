"""
equipment.py
============

The big things in the house that wear out: when each was installed, how long it
usually lasts, and roughly what replacing it costs. From that, view() works out
what is likely to need replacing in the next ten years and what that averages a
year.

Kept in data/equipment.json, which is gitignored: this repo is public. The front
end sends one action at a time to apply(), as with family.py.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import date

import storage
from family import _find, _save, _text

DATA_FILE = os.path.join(storage.DATA_DIR, "equipment.json")
HORIZON = 10          # years ahead in the plan
MAX_LIFE = 100
MAX_COST = 500_000

# key: (name, group, shortest and longest usual life in years, rough cost in $).
# Only starting points; every item can be edited on the wall.
#
# Lifespans are from InterNACHI's chart for Florida homes
# (nachi.org/florida-life-expectancy.htm), where heat, humidity and salt shorten
# most of them. Exceptions, from Florida trade sources: the pool pump's upper end,
# the salt cell, the pool screen, and the tile roof. Tiles outlast the house, but
# the waterproof layer under them needs replacing at 20-25 years, and that is the
# bill to plan for. Costs are mid-range 2026 installed prices from consumer cost
# guides; real quotes vary a lot.
CATALOG = {
    "roof-shingle":   ("Shingle roof", "House", 15, 20, 15000),
    "roof-tile":      ("Tile roof", "House", 20, 25, 30000),
    "roof-metal":     ("Metal roof", "House", 17, 20, 25000),
    "ac":             ("Air conditioner", "House", 5, 12, 10000),
    "water-heater":   ("Water heater", "House", 6, 12, 1700),
    "tankless":       ("Tankless water heater", "House", 10, 10, 3000),
    "softener":       ("Water softener", "House", 20, 20, 1800),
    "paint":          ("Exterior paint", "House", 5, 5, 5500),
    "gutters":        ("Gutters", "House", 15, 35, 2300),
    "garage-opener":  ("Garage door opener", "House", 10, 15, 500),
    "smoke":          ("Smoke detectors", "House", 10, 10, 250),
    "fridge":         ("Refrigerator", "Kitchen and laundry", 9, 13, 1850),
    "dishwasher":     ("Dishwasher", "Kitchen and laundry", 9, 9, 1100),
    "range":          ("Range or oven", "Kitchen and laundry", 13, 17, 1200),
    "microwave":      ("Microwave", "Kitchen and laundry", 9, 9, 400),
    "disposal":       ("Garbage disposal", "Kitchen and laundry", 12, 12, 350),
    "washer":         ("Washer", "Kitchen and laundry", 5, 15, 900),
    "dryer":          ("Dryer", "Kitchen and laundry", 13, 13, 900),
    "pool-pump":      ("Pool pump", "Pool", 5, 12, 1500),
    "pool-heater":    ("Pool heater", "Pool", 5, 8, 4500),
    "salt-cell":      ("Salt cell", "Pool", 3, 7, 800),
    "pool-surface":   ("Pool surface", "Pool", 10, 20, 9000),
    "pool-screen":    ("Pool screen", "Pool", 7, 12, 4000),
}

_lock = threading.Lock()


def _read() -> dict:
    try:
        with open(DATA_FILE, encoding="utf-8") as fh:
            return {"version": 1, "items": [], **json.load(fh)}
    except FileNotFoundError:
        return {"version": 1, "items": []}


def _usual_life(kind: str) -> int:
    _, _, low, high, _ = CATALOG[kind]
    return (low + high + 1) // 2


# --------------------------------------------------------------------------- #
# View
# --------------------------------------------------------------------------- #
def view(today: date | None = None, state: dict | None = None) -> dict:
    this_year = (today or date.today()).year
    if state is None:
        with _lock:
            state = _read()

    items = []
    for i in state["items"]:
        due = i["year"] + i["life"] if i["year"] else None
        usual = CATALOG.get(i["kind"])
        items.append({**i, "due": due,
                      "age": this_year - i["year"] if i["year"] else None,
                      "usual": list(usual[2:4]) if usual else None})
    items.sort(key=lambda i: (i["due"] or 0, i["name"].lower()))

    # The first column is everything already at the end of its usual life. Each
    # item counts once, even if it could wear out twice in ten years.
    years = []
    for year in range(this_year, this_year + HORIZON + 1):
        here = [i for i in items if i["due"] and max(i["due"], this_year) == year]
        years.append({"year": year, "items": [i["id"] for i in here],
                      "cost": sum(i["cost"] or 0 for i in here)})
    total = sum(y["cost"] for y in years)
    return {
        "this_year": this_year,
        "items": items,
        "years": years,
        "total": total,
        "per_year": round(total / HORIZON),
        "catalog": [{"kind": k, "name": c[0], "group": c[1]} for k, c in CATALOG.items()],
    }


# --------------------------------------------------------------------------- #
# Actions. Each takes (state, payload, today) and raises ValueError on bad input.
# --------------------------------------------------------------------------- #
def _whole(value, low: int, high: int, what: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"bad {what}")
    return value


def add(state, p, today):
    """Add several known kinds at once; install years get filled in later."""
    kinds = p.get("kinds")
    if not isinstance(kinds, list) or not kinds or any(k not in CATALOG for k in kinds):
        raise ValueError("bad kinds")
    for kind in kinds:
        _save(state["items"], None, {"kind": kind, "name": CATALOG[kind][0], "year": None,
                                     "life": _usual_life(kind), "cost": CATALOG[kind][4]})


def save(state, p, today):
    """Change an item, or add one. `year` and `cost` may be null for unknown."""
    kind = p.get("kind")
    if p.get("id"):
        kind = _find(state["items"], p["id"])["kind"]
    elif kind is not None and kind not in CATALOG:
        raise ValueError("bad kind")
    year, cost = p.get("year"), p.get("cost")
    _save(state["items"], p.get("id"), {
        "kind": kind,
        "name": _text(p.get("name"), 30),
        "year": None if year is None else _whole(year, 1900, today.year, "year"),
        "life": _whole(p.get("life"), 1, MAX_LIFE, "life"),
        "cost": None if cost is None else _whole(cost, 0, MAX_COST, "cost")})


def remove(state, p, today):
    state["items"].remove(_find(state["items"], p.get("id")))


ACTIONS = {"add": add, "save": save, "remove": remove}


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
