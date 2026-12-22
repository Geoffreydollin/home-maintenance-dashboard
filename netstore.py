"""
netstore.py
===========

Tiny persistence for the Network Monitor. Only the *stable* bits are kept on
disk: when each device (by MAC) was first seen, and any friendly label the user
has assigned. Everything else (current IP, online status, activity) is live and
rebuilt in memory by the collector on each run.

This file holds personal home-network data (MACs), so like data/tasks.json it is
gitignored and only ever flows to the user's PRIVATE backup -- never the public
code repo. Writes reuse storage's atomic-write helper.
"""

from __future__ import annotations

import json
import os
import threading

import storage

NET_FILE = os.path.join(storage.DATA_DIR, "network_devices.json")

_lock = threading.Lock()


def load() -> dict:
    """Return {mac: {"first_seen": iso, "label": str}} (empty on first run)."""
    with _lock:
        if not os.path.exists(NET_FILE):
            return {}
        try:
            with open(NET_FILE, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}


def save(data: dict) -> None:
    with _lock:
        storage._atomic_write(NET_FILE, data)
