"""
app.py
======

Flask backend for the Home Maintenance Dashboard. Serves a single-page web app
(templates/index.html + static assets) and a small JSON API. All state lives in
data/tasks.json (see storage.py).

Run locally:   python app.py
On the Pi:     gunicorn-free; runs via systemd using the Flask dev server bound
               to 127.0.0.1 (single local user, kiosk only -- see README).
"""

from __future__ import annotations

import hashlib
import os
import uuid
from datetime import date, datetime

from flask import Flask, jsonify, render_template, request, send_from_directory

import alerts
import backup_status
import calendar_feed
import equipment
import family
import home_facts
import hue
import network
import scheduler
import sonos
import storage
import weather

app = Flask(__name__)

# Personal photos shown as the Home overview's ambient background. Stored in
# data/photos/ (gitignored, LOCAL to each Pi -- never committed to the public
# repo) and dropped in via the Samba share (see deploy/setup-photos-share.sh).
PHOTOS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "photos")
PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
os.makedirs(PHOTOS_DIR, exist_ok=True)



def _frontend_files() -> tuple[str, list[str]]:
    """A version stamp for the front end, and the URLs that make it up. The kiosk
    page compares the stamp to reload itself after a deploy (see core.js), and
    the service worker caches the files (see templates/sw.js)."""
    digest, urls = hashlib.sha256(), ["/"]
    for folder in ("templates", "static"):
        for base, dirs, names in os.walk(os.path.join(app.root_path, folder)):
            dirs.sort()
            for name in sorted(names):
                path = os.path.join(base, name)
                with open(path, "rb") as f:
                    digest.update(name.encode() + f.read())
                if folder == "static":
                    urls.append("/" + os.path.relpath(path, app.root_path).replace(os.sep, "/"))
    return digest.hexdigest()[:12], urls


FRONTEND_VERSION, FRONTEND_URLS = _frontend_files()

# Start the passive LAN monitor (background daemon threads; no-op on a host
# without `ip`, where it serves sample data instead). Guarded against double
# start, so importing this module more than once is safe.
network.start()


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _find_task(state: dict, task_id: str) -> dict | None:
    for task in state["tasks"]:
        if task["id"] == task_id:
            return task
    return None


def _task_view(task: dict, today: date) -> dict:
    """A task as the front end sees it: seasonal pausing already applied."""
    due, paused = scheduler.effective_due(task, today)
    return {**task, "next_due": due.isoformat() if due else None, "paused": paused,
            "interval_days": scheduler.interval_days(task)}


def _log_completion(state: dict, task_id: str, when: datetime) -> None:
    state.setdefault("history", []).append(
        {"task_id": task_id, "completed_at": when.isoformat(timespec="seconds")}
    )


# --------------------------------------------------------------------------- #
# Page
# --------------------------------------------------------------------------- #
@app.route("/")
def index():
    return render_template("index.html", version=FRONTEND_VERSION)


@app.route("/sw.js")
def service_worker():
    """Served from the root (not /static) so it can cover the whole site."""
    body = render_template("sw.js", version=FRONTEND_VERSION, files=FRONTEND_URLS)
    return app.response_class(body, mimetype="text/javascript",
                              headers={"Cache-Control": "no-cache"})


@app.route("/healthz")
def healthz():
    """Tiny liveness probe. The kiosk launcher waits on this before opening
    Chromium, and it's a cheap target for any external uptime check."""
    return jsonify({"ok": True})


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #
@app.route("/api/state")
def api_state():
    """Return the full live state plus today's date so the client and server
    agree on what 'today' is for due-date math."""
    state = storage.load_state()
    today = date.today()
    return jsonify(
        {
            "today": today.isoformat(),
            "tasks": [_task_view(t, today) for t in state["tasks"]],
            "history": state.get("history", []),
        }
    )


@app.route("/api/tasks/<task_id>/complete", methods=["POST"])
def api_complete(task_id):
    """Mark a task complete. Recurring tasks are rescheduled; as_needed tasks
    are simply cleared from the active lists. Either way a history entry is
    recorded."""
    now = datetime.now()
    today = now.date()

    def _do(state):
        task = _find_task(state, task_id)
        if task is None:
            return None
        _log_completion(state, task_id, now)
        next_due = scheduler.compute_next_due(task, today)
        task["next_due"] = next_due.isoformat() if next_due else None
        return task

    task = storage.mutate(_do)
    if task is None:
        return jsonify({"error": "task not found"}), 404
    return jsonify(task)


@app.route("/api/tasks/<task_id>/uncomplete", methods=["POST"])
def api_uncomplete(task_id):
    """Reverse the most recent completion of a task: drop its latest history
    entry and restore next_due to the client-supplied prior value. Backs the
    'Undo' affordance after an accidental 'Done' tap on the touch kiosk. The
    client sends the task's pre-completion next_due (may be null)."""
    body = request.get_json(silent=True) or {}
    prev_due = body.get("next_due")  # may legitimately be None (as_needed)

    task = storage.mutate(
        lambda state: storage.revert_last_completion(state, task_id, prev_due)
    )
    if task is None:
        return jsonify({"error": "task not found"}), 404
    return jsonify(task)


