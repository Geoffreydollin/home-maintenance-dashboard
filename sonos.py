"""
sonos.py
========

Play, pause, skip and volume for Sonos speakers, using the UPnP interface each
speaker offers on the home network. No account and no cloud. It controls what is
already playing; choosing music stays in the Sonos (or Spotify, Apple...) app.

Speakers play in groups, and commands go to a group's coordinator. Any one
speaker can describe all the groups.
"""

from __future__ import annotations

import ipaddress
import re
import threading
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

import network

PORT = 1400
TIMEOUT = 4
VOLUME_STEP = 5
_SERVICES = {   # service -> control path
    "AVTransport": "/MediaRenderer/AVTransport/Control",
    "GroupRenderingControl": "/MediaRenderer/GroupRenderingControl/Control",
    "ZoneGroupTopology": "/ZoneGroupTopology/Control",
}

_FILE_NAME = re.compile(r"\S*(\w=\w|\.(m3u8?|pls|aac|mp3))\S*")   # what radio puts in the title

_lock = threading.Lock()
_last_seen: list[str] = []   # speakers that answered before, tried first


class SonosError(Exception):
    """The speaker can't be reached, or can't do that right now."""


def _call(base: str, service: str, action: str, **args) -> dict:
    """One SOAP request. Returns the reply's fields as text."""
    urn = f"urn:schemas-upnp-org:service:{service}:1"
    fields = "".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in args.items())
    body = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:{action} xmlns:u="{urn}">{fields}</u:{action}></s:Body></s:Envelope>')
    req = urllib.request.Request(base + _SERVICES[service], data=body.encode(), headers={
        "Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": f'"{urn}#{action}"'})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
            root = ET.fromstring(res.read())
    except urllib.error.HTTPError as err:
        raise SonosError("the speaker can't do that right now") from err
    except (OSError, ET.ParseError) as err:
        raise SonosError("can't reach the speaker") from err
    return {node.tag: node.text or "" for reply in root.iter(f"{{{urn}}}{action}Response")
            for node in reply}


def _parse_groups(xml: str) -> list[dict]:
    """[{id, name, base}] from a ZoneGroupState document."""
    groups = []
    for group in ET.fromstring(xml).iter("ZoneGroup"):
        # Invisible members are the second half of a stereo pair, a Sub, and so on.
        members = [m for m in group.iter("ZoneGroupMember") if m.get("Invisible") != "1"]
        lead = next((m for m in members if m.get("UUID") == group.get("Coordinator")), None)
        if lead is None:
            continue
        url = urlsplit(lead.get("Location", ""))
        try:
            if not ipaddress.ip_address(url.hostname or "").is_private:
                continue           # never talk to anything outside the house
        except ValueError:
            continue
        names = [lead.get("ZoneName")] + sorted(m.get("ZoneName") for m in members if m is not lead)
        groups.append({"id": lead.get("UUID"), "name": " + ".join(names),
                       "base": f"http://{url.hostname}:{url.port or PORT}"})
    return sorted(groups, key=lambda g: g["name"].lower())


def _groups() -> list[dict]:
    """Every group of speakers that's on. Empty if there are none; SonosError if
    there are speakers but none answers."""
    known = [f"http://{d['ip']}:{PORT}" for d in network.get_devices()
             if d["vendor"] == "Sonos" and d["ip"]]
    error = None
    for base in dict.fromkeys(_last_seen + known):
        try:
            reply = _call(base, "ZoneGroupTopology", "GetZoneGroupState")
            groups = _parse_groups(reply.get("ZoneGroupState", ""))
        except (SonosError, ET.ParseError) as err:
            error = err
            continue
        _last_seen[:] = [g["base"] for g in groups]
        return groups
    if error:
        raise SonosError("can't reach the speakers") from error
    return []


