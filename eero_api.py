"""
eero_api.py
===========

A tiny, dependency-free client for eero's *undocumented* cloud API -- the same
API the eero phone app uses. It gives us the things passive LAN scanning can't:
the friendly device names you set in the eero app, wired-vs-wireless, which eero
node a device is on, and **per-device data usage over a window (bytes down/up)**.

Note on live throughput: eero *does* have a real-time per-device Mbps feed, but
its backend only serves it to a recent **mobile-app** session (the `device_usage`
capability requires `has_min_mobile_version`), so an API client always reads 0
there. What an API client *can* get is per-device totals over a time window via
`networks/<id>/data_usage/devices` -- i.e. "who used the most data in the last
24h", which is the more useful figure for an at-a-glance wall display anyway.

This is a reverse-engineered API: Amazon/eero don't support or document it and
could change it at any time, so every call is best-effort and the collector
degrades gracefully if it breaks.

Auth model (no password -- one-time, done by eero_login.py):
    POST /2.2/login          {"login": "<email or phone>"}  -> data.user_token
    POST /2.2/login/verify   {"code": "<sms/email code>"}   (Cookie: s=<token>)
    ... thereafter every request sends  Cookie: s=<token>
    POST /2.2/login/refresh                                  -> new user_token

The session token is as sensitive as an account password, so it lives only in
data/eero_token.json (gitignored, private-backup only) -- never the public repo.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

import storage

API = "https://api-user.e2ro.com/2.2/"
TOKEN_FILE = os.path.join(storage.DATA_DIR, "eero_token.json")
_UA = "home-dashboard-network/1.0"   # generic; no personal info in the UA
_TIMEOUT = 15
USAGE_WINDOW_HOURS = 24              # per-device data-usage window we report


class EeroError(Exception):
    """Any eero API failure."""


class EeroAuthError(EeroError):
    """The session token is missing/expired -- re-run eero_login.py."""


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
def _safe_json(text: str):
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def _request(method: str, path: str, token: str | None = None, body: dict | None = None):
    """Make one API call and return its `data` payload (raises on error)."""
    url = API + path.lstrip("/")
    raw_body = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=raw_body, method=method)
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", _UA)
    if token:
        req.add_header("Cookie", f"s={token}")

    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            text = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", "replace")
        meta = (_safe_json(text) or {}).get("meta", {})
        err = meta.get("error", "")
        if exc.code == 401 or "refresh" in str(err) or "session" in str(err):
            raise EeroAuthError(str(err) or f"HTTP {exc.code}")
        raise EeroError(f"HTTP {exc.code}: {err or text[:160]}")
    except urllib.error.URLError as exc:
        raise EeroError(f"network error: {exc.reason!r}")

    payload = _safe_json(text)
    if not isinstance(payload, dict):
        raise EeroError("non-JSON response from eero")
    meta = payload.get("meta", {})
    code = meta.get("code")
    if code not in (200, 201):
        err = meta.get("error", "")
        if code == 401 or "refresh" in str(err) or "session" in str(err):
            raise EeroAuthError(str(err) or f"api code {code}")
        raise EeroError(f"eero api code {code}: {err}")
    return payload.get("data", {})


# --------------------------------------------------------------------------- #
# Auth
# --------------------------------------------------------------------------- #
def login(identifier: str) -> str:
    """Start sign-in; eero sends a code to the phone/email. Returns a token."""
    data = _request("POST", "login", body={"login": identifier})
    token = (data or {}).get("user_token")
    if not token:
        raise EeroError("login did not return a user_token")
    return token


def verify(user_token: str, code: str) -> str:
    """Confirm the SMS/email code; the pre-verify token becomes the session."""
    _request("POST", "login/verify", token=user_token, body={"code": str(code).strip()})
    return user_token


def refresh(token: str) -> str:
    """Exchange a (possibly stale) token for a fresh one."""
    data = _request("POST", "login/refresh", token=token)
    return (data or {}).get("user_token") or token


# --------------------------------------------------------------------------- #
# Pure parsing helpers (unit-tested in test_eero.py)
# --------------------------------------------------------------------------- #
def _first_ip(d: dict) -> str:
    if d.get("ip"):
        return str(d["ip"])
    ips = d.get("ips")
    if isinstance(ips, list) and ips:
        first = ips[0]
        if isinstance(first, dict):
            return str(first.get("ip") or first.get("address") or "")
        return str(first)
    return ""


def _node_name(d: dict) -> str:
    src = d.get("source")
    if isinstance(src, dict):
        return str(src.get("location") or src.get("display_name") or src.get("name") or "")
    if isinstance(src, str):
        return src
    return ""


def _int(v) -> int:
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        return 0


def _conn(d: dict) -> str:
    if d.get("wireless") is True:
        return "wifi"
    if d.get("wireless") is False:
        return "wired"
    ct = str(d.get("connection_type") or "").lower()
    if "wire" in ct and "wireless" not in ct:
        return "wired"
    if "wireless" in ct or "wifi" in ct or "wi-fi" in ct:
        return "wifi"
    return ""


def parse_device(d: dict) -> dict:
    """Normalize one eero device object into our registry's shape.

    Defensive about eero's field names (nickname/hostname, ip/ips) since the
    undocumented API has been seen to vary. Data usage is merged in separately
    (see parse_usage / fetch_all) because it comes from a different endpoint.
    """
    nick = d.get("nickname")
    if nick in (None, "", "None"):
        nick = ""
    name = nick or d.get("display_name") or d.get("hostname") or ""
    return {
        "mac": d.get("mac") or "",
        "ip": _first_ip(d),
        "name": name.strip(),
        "manufacturer": d.get("manufacturer") or "",
        "conn": _conn(d),
        "node": _node_name(d),
        "device_type": d.get("device_type") or "",
        "connected": bool(d.get("connected")),
    }


def parse_usage(d: dict) -> dict:
    """Normalize one `data_usage/devices` entry: bytes downloaded / uploaded."""
    return {
        "mac": (d.get("mac") or "").lower(),
        "dl_bytes": _int(d.get("download")),
        "ul_bytes": _int(d.get("upload")),
    }


def _window_iso(hours: int):
    """(start, end) ISO-8601 UTC strings spanning the last `hours`."""
    now = datetime.now(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return (now - timedelta(hours=hours)).strftime(fmt), now.strftime(fmt)


def network_id(url: str) -> str | None:
    m = re.search(r"/networks/(\d+)", url or "")
    return m.group(1) if m else None


def network_urls(account: dict) -> list[str]:
    nets = ((account or {}).get("networks") or {}).get("data") or []
    return [n.get("url") for n in nets if isinstance(n, dict) and n.get("url")]


# --------------------------------------------------------------------------- #
# High-level fetch
# --------------------------------------------------------------------------- #
def _network_ids(token: str) -> list[str]:
    account = _request("GET", "account", token=token)
    return [nid for url in network_urls(account) if (nid := network_id(url))]


def _devices_for_net(token: str, nid: str) -> list[dict]:
    devs = _request("GET", f"networks/{nid}/devices", token=token)
    return devs if isinstance(devs, list) else []


def _usage_for_net(token: str, nid: str, hours: int) -> list[dict]:
    start, end = _window_iso(hours)
    data = _request("GET", f"networks/{nid}/data_usage/devices?start={start}&end={end}", token=token)
    vals = data.get("values") if isinstance(data, dict) else None
    return vals if isinstance(vals, list) else []


def _raw_devices_for_token(token: str) -> list[dict]:
    raw: list[dict] = []
    for nid in _network_ids(token):
        raw.extend(_devices_for_net(token, nid))
    return raw


def raw_devices(token: str) -> list[dict]:
    """Raw (unparsed) device dicts -- used by eero_login.py to show the schema."""
    return _raw_devices_for_token(token)


def merge_usage(devices: list[dict], usage: list[dict]) -> list[dict]:
    """Attach per-device usage bytes onto parsed device records, matched by MAC."""
    by_mac = {u["mac"]: u for u in (parse_usage(x) for x in usage) if u["mac"]}
    out = []
    for dev in devices:
        rec = parse_device(dev)
        u = by_mac.get((rec["mac"] or "").lower())
        rec["dl_bytes"] = u["dl_bytes"] if u else 0
        rec["ul_bytes"] = u["ul_bytes"] if u else 0
        out.append(rec)
    return out


def _fetch_all_for_token(token: str, hours: int) -> list[dict]:
    out: list[dict] = []
    for nid in _network_ids(token):
        out.extend(merge_usage(_devices_for_net(token, nid),
                               _usage_for_net(token, nid, hours)))
    return out


def fetch_all(token: str, hours: int = USAGE_WINDOW_HOURS) -> tuple[list[dict], str]:
    """Return (devices with usage, token), refreshing the token once on auth error.

    Each record carries name/conn/node/connected plus dl_bytes/ul_bytes over the
    last `hours`. One on-demand call does account -> devices + data_usage/devices.
    """
    try:
        return _fetch_all_for_token(token, hours), token
    except EeroAuthError:
        new_token = refresh(token)          # may itself raise EeroAuthError
        return _fetch_all_for_token(new_token, hours), new_token


# --------------------------------------------------------------------------- #
# Token storage (gitignored; private data)
# --------------------------------------------------------------------------- #
def load_token() -> str | None:
    try:
        with open(TOKEN_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh).get("token") or None
    except (OSError, ValueError):
        return None


def save_token(token: str) -> None:
    storage._atomic_write(TOKEN_FILE, {
        "token": token,
        "saved_at": datetime.fromtimestamp(time.time(), timezone.utc).astimezone().isoformat(timespec="seconds"),
    })
