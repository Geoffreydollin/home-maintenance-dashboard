"""
hue.py
======

Philips Hue lights, straight from the bridge on the home network (its local "CLIP
v2" API). Nothing goes through Philips' cloud.

The bridge hands out a key when someone presses its button (see pair()). That key
can control every light, so it lives only in data/hue.json: gitignored, never
backed up, never returned by our API. If it's lost, connect again on the wall.

The bridge's certificate is signed by Philips rather than a public authority, so
instead we remember its fingerprint when pairing and refuse to send the key to
anything that presents a different one.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import ssl
import threading

import network
import storage

DATA_FILE = os.path.join(storage.DATA_DIR, "hue.json")
TIMEOUT = 5
_UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")

_lock = threading.Lock()   # one conversation with the bridge at a time


class HueError(Exception):
    """The bridge can't be reached, or refused."""


class NotPaired(HueError):
    """No key yet, or the bridge no longer accepts ours."""


# --------------------------------------------------------------------------- #
# Talking to the bridge
# --------------------------------------------------------------------------- #
class _Bridge:
    """One connection. `fingerprint` is checked before anything is sent."""

    def __init__(self, host: str, fingerprint: str | None = None, key: str | None = None):
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE   # checked by fingerprint, below
        self.key = key
        self.conn = http.client.HTTPSConnection(host, timeout=TIMEOUT, context=context)
        try:
            self.conn.connect()
            self.fingerprint = hashlib.sha256(self.conn.sock.getpeercert(True)).hexdigest()
        except OSError as err:
            self.conn.close()
            raise HueError("can't reach the Hue bridge") from err
        if fingerprint and self.fingerprint != fingerprint:
            self.conn.close()
            raise HueError("this isn't the bridge that was connected")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.conn.close()

    def call(self, method: str, path: str, body: dict | None = None):
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["hue-application-key"] = self.key
        try:
            self.conn.request(method, path, json.dumps(body) if body is not None else None, headers)
            res = self.conn.getresponse()
            status, raw = res.status, res.read()
        except (OSError, http.client.HTTPException) as err:
            raise HueError("can't reach the Hue bridge") from err
        if status in (401, 403):
            raise NotPaired("the bridge needs connecting again")
        if status >= 400:
            raise HueError("the bridge is busy, try again" if status in (429, 503)
                           else f"the bridge said no ({status})")
        try:
            return json.loads(raw)
        except ValueError as err:
            raise HueError("the bridge sent something unreadable") from err

    def list(self, kind: str) -> list[dict]:
        return self.call("GET", f"/clip/v2/resource/{kind}").get("data", [])


def _load() -> dict | None:
    try:
        with open(DATA_FILE, encoding="utf-8") as fh:
            saved = json.load(fh)
        return saved if saved.get("key") and saved.get("fingerprint") else None
    except (OSError, ValueError, AttributeError):
        return None


def _candidates() -> list[str]:
    """Addresses that could be a bridge, from the network monitor."""
    return [d["ip"] for d in network.get_devices()
            if d["ip"] and d["vendor"].startswith(("Signify", "Philips"))]


def _find() -> str | None:
    """A bridge we haven't connected to yet. (Other Signify things exist.)"""
    for host in _candidates():
        try:
            with _Bridge(host) as bridge:
                if str(bridge.call("GET", "/api/config").get("modelid", "")).startswith("BSB"):
                    return host
        except HueError:
            continue
    return None


def _connect() -> _Bridge:
    """The paired bridge, following it if the router gave it a new address."""
    saved = _load()
    if saved is None:
        raise NotPaired("not connected yet")
    try:
        return _Bridge(saved["host"], saved["fingerprint"], saved["key"])
    except HueError:
        for host in _candidates():
            if host == saved["host"]:
                continue
            try:
                bridge = _Bridge(host, saved["fingerprint"], saved["key"])
            except HueError:
                continue
            storage._atomic_write(DATA_FILE, {**saved, "host": host})
            return bridge
        raise