@app.route("/api/tasks/<task_id>/trigger", methods=["POST"])
def api_trigger(task_id):
    """Surface an as_needed task on the dashboard as 'due now'."""
    def _do(state):
        task = _find_task(state, task_id)
        if task is None:
            return None
        task["next_due"] = date.today().isoformat()
        return task

    task = storage.mutate(_do)
    if task is None:
        return jsonify({"error": "task not found"}), 404
    return jsonify(task)


@app.route("/api/tasks/<task_id>", methods=["PATCH"])
def api_update(task_id):
    """Edit a task: diy_status, priority, active (soft-delete / restore),
    next_due (snooze / reschedule), or its schedule: frequency, interval, months,
    days_of_week. Only whitelisted, valid fields are accepted; a schedule change
    recomputes next_due."""
    payload = request.get_json(silent=True) or {}
    allowed = {"diy_status", "priority", "frequency", "active", "next_due"}
    valid = {
        "diy_status": {"diy", "hire", "either"},
        "priority": PRIORITIES,
        "frequency": scheduler.RECURRING_FREQUENCIES | {"as_needed"},
        "active": {True, False},
    }

    def _valid_next_due(value):
        # Accept null (clear) or a YYYY-MM-DD string that actually parses.
        if value is None:
            return True
        if not isinstance(value, str):
            return False
        try:
            date.fromisoformat(value)
            return True
        except ValueError:
            return False

    def _do(state):
        task = _find_task(state, task_id)
        if task is None:
            return None
        for key, value in payload.items():
            if key not in allowed:
                continue
            if key in valid and value not in valid[key]:
                continue
            if key == "next_due" and not _valid_next_due(value):
                continue
            task[key] = value
        if _apply_schedule(task, payload) and "next_due" not in payload:
            due = scheduler.reschedule(task, storage.last_done(state, task_id), date.today())
            task["next_due"] = due.isoformat() if due else None
        return task

    task = storage.mutate(_do)
    if task is None:
        return jsonify({"error": "task not found"}), 404
    return jsonify(task)


PRIORITIES = {"low", "medium", "high", "critical"}


def _apply_schedule(task: dict, payload: dict) -> bool:
    """Copy the valid schedule fields of `payload` onto `task`. Returns True if
    any were present."""
    touched = payload.get("frequency") == task["frequency"]
    if scheduler.valid_interval(payload.get("interval")):
        task["frequency"] = "custom"
        task["interval"] = {k: payload["interval"][k] for k in ("every", "unit")}
        touched = True
    if "months" in payload and scheduler.valid_months(payload["months"]):
        months = sorted(set(payload["months"] or []))
        task["months"] = months if 0 < len(months) < 12 else None
        touched = True
    days = payload.get("days_of_week")
    if isinstance(days, list) and all(d in scheduler.WEEKDAYS for d in days):
        # Keep anything else in there, such as the trash task's time_of_day.
        schedule = {k: v for k, v in (task.get("schedule") or {}).items()
                    if k not in ("day_of_week", "days_of_week")}
        if days:
            schedule["days_of_week"] = days
        task["schedule"] = schedule
        touched = True
    return touched


@app.route("/api/tasks", methods=["POST"])
def api_create():
    """Add a task of the household's own: name, category, and a schedule."""
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name") or "").strip()[:80]
    if not name:
        return jsonify({"error": "name required"}), 400
    today = date.today()
    task = {
        "id": f"own-{uuid.uuid4().hex[:10]}",
        "name": name,
        "category": str(payload.get("category") or "").strip()[:40] or "Household routine",
        "frequency": "monthly",
        "diy_status": "diy",
        "priority": payload.get("priority") if payload.get("priority") in PRIORITIES else "medium",
        "time_estimate": None,
        "florida_specific": False,
        "active": True,
        "description": "",
        "video_url": None,
        "next_due": None,
    }
    if payload.get("frequency") == "as_needed":
        task["frequency"] = "as_needed"
    _apply_schedule(task, payload)
    due = scheduler.reschedule(task, None, today)
    task["next_due"] = due.isoformat() if due else None
    storage.mutate(lambda state: state["tasks"].append(task))
    return jsonify(task), 201


@app.route("/api/network/devices")
def api_network_devices():
    """Live snapshot of devices on the LAN plus a short summary.

    `?refresh=1` asks for a one-shot eero cloud pull (names, wired/wifi, node,
    per-device data usage). The Network app sends it when opened / on Refresh, so
    eero is only contacted while someone is looking -- never on a background timer.
    """
    if request.args.get("refresh"):
        network.kick_eero()
    return jsonify({"summary": network.summary(), "devices": network.get_devices()})


