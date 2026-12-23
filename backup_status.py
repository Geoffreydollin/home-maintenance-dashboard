"""
backup_status.py
================

Is the nightly backup (deploy/backup.sh) actually working? A backup that quietly
stops is the kind of failure nobody notices until they need it, so the kiosk
shows a banner when this reports a problem.

Read-only and local: it looks at the newest snapshot's age and whether the
backup repo has commits that never reached the remote. It never contacts the
network itself.
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time

_DIR = os.path.dirname(os.path.abspath(__file__))
_CONF = os.path.join(_DIR, "deploy", "backup.conf")
_STALE_AFTER = 50 * 3600    # daily job: two missed nights, plus slack
_CACHE_TTL = 600

_lock = threading.Lock()
_cache: dict = {"data": None, "at": 0.0}


def _backup_dir() -> str:
    """BACKUP_DIR from backup.conf if set there, else backup.sh's default."""
    path = "${HOME}/home-dashboard-backups"
    try:
        with open(_CONF, encoding="utf-8") as f:
            m = re.search(r'^\s*BACKUP_DIR=["\']?([^"\'\n#]+)', f.read(), re.M)
            if m:
                path = m.group(1).strip()
    except OSError:
        pass
    return os.path.expanduser(os.path.expandvars(path))


def _oldest_unpushed(repo: str):
    """Epoch time of the oldest commit not on the remote, or None."""
    if not os.path.isdir(os.path.join(repo, ".git")):
        return None
    res = subprocess.run(
        ["git", "-C", repo, "log", "--format=%ct", "HEAD", "--not", "--remotes"],
        capture_output=True, text=True, timeout=10)
    stamps = res.stdout.split() if res.returncode == 0 else []
    return int(stamps[-1]) if stamps else None


def check(repo: str, now: float) -> dict:
    history = os.path.join(repo, "history")
    try:
        times = [e.stat().st_mtime for e in os.scandir(history)
                 if e.name.startswith("tasks-")]
    except OSError:
        return {"configured": False, "problem": None}   # e.g. a dev machine
    newest = max(times, default=0)
    if now - newest > _STALE_AFTER:
        return {"configured": True, "problem": "stale"}
    try:
        unpushed = _oldest_unpushed(repo)
    except (OSError, ValueError, subprocess.SubprocessError):
        unpushed = None
    if unpushed is not None and now - unpushed > _STALE_AFTER:
        return {"configured": True, "problem": "not_pushed"}
    return {"configured": True, "problem": None}


def get() -> dict:
    now = time.time()
    with _lock:
        if _cache["data"] is None or now - _cache["at"] > _CACHE_TTL:
            _cache["data"], _cache["at"] = check(_backup_dir(), now), now
        return dict(_cache["data"])