# --------------------------------------------------------------------------- #
# View
# --------------------------------------------------------------------------- #
def _build(rooms: list, zones: list, groups: list, scenes: list) -> dict:
    """Join the bridge's separate lists into one entry per room."""
    state = {g["id"]: g for g in groups}
    out = []
    for kind, items in (("room", rooms), ("zone", zones)):
        for item in items:
            light = next((state[s["rid"]] for s in item.get("services", [])
                          if s["rtype"] == "grouped_light" and s["rid"] in state), None)
            if light is None:      # a room with no lights in it
                continue
            on = bool(light.get("on", {}).get("on"))
            level = light.get("dimming", {}).get("brightness")
            out.append({
                "id": light["id"], "name": item["metadata"]["name"], "kind": kind, "on": on,
                "level": max(1, round(level)) if on and level is not None else None,
                "scenes": sorted(
                    ({"id": s["id"], "name": s["metadata"]["name"],
                      "active": s.get("status", {}).get("active", "inactive") != "inactive"}
                     for s in scenes if s["group"]["rid"] == item["id"]),
                    key=lambda s: s["name"].lower()),
            })
    out.sort(key=lambda r: (r["kind"] != "room", r["name"].lower()))
    return {"status": "ok", "rooms": out}


def view() -> dict:
    """status: ok, unpaired, none (no bridge on the network) or offline."""
    with _lock:
        try:
            with _connect() as bridge:
                return _build(*(bridge.list(k) for k in ("room", "zone", "grouped_light", "scene")))
        except NotPaired:
            return {"status": "unpaired" if _find() else "none", "rooms": []}
        except HueError:
            return {"status": "offline", "rooms": []}


# --------------------------------------------------------------------------- #
# Actions
# --------------------------------------------------------------------------- #
def _id(p: dict) -> str:
    # Goes into a URL on the bridge, so nothing but a plain id will do.
    if not _UUID.fullmatch(str(p.get("id"))):
        raise ValueError("bad id")
    return p["id"]


def _set(p: dict) -> dict:
    """Turn a room on or off, or set its brightness (which turns it on)."""
    path, level = f"/clip/v2/resource/grouped_light/{_id(p)}", p.get("level")
    if level is not None:
        if type(level) is not int or not 1 <= level <= 100:
            raise ValueError("bad level")
        body = {"on": {"on": True}, "dimming": {"brightness": level}}
    elif isinstance(p.get("on"), bool):
        body = {"on": {"on": p["on"]}}
    else:
        raise ValueError("nothing to change")
    with _connect() as bridge:
        bridge.call("PUT", path, body)
    return {"ok": True}


def _scene(p: dict) -> dict:
    path = f"/clip/v2/resource/scene/{_id(p)}"
    with _connect() as bridge:
        bridge.call("PUT", path, {"recall": {"action": "active"}})
    return {"ok": True}


def _all_off(p: dict) -> dict:
    with _connect() as bridge:
        for group in bridge.list("grouped_light"):
            if group.get("owner", {}).get("rtype") == "bridge_home":
                bridge.call("PUT", f"/clip/v2/resource/grouped_light/{group['id']}", {"on": {"on": False}})
                return {"ok": True}
    raise HueError("the bridge has no whole-house group")


def _pair(p: dict) -> dict:
    """Ask for a key. The bridge only agrees for a few seconds after its button is
    pressed, so the wall repeats this until it works or the time runs out."""
    host = _find()
    if host is None:
        raise HueError("no Hue bridge found")
    with _Bridge(host) as bridge:
        reply = bridge.call("POST", "/api", {"devicetype": "home-dashboard#wall"})
        first = reply[0] if isinstance(reply, list) and reply else {}
        key = first.get("success", {}).get("username")
        if key:
            storage._atomic_write(DATA_FILE, {
                "host": host, "fingerprint": bridge.fingerprint, "key": key})
        elif first.get("error", {}).get("type") != 101:   # 101: button not pressed
            raise HueError("the bridge refused to connect")
    return {"ok": True, "paired": bool(key)}


ACTIONS = {"set": _set, "scene": _scene, "all_off": _all_off, "pair": _pair}


def apply(payload: dict) -> dict:
    """Run one action. Raises ValueError on bad input, HueError if it didn't work."""
    action = ACTIONS.get(str(payload.get("action")))
    if action is None:
        raise ValueError("unknown action")
    with _lock:
        return action(payload)
