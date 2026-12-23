"""
storage.py
==========

Thin persistence layer over a single local JSON file. All writes are atomic:
the new content is written to a temp file in the same directory and then
os.replace()'d over the target, so a power loss mid-write can never leave a
half-written (corrupt) data file -- the worst case is losing the most recent
change, not the whole file.

The live data file (data/tasks.json) is the single source of truth at runtime.
On first run it is created by seeding from data/seed_tasks.json (the raw task
definitions checked into git) with `next_due` computed relative to *today*.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
from datetime import date

import scheduler

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
SEED_FILE = os.path.join(DATA_DIR, "seed_tasks.json")
DATA_FILE = os.path.join(DATA_DIR, "tasks.json")

SCHEMA_VERSION = 2

# A single process-wide lock serialises reads/writes. The app is single-user
# and low-traffic, so a coarse lock is simpler and plenty fast.
_lock = threading.Lock()


def _atomic_write(path: str, data: dict) -> None:
    """Write `data` as pretty JSON to `path` atomically."""
    directory = os.path.dirname(path)
    fd, tmp_path = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)  # atomic on POSIX and Windows
    except Exception:
        # Clean up the temp file if anything went wrong before the replace.
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def _seed_state(today: date) -> dict:
    """Build the initial state dict from the checked-in seed definitions."""
    with open(SEED_FILE, "r", encoding="utf-8") as fh:
        seed_tasks = json.load(fh)

    return {
        "version": SCHEMA_VERSION,
        "tasks": [_new_task(raw, today) for raw in seed_tasks],
        "history": [],
    }


def _date_to_str(d: date | None) -> str | None:
    return d.isoformat() if d is not None else None


def last_done(state: dict, task_id: str) -> date | None:
    """The date a task was most recently completed, or None."""
    stamps = [h["completed_at"] for h in state.get("history", []) if h["task_id"] == task_id]
    return date.fromisoformat(max(stamps)[:10]) if stamps else None


def _migrate(state: dict, today: date) -> bool:
    """Bring a live state up to date with the checked-in seed. Returns True if
    anything changed.

    Every load: fields missing from a live task (e.g. `time_estimate`, `months`)
    are added. Existing values are never overwritten, so user edits survive.

    Once, going to version 2: tasks new to the seed are added, and tasks that
    now have a right time of year move to it.
    """
    try:
        with open(SEED_FILE, "r", encoding="utf-8") as fh:
            seed = json.load(fh)
    except (OSError, ValueError):
        return False
    seed_by_id = {t["id"]: t for t in seed}

    changed = False
    for task in state.get("tasks", []):
        raw = seed_by_id.get(task.get("id"), {})
        for key, value in raw.items():
            # `months` was chosen to suit the seed's own frequency.
            if key == "months" and task.get("frequency") != raw["frequency"]:
                continue
            if key not in task:
                task[key] = value
                changed = True

    if state.get("version", 1) < 2:
        have = {t["id"] for t in state["tasks"]}
        for task in state["tasks"]:
            if task.get("months") and task.get("next_due"):
                task["next_due"] = _date_to_str(
                    scheduler.reschedule(task, last_done(state, task["id"]), today))
        for raw in seed:
            if raw["id"] not in have:
                state["tasks"].append(_new_task(raw, today))
        state["version"] = 2
        changed = True
    return changed


def _new_task(raw: dict, today: date) -> dict:
    task = {"active": True, **raw}
    task["next_due"] = _date_to_str(scheduler.seed_next_due(task, today))
    return task


def _read(today: date) -> dict:
    """Load the state, seeding or migrating the file if needed. Call with _lock held."""
    if not os.path.exists(DATA_FILE):
        state = _seed_state(today)
        _atomic_write(DATA_FILE, state)
        return state
    with open(DATA_FILE, "r", encoding="utf-8") as fh:
        state = json.load(fh)
    version = state.get("version", 1)
    if _migrate(state, today):
        if version < SCHEMA_VERSION:  # keep the original in case we need it back
            shutil.copy2(DATA_FILE, f"{DATA_FILE}.v{version}.bak")
        _atomic_write(DATA_FILE, state)
    return state


def load_state(today: date | None = None) -> dict:
    """Load the live state, seeding the data file on first run."""
    with _lock:
        return _read(today or date.today())


def mutate(fn):
    """Load state, apply `fn(state)` (which may return a value), persist, and
    return whatever `fn` returned. The whole read-modify-write is locked."""
    with _lock:
        state = _read(date.today())
        result = fn(state)
        _atomic_write(DATA_FILE, state)
        return result


def revert_last_completion(state: dict, task_id: str, prev_due):
    """Pure state transform (no I/O): undo the most recent completion of a task
    by removing its latest history entry and restoring next_due to `prev_due`.

    Returns the task dict, or None if the task_id isn't present. Only the single
    most-recent entry for that task is removed; other tasks' history and any
    earlier completions of this task are left untouched. Backs the Undo
    affordance (app.py's /uncomplete route).
    """
    task = next((t for t in state.get("tasks", []) if t.get("id") == task_id), None)
    if task is None:
        return None
    history = state.get("history", [])
    latest_i = None
    for i, h in enumerate(history):
        if h.get("task_id") != task_id:
            continue
        if latest_i is None or h.get("completed_at", "") > history[latest_i].get("completed_at", ""):
            latest_i = i
    if latest_i is not None:
        history.pop(latest_i)
    task["next_due"] = prev_due
    return task
