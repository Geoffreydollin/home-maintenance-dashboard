"""
equipment.py
============

The big things in the house that wear out: when each was installed, how long it
usually lasts, and roughly what replacing it costs. From that, view() works out
what is likely to need replacing in the next ten years and what that averages a
year. It also keeps the service history: who fixed what, when, and for how much.

Kept in data/equipment.json, which is gitignored: this repo is public. The front
end sends one action at a time to apply(), as with family.py.
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import date

import storage
from family import _find, _save, _text

DATA_FILE = os.path.join(storage.DATA_DIR, "equipment.json")
HORIZON = 10          # years ahead in the plan
MAX_LIFE = 100
MAX_COST = 500_000
MAX_SERVICE = 2000    # history entries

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

# Maintenance tasks (ids from seed_tasks.json) that look after each kind, so an
# item's page can show when they were last done.
_ROOF = ["roof-pro-inspect", "roof-gutter-visual", "roof-repair"]
TASKS = {
    "roof-shingle": _ROOF, "roof-tile": _ROOF, "roof-metal": _ROOF,
    "ac": ["hvac-filter", "hvac-drain-line", "hvac-condenser", "hvac-pro-service", "hvac-repair"],
    "water-heater": ["plumb-water-heater"],
    "softener": ["water-softener-salt", "water-softener-filter"],
    "paint": ["ext-paint-inspect", "ext-stucco-caulk", "ext-pressure-wash"],
    "gutters": ["roof-gutter-visual"],
    "garage-opener": ["garage-annual", "garage-spring"],
    "smoke": ["safety-detector-test", "safety-detectors"],
    "fridge": ["appl-fridge-coils"],
    "dishwasher": ["appl-dishwasher"],
    "washer": ["appl-washer-hoses"],
    "dryer": ["appl-dryer-vent"],
    "pool-pump": ["pool-service", "pool-filter"],
    "pool-heater": ["pool-heater"],
    "pool-surface": ["pool-service"],
    "pool-screen": ["screen-inspect", "screen-repair"],
}

# What a service entry can be.
WORK = ("Serviced", "Repaired", "Replaced", "Inspected")

_lock = threading.Lock()


def _read() -> dict:
    try:
        with open(DATA_FILE, encoding="utf-8") as fh:
            return {"version": 1, "items": [], "service": [], **json.load(fh)}
    except FileNotFoundError:
        return {"version": 1, "items": [], "service": []}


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
        if i.get("removed"):
            continue
        due = i["year"] + i["life"] if i["year"] else None
        usual = CATALOG.get(i["kind"])
        items.append({**i, "due": due,
                      "age": this_year - i["year"] if i["year"] else None,
                      "usual": list(usual[2:4]) if usual else None,
                      "tasks": TASKS.get(i["kind"], [])})
    items.sort(key=lambda i: (i["due"] or 0, i["name"].lower()))

    # The first column is everything already at the end of its usual life. Each
    # item counts once, even if it could wear out twice in ten years.
    years = []
    for year in range(this_year, this_year + HORIZON + 1):
        here = [i for i in items if i["due"] and max(i["due"], this_year) == year]
        years.append({"year": year, "items": [i["id"] for i in here],
                      "cost": sum(i["cost"] or 0 for i in here)})
    total = sum(y["cost"] for y in years)

    names = {i["id"]: i["name"] for i in state["items"]}
    # Newest first; within a month, the last one entered first.
    service = sorted(reversed(state["service"]), key=lambda s: s["month"], reverse=True)
    helpers = list(dict.fromkeys(s["who"] for s in service if s["who"]))
    return {
        "this_year": this_year,
        "items": items,
        "years": years,
        "total": total,
        "per_year": round(total / HORIZON),
        "service": [{**s, "item_name": names.get(s["item"])} for s in service],
        "helpers": helpers[:6],
        "work": WORK,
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
    """Hide an item, so Undo can bring it back and its service history keeps its
    name. Ones hidden earlier that have no history are dropped for good."""
    item = _find(state["items"], p.get("id"))
    used = {s["item"] for s in state["service"]}
    state["items"] = [i for i in state["items"] if not i.get("removed") or i["id"] in used]
    item["removed"] = True


def restore(state, p, today):
    _find(state["items"], p.get("id")).pop("removed", None)


def service_save(state, p, today):
    """Log work, or change an entry. `item` is null for the house in general."""
    month, work, cost = str(p.get("month")), p.get("work"), p.get("cost")
    if not re.fullmatch(r"(19|20)\d\d-(0[1-9]|1[0-2])", month) or month > today.isoformat()[:7]:
        raise ValueError("bad month")
    if work not in WORK:
        raise ValueError("bad work")
    item = _find(state["items"], p["item"]) if p.get("item") else None
    # Without an item, the note is the only thing saying what was worked on.
    note = _text(p.get("note"), 80) if p.get("note") or not item else ""
    _save(state["service"], p.get("id"), {
        "item": item and item["id"], "month": month, "work": work, "note": note,
        "who": _text(p["who"], 40) if p.get("who") else "",
        "cost": None if cost is None else _whole(cost, 0, MAX_COST, "cost")}, MAX_SERVICE)
    if item and work == "Replaced":     # logging an old replacement can't age it
        item["year"] = max(item["year"] or 0, int(month[:4]))


def service_remove(state, p, today):
    state["service"].remove(_find(state["service"], p.get("id")))


ACTIONS = {f.__name__: f for f in (add, save, remove, restore, service_save, service_remove)}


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