# --------------------------------------------------------------------------- #
# View
# --------------------------------------------------------------------------- #
def _parse_track(xml: str, base: str) -> dict:
    """Title, artist and artwork from a track's DIDL-Lite description."""
    track = {"title": "", "artist": "", "art": None}
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:       # empty, or "NOT_IMPLEMENTED"
        return track
    found = {node.tag.rsplit("}", 1)[-1]: (node.text or "").strip() for node in root.iter()}
    # On radio the title is often a file name, and streamContent has the song.
    live = found.get("streamContent", "")
    live = "" if live.startswith("ZPSTR_") or "TYPE=" in live else live
    title = found.get("title", "")
    track["title"] = live or ("" if _FILE_NAME.fullmatch(title) else title)
    track["artist"] = found.get("creator", "") or found.get("albumArtist", "")
    # Artwork served by the speaker itself. Anything else would be an outside site.
    if found.get("albumArtURI", "").startswith("/getaa"):
        track["art"] = base + found["albumArtURI"]
    return track


def _status(group: dict) -> dict:
    base = group["base"]
    state = _call(base, "AVTransport", "GetTransportInfo", InstanceID=0)["CurrentTransportState"]
    actions = _call(base, "AVTransport", "GetCurrentTransportActions", InstanceID=0).get("Actions", "")
    track = _call(base, "AVTransport", "GetPositionInfo", InstanceID=0)
    volume = _call(base, "GroupRenderingControl", "GetGroupVolume", InstanceID=0)["CurrentVolume"]
    can = {a.strip() for a in actions.split(",")}
    return {
        "id": group["id"], "name": group["name"], "volume": int(volume),
        "playing": state in ("PLAYING", "TRANSITIONING"),
        "loaded": bool(track.get("TrackURI")),
        "can": {"play": "Play" in can, "pause": bool({"Pause", "Stop"} & can),
                "next": "Next" in can, "previous": "Previous" in can},
        **_parse_track(track.get("TrackMetaData", ""), base),
    }


def view() -> dict:
    """status: ok, none (no speakers on the network) or offline."""
    with _lock:
        try:
            groups = _groups()
        except SonosError:
            return {"status": "offline", "groups": []}
        out = []
        for group in groups:
            try:
                out.append(_status(group))
            except (SonosError, KeyError, ValueError):
                continue           # just switched off; the rest still work
    return {"status": "ok" if out else "offline" if groups else "none", "groups": out}


# --------------------------------------------------------------------------- #
# Actions
# --------------------------------------------------------------------------- #
def _pause(base: str) -> None:
    try:
        _call(base, "AVTransport", "Pause", InstanceID=0)
    except SonosError:             # live radio can only be stopped
        _call(base, "AVTransport", "Stop", InstanceID=0)


def _nudge(amount: int):
    def run(base: str) -> None:
        # The snapshot makes a group's speakers keep their balance.
        _call(base, "GroupRenderingControl", "SnapshotGroupVolume", InstanceID=0)
        _call(base, "GroupRenderingControl", "SetRelativeGroupVolume", InstanceID=0, Adjustment=amount)
    return run


ACTIONS = {
    "play": lambda base: _call(base, "AVTransport", "Play", InstanceID=0, Speed=1),
    "pause": _pause,
    "next": lambda base: _call(base, "AVTransport", "Next", InstanceID=0),
    "previous": lambda base: _call(base, "AVTransport", "Previous", InstanceID=0),
    "louder": _nudge(VOLUME_STEP),
    "quieter": _nudge(-VOLUME_STEP),
}


def apply(payload: dict) -> dict:
    """Run one action on one group. Raises ValueError on bad input, SonosError if
    it didn't work. The address always comes from the speakers, never the caller."""
    action = ACTIONS.get(str(payload.get("action")))
    if action is None:
        raise ValueError("unknown action")
    with _lock:
        group = next((g for g in _groups() if g["id"] == payload.get("id")), None)
        if group is None:
            raise SonosError("that speaker isn't there any more")
        action(group["base"])
    return {"ok": True}