@app.route("/api/network/devices/<mac>", methods=["PATCH"])
def api_network_label(mac):
    """Set a friendly label on a device (the only user-editable field)."""
    payload = request.get_json(silent=True) or {}
    if "label" not in payload:
        return jsonify({"error": "label required"}), 400
    if not network.set_label(mac, payload.get("label")):
        return jsonify({"error": "device not found"}), 404
    return jsonify({"ok": True})


@app.route("/api/photos")
def api_photos():
    """List the photo filenames available for the ambient background, plus a
    `version` stamp (newest mtime) so the client can notice when the Samba share
    gains or loses photos and refresh its rotation without a reboot."""
    names, newest = [], 0.0
    try:
        with os.scandir(PHOTOS_DIR) as it:
            for entry in it:
                if not entry.is_file():
                    continue
                if os.path.splitext(entry.name)[1].lower() not in PHOTO_EXTS:
                    continue
                names.append(entry.name)
                newest = max(newest, entry.stat().st_mtime)
    except OSError:
        pass
    names.sort()
    return jsonify({"photos": names, "count": len(names), "version": int(newest)})


@app.route("/photos/<path:name>")
def serve_photo(name):
    """Serve one photo. send_from_directory rejects path traversal, so only
    files actually inside data/photos/ are reachable."""
    return send_from_directory(PHOTOS_DIR, name, max_age=3600)


@app.route("/api/weather")
def api_weather():
    """Current conditions + short forecast, cached server-side (~20 min) so the
    client only talks to localhost. See weather.py."""
    return jsonify(weather.get())


@app.route("/api/notices")
def api_notices():
    """What the shell may need to interrupt for: severe-weather alerts and a
    failing backup. Both are cached server-side. See alerts.py."""
    return jsonify({"weather": alerts.get(), "backup": backup_status.get(),
                    "version": FRONTEND_VERSION})


@app.route("/api/calendar")
def api_calendar():
    """Household events for `days` days from `start` (default: 7 from today).
    See calendar_feed.py."""
    try:
        start = date.fromisoformat(request.args.get("start") or date.today().isoformat())
        days = int(request.args.get("days") or 7)
        return jsonify(calendar_feed.get(start, days))
    except (ValueError, OverflowError):
        return jsonify({"error": "bad start or days"}), 400


@app.route("/api/family", methods=["GET", "POST"])
def api_family():
    """People, chores, shopping and dinners. POST runs one action and returns the
    same view as GET. See family.py."""
    if request.method == "GET":
        return jsonify(family.view())
    payload = request.get_json(silent=True)
    try:
        return jsonify(family.apply(payload if isinstance(payload, dict) else {}))
    except (ValueError, TypeError) as err:
        return jsonify({"error": str(err)}), 400


@app.route("/api/equipment", methods=["GET", "POST"])
def api_equipment():
    """Big things that wear out, and the ten-year replacement plan. POST runs one
    action and returns the same view as GET. See equipment.py."""
    if request.method == "GET":
        return jsonify(equipment.view())
    payload = request.get_json(silent=True)
    try:
        return jsonify(equipment.apply(payload if isinstance(payload, dict) else {}))
    except (ValueError, TypeError) as err:
        return jsonify({"error": str(err)}), 400


@app.route("/api/home-facts", methods=["GET", "POST"])
def api_home_facts():
    """Filter sizes, paint colours, shutoff locations. See home_facts.py."""
    if request.method == "GET":
        return jsonify(home_facts.view())
    payload = request.get_json(silent=True)
    try:
        return jsonify(home_facts.apply(payload if isinstance(payload, dict) else {}))
    except (ValueError, TypeError) as err:
        return jsonify({"error": str(err)}), 400


@app.route("/api/lights", methods=["GET", "POST"])
def api_lights():
    """Hue rooms and scenes. POST runs one action. See hue.py."""
    return _device_api(hue, hue.HueError)


@app.route("/api/music", methods=["GET", "POST"])
def api_music():
    """What the Sonos speakers are playing. POST runs one action. See sonos.py."""
    return _device_api(sonos, sonos.SonosError)


def _device_api(module, failure):
    """GET returns the module's view(). POST returns 400 for a bad request and 502
    when the device itself couldn't do it."""
    if request.method == "GET":
        return jsonify(module.view())
    payload = request.get_json(silent=True)
    try:
        return jsonify(module.apply(payload if isinstance(payload, dict) else {}))
    except ValueError as err:
        return jsonify({"error": str(err)}), 400
    except failure as err:
        return jsonify({"error": str(err)}), 502


@app.route("/api/history")
def api_history():
    """Completion log, newest first, joined with task names for display."""
    state = storage.load_state()
    names = {t["id"]: t["name"] for t in state["tasks"]}
    entries = [
        {
            "task_id": h["task_id"],
            "name": names.get(h["task_id"], h["task_id"]),
            "completed_at": h["completed_at"],
        }
        for h in state.get("history", [])
    ]
    entries.sort(key=lambda e: e["completed_at"], reverse=True)
    return jsonify(entries)


if __name__ == "__main__":
    # Bound to localhost: the dashboard is only ever viewed on the Pi itself.
    app.run(host="127.0.0.1", port=5000, debug=False)
