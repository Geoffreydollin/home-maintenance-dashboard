"""
home_facts.py
=============

The small things nobody can remember: filter sizes, paint colours, where the
water shutoff is. Kept in data/home_facts.json, which is gitignored: this repo is
public. Same one-action-at-a-time pattern as family.py.
"""

from __future__ import annotations

import json
import os
import threading

import storage
from family import _find, _save, _text

DATA_FILE = os.path.join(storage.DATA_DIR, "home_facts.json")

# One-tap starting points, offered until there is a fact with that name.
SUGGESTIONS = [
    "Water shutoff", "Breaker panel", "Gas shutoff", "AC filter size", "Water pre-filter size",
    "Fridge water filter", "Pool filter cartridge", "Pool size in gallons", "Paint: outside walls",
    "Paint: living room", "Paint: trim and doors", "Light bulbs", "Smoke detector battery",
    "Grass type", "Trash and recycling days",
]

_lock = threading.Lock()


def _read() -> dict:
    try:
        with open(DATA_FILE, encoding="utf-8") as fh:
            return {"version": 1, "facts": [], **json.load(fh)}
    except FileNotFoundError:
        return {"version": 1, "facts": []}


def view(state: dict | None = None) -> dict:
    if state is None:
        with _lock:
            state = _read()
    facts = sorted(state["facts"], key=lambda f: f["name"].lower())
    known = {f["name"].lower() for f in facts}
    return {"facts": facts, "suggestions": [s for s in SUGGESTIONS if s.lower() not in known]}


def _save_fact(state, p):
    _save(state["facts"], p.get("id"), {"name": _text(p.get("name"), 40), "value": _text(p.get("value"), 160)})


def _remove_fact(state, p):
    state["facts"].remove(_find(state["facts"], p.get("id")))


ACTIONS = {"save": _save_fact, "remove": _remove_fact}


def apply(payload: dict) -> dict:
    """Run one action and return the new view. Raises ValueError on bad input."""
    action = ACTIONS.get(str(payload.get("action")))
    if action is None:
        raise ValueError("unknown action")
    with _lock:
        state = _read()
        action(state, payload)
        storage._atomic_write(DATA_FILE, state)
    return view(state)
