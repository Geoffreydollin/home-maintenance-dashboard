"""
network.py
==========

Tier-1 LAN monitor for the Network app: a live list of devices on the home
network plus a presence/activity signal -- all passive, unprivileged, and with
no router or network changes required.

How it sees devices (nothing here needs root or promiscuous mode):
  * ip neigh  -- the kernel neighbor (ARP/ND) table: IP <-> MAC + reachability.
  * mDNS/Bonjour (zeroconf) -- friendly names, device kind, activity on announce.
  * SSDP/UPnP  -- smart-TV / media / router discovery + activity.
  * an optional gentle ping sweep to coax quiet devices into the neighbor table.

"Activity" here is honestly *presence + announcement chatter + reachability*,
surfaced as active / idle / offline. It is NOT per-device bandwidth (that needs
router stats or DNS/Pi-hole -- a deliberately separate future step).

On a host without `ip` (e.g. a Windows dev box) the collector serves a small
built-in SAMPLE so the UI can be developed in the local preview.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import netstore

_BASE = os.path.dirname(os.path.abspath(__file__))
OUI_FILE = os.path.join(_BASE, "reference", "oui.json")

# --- Tunables (seconds) ---------------------------------------------------- #
NEIGH_POLL_SEC = 8
SSDP_SEARCH_SEC = 45
ACTIVE_WINDOW_SEC = 150          # seen/announced within -> "active"
OFFLINE_AFTER_SEC = 15 * 60      # not seen within -> "offline"
CHATTER_WINDOW_SEC = 300         # window for the per-device activity count
SWEEP_INTERVAL_SEC = 180
EERO_WINDOW_HOURS = 24           # per-device data-usage window we report
EERO_MIN_REFRESH_SEC = 15        # don't hit eero's cloud more often than this

# Hard caps so a device spoofing many MACs/IPs on the LAN can't exhaust memory
# or the SD card. The registry is rebuilt live each run, so dropping overflow is
# harmless; real home networks are far below these.
MAX_DEVICES = 1024               # most in-memory device records we keep
MAX_PENDING = 512                # most IPs buffered awaiting MAC resolution

# Gentle active discovery over the Pi's own /24 (not the whole /22) so quiet
# devices still show up. Opt out with NETWORK_ACTIVE_SWEEP=0.
ACTIVE_SWEEP = os.environ.get("NETWORK_ACTIVE_SWEEP", "1") != "0"

# mDNS service types worth browsing (name/kind/activity signal).
MDNS_TYPES = [
    "_airplay._tcp.local.", "_raop._tcp.local.", "_googlecast._tcp.local.",
    "_spotify-connect._tcp.local.", "_sonos._tcp.local.", "_printer._tcp.local.",
    "_ipp._tcp.local.", "_ipps._tcp.local.", "_pdl-datastream._tcp.local.",
    "_hap._tcp.local.", "_homekit._tcp.local.", "_http._tcp.local.",
    "_workstation._tcp.local.", "_smb._tcp.local.", "_afpovertcp._tcp.local.",
    "_device-info._tcp.local.", "_googlezone._tcp.local.", "_amzn-wplay._tcp.local.",
    "_ssh._tcp.local.", "_sftp-ssh._tcp.local.", "_rfb._tcp.local.",
]

# Ordered (substring -> kind) rules of STRONG service signals. These win over
# vendor. Weak/ambiguous signals (e.g. _spotify-connect, which runs on PCs,
# phones and speakers alike) are handled after vendor -- see kind_from().
_KIND_RULES = [
    ("_googlecast", "Media / Cast"),
    ("amzn-wplay", "Media / Fire TV"),
    ("_airplay", "Apple / AirPlay"),
    ("_raop", "AirPlay speaker"),
    ("_sonos", "Speaker"),
    ("_printer", "Printer"),
    ("_ipp", "Printer"),
    ("_pdl-datastream", "Printer"),
    ("_hap", "HomeKit"),
    ("homekit", "HomeKit"),
    ("mediarenderer", "Smart TV / Media"),
    ("mediaserver", "Media server"),
    ("dial", "Smart TV"),
    ("internetgatewaydevice", "Router / Gateway"),
    ("_workstation", "Computer"),
    ("_smb", "Computer"),
    ("_afpovertcp", "Computer"),
    ("_ssh", "Computer"),
    ("_sftp-ssh", "Computer"),
    ("_rfb", "Computer"),
]

# Weak service signals: considered only after vendor, so a PC advertising e.g.
# Spotify Connect isn't labelled a speaker when its vendor says "computer".
_WEAK_KIND_RULES = [
    ("_spotify-connect", "Speaker"),
]

# Vendor-name hints used when no STRONG service signal classified the device.
_VENDOR_KIND = [
    ("raspberry", "Computer"),
    ("asustek", "Computer"),
    ("micro-star", "Computer"),
    ("gigabyte", "Computer"),
    ("asrock", "Computer"),
    ("dell", "Computer"),
    ("hewlett", "Computer"),
    ("lenovo", "Computer"),
    ("eero", "Router / Gateway"),
    ("ubiquiti", "Router / Gateway"),
    ("netgear", "Router / Gateway"),
    ("tp-link", "Network device"),
    ("espressif", "IoT / ESP"),
    ("amazon", "Amazon device"),
    ("google", "Google device"),
    ("apple", "Apple device"),
    ("sonos", "Speaker"),
    ("roku", "Smart TV / Roku"),
    ("samsung", "Samsung device"),
    ("nest", "Nest device"),
    ("ring", "Ring device"),
]


# --------------------------------------------------------------------------- #
# Pure helpers (unit-tested in test_network.py)
# --------------------------------------------------------------------------- #
_MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")


def normalize_mac(mac: str) -> str | None:
    """Lower-case colon form, or None if it isn't a usable unicast MAC."""
    if not mac:
        return None
    m = mac.strip().lower().replace("-", ":")
    if not _MAC_RE.match(m):
        return None
    if m in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
        return None
    return m


def _load_oui() -> dict:
    try:
        with open(OUI_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


_OUI = _load_oui()


def oui_vendor(mac: str | None) -> str:
    if not mac:
        return ""
    prefix = mac.replace(":", "").upper()[:6]
    return _OUI.get(prefix, "")


def parse_ip_neigh(text: str) -> list[dict]:
    """Parse `ip neigh` output into [{ip, mac, state, family}] rows.

    Example line:
        192.168.1.42 dev wlan0 lladdr 00:00:5e:00:53:42 DELAY
    """
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        ip = parts[0]
        mac = None
        if "lladdr" in parts:
            i = parts.index("lladdr")
            if i + 1 < len(parts):
                mac = normalize_mac(parts[i + 1])
        if not mac:
            continue
        state = parts[-1].upper() if parts[-1].isupper() else parts[-1]
        family = "v6" if ":" in ip else "v4"
        rows.append({"ip": ip, "mac": mac, "state": state, "family": family})
    return rows


def kind_from(services, ssdp_hints: str = "", vendor: str = "") -> str:
    """Best-effort device category from mDNS services / SSDP hints / vendor.

    Order: strong service signals -> vendor -> weak service signals. Keeping
    weak signals (Spotify Connect, etc.) below vendor means a PC that only
    advertises Spotify isn't mislabelled a speaker.
    """
    hay = " ".join(sorted(services or [])).lower() + " " + (ssdp_hints or "").lower()
    for needle, kind in _KIND_RULES:
        if needle in hay:
            return kind
    v = (vendor or "").lower()
    for needle, kind in _VENDOR_KIND:
        if needle in v:
            return kind
    for needle, kind in _WEAK_KIND_RULES:
        if needle in hay:
            return kind
    return "Device"


# Only "fn" is a reliable friendly name (Chromecast / Google Cast). Other TXT
# keys like n/nm/md carry codec flags or model codes (e.g. AirPlay's "0,1,2"),
# so we don't use them -- those devices fall back to their hostname instead.
_FRIENDLY_KEYS = (b"fn",)


def _friendly_from_props(props) -> str:
    """Pull a friendly name out of an mDNS TXT record (dict of bytes->bytes)."""
    if not props:
        return ""
    for key in _FRIENDLY_KEYS:
        val = props.get(key)
        if not val:
            continue
        try:
            text = val.decode("utf-8", "replace").strip()
        except Exception:
            continue
        if text:
            return text
    return ""


def _display_host(hostname: str) -> str:
    """A hostname cleaned for display: drop a trailing .local."""
    h = (hostname or "").rstrip(".")
    if h.lower().endswith(".local"):
        h = h[: -len(".local")]
    return h


def _now() -> float:
    return time.time()


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).astimezone().isoformat(timespec="seconds")


# --------------------------------------------------------------------------- #
# Collector
# --------------------------------------------------------------------------- #
class Monitor:
    def __init__(self):
        self.lock = threading.Lock()
        self.devices: dict[str, dict] = {}      # mac -> record (epoch timestamps)
        self.ip_to_mac: dict[str, str] = {}
        self.pending_meta: dict[str, dict] = {}  # ip -> metadata awaiting a MAC
        self.events = deque(maxlen=500)          # (epoch, mac) activity pings
        # Keep only *labeled* persisted entries. Older builds also stored a
        # first_seen row for every MAC ever seen; drop those unlabeled rows so
        # they aren't carried forward (they're the unbounded-growth vector). The
        # on-disk file is rewritten to match the next time a label is set.
        _raw_persist = netstore.load() or {}
        self._persist = {
            m: e for m, e in _raw_persist.items()
            if isinstance(e, dict) and (e.get("label") or "").strip()
        }
        # If loading dropped any legacy unlabeled rows, rewrite the file once at
        # startup (in start(), not here, to keep construction/import side-effect
        # free) so the on-disk store reflects the labeled-only model.
        self._persist_dirty = len(self._persist) != len(_raw_persist)
        self._started = False
        self._zc = None
        self.eero_ok = False                      # true once eero data is live
        self.eero_ts = 0.0                         # epoch of last successful pull
        self._eero_busy = False                    # a refresh is in flight
        self._cap_warned = False                   # logged the device-cap hit once
        self.sample_mode = shutil.which("ip") is None

    # ---- lifecycle -------------------------------------------------------- #
    def start(self):
        if self._started:
            return
        self._started = True
        # One-time heal: shrink a legacy store that held unlabeled rows.
        if self._persist_dirty:
            try:
                netstore.save(self._persist)
            except Exception as exc:
                print(f"[network] persist cleanup failed: {exc!r}")
            self._persist_dirty = False
        if self.sample_mode:
            self._load_sample()
            return
        for target in (self._neigh_loop, self._ssdp_loop):
            threading.Thread(target=self._guard(target), daemon=True).start()
        if ACTIVE_SWEEP:
            threading.Thread(target=self._guard(self._sweep_loop), daemon=True).start()
        threading.Thread(target=self._guard(self._mdns_start), daemon=True).start()

    @staticmethod
    def _guard(fn):
        def runner():
            try:
                fn()
            except Exception as exc:  # a collector thread must never kill Flask
                print(f"[network] {fn.__name__} stopped: {exc!r}")
        return runner

    # ---- device upserts --------------------------------------------------- #
    def _touch(self, mac, *, ip=None, active=False, hostname=None,
               service=None, ssdp_hint=None, kind=None, friendly=None,
               eero_name=None, conn=None, node=None, dl_bytes=None, ul_bytes=None):
        """Create/update a device record. Caller need not hold the lock."""
        now = _now()
        with self.lock:
            dev = self.devices.get(mac)
            if dev is None:
                # Flood guard: once the registry is full, ignore brand-new MACs.
                # Known devices (already in the dict) keep updating.
                if len(self.devices) >= MAX_DEVICES:
                    if not self._cap_warned:
                        print(f"[network] device cap {MAX_DEVICES} reached; "
                              f"ignoring further new MACs")
                        self._cap_warned = True
                    return
                first = self._persist.get(mac, {}).get("first_seen")
                first_epoch = now
                dev = {
                    "mac": mac,
                    "ip": ip or "",
                    "vendor": oui_vendor(mac),
                    "hostname": "",
                    "friendly": "",     # friendly name from an mDNS TXT record
                    "eero_name": "",    # nickname from the eero app
                    "label": self._persist.get(mac, {}).get("label", ""),
                    "kind": "",
                    "services": set(),
                    "conn": "",         # "wired" / "wifi" (from eero)
                    "node": "",         # which eero node (from eero)
                    "dl_bytes": 0,      # data downloaded over the window (eero)
                    "ul_bytes": 0,      # data uploaded over the window (eero)
                    "first_seen": first_epoch,
                    "first_seen_iso": first or _iso(first_epoch),
                    "last_seen": now,
                    "last_active": 0.0,
                }
                self.devices[mac] = dev
                # NOTE: do NOT persist on discovery. Only user-labeled devices
                # are written to disk (see _remember / set_label), so a flood of
                # new/spoofed MACs never triggers a disk rewrite.
            dev["last_seen"] = now
            if ip and self._is_better_ip(dev["ip"], ip):
                dev["ip"] = ip
            if ip:
                self.ip_to_mac[ip] = mac
            if hostname and not dev["hostname"]:
                dev["hostname"] = hostname.rstrip(".")
            if friendly and not dev["friendly"]:
                dev["friendly"] = friendly.strip()
            if eero_name:
                dev["eero_name"] = eero_name.strip()
            if conn:
                dev["conn"] = conn
            if node:
                dev["node"] = node
            if dl_bytes is not None:
                dev["dl_bytes"] = dl_bytes
            if ul_bytes is not None:
                dev["ul_bytes"] = ul_bytes
            if service:
                dev["services"].add(service)
            if active:
                dev["last_active"] = now
                self.events.append((now, mac))
            hints = ssdp_hint or ""
            dev["kind"] = kind or kind_from(dev["services"], hints, dev["vendor"]) or dev["kind"]

    @staticmethod
    def _is_better_ip(current: str, candidate: str) -> bool:
        if not current:
            return True
        cur_v6 = ":" in current
        cand_v6 = ":" in candidate
        if cur_v6 and not cand_v6:   # prefer IPv4 for display
            return True
        if not cur_v6 and cand_v6:
            return False
        return candidate != current

    def _remember(self, mac, dev):
        """Persist ONLY user-labeled devices (their first_seen + label).

        An unlabeled device carries nothing worth keeping across restarts (its
        live state is rebuilt by scanning), so it is never written to disk --
        that bounds network_devices.json to the handful of devices you've named
        and removes the per-new-MAC disk rewrite a spoofing flood could abuse.
        """
        label = (dev.get("label") or "").strip()
        if label:
            self._persist[mac] = {"first_seen": dev["first_seen_iso"], "label": label}
        elif mac in self._persist:
            del self._persist[mac]          # label cleared -> stop persisting it
        else:
            return                          # nothing to store or remove; no write
        try:
            netstore.save(self._persist)
        except Exception as exc:
            print(f"[network] persist failed: {exc!r}")

    def _meta_for_ip(self, ip, **meta):
        """Apply mDNS/SSDP metadata by IP, buffering until the MAC is known."""
        mac = self.ip_to_mac.get(ip)
        if mac:
            self._touch(mac, ip=ip, **meta)
            return
        is_new = ip not in self.pending_meta
        if is_new and len(self.pending_meta) >= MAX_PENDING:
            # Buffer is full of unresolved IPs (possibly a spoofing flood); drop
            # the oldest so genuine new devices can still get in. Bounds both the
            # dict and the pings below.
            self.pending_meta.pop(next(iter(self.pending_meta)), None)
        buf = self.pending_meta.setdefault(ip, {"services": set()})
        if meta.get("service"):
            buf["services"].add(meta["service"])
        for k in ("hostname", "ssdp_hint", "kind", "friendly"):
            if meta.get(k):
                buf[k] = meta[k]
        buf["active"] = buf.get("active") or meta.get("active", False)
        if is_new:
            # Nudge the neighbor table so the next poll learns this IP's MAC.
            # Only on first sighting, so repeat announcements can't make us ping
            # the same (possibly spoofed) IP in a loop.
            self._ping(ip)

    def _flush_pending(self):
        if not self.pending_meta:
            return
        for ip, buf in list(self.pending_meta.items()):
            mac = self.ip_to_mac.get(ip)
            if not mac:
                continue
            for svc in buf.get("services", ()):
                self._touch(mac, ip=ip, service=svc)
            self._touch(
                mac, ip=ip, active=buf.get("active", False),
                hostname=buf.get("hostname"), ssdp_hint=buf.get("ssdp_hint"),
                kind=buf.get("kind"), friendly=buf.get("friendly"),
            )
            del self.pending_meta[ip]

    # ---- neighbor table --------------------------------------------------- #
    def _neigh_loop(self):
        while True:
            self._poll_neigh_once()
            self._flush_pending()
            time.sleep(NEIGH_POLL_SEC)

    def _poll_neigh_once(self):
        # The neighbor table drives *presence* (online/idle), not *activity*.
        # We can't tell an organically-reachable device from one that only just
        # answered our own discovery ping, so counting reachability as activity
        # would mark everything "active" after each sweep. "Active" is reserved
        # for device-initiated chatter (mDNS/SSDP announcements) instead.
        out = subprocess.run(
            ["ip", "neigh", "show"], capture_output=True, text=True, timeout=10
        ).stdout
        for row in parse_ip_neigh(out):
            self._touch(row["mac"], ip=row["ip"], active=False)

    # ---- active sweep ----------------------------------------------------- #
    def _local_hosts(self):
        try:
            out = subprocess.run(
                ["ip", "-4", "-o", "addr", "show", "scope", "global"],
                capture_output=True, text=True, timeout=10,
            ).stdout
            m = re.search(r"\binet (\d+\.\d+\.\d+\.\d+)/(\d+)", out)
            if not m:
                return []
            ip, _ = m.group(1), m.group(2)
            net = ipaddress.ip_network(ip + "/24", strict=False)  # just our /24
            return [str(h) for h in net.hosts()]
        except Exception:
            return []

    def _ping(self, ip):
        try:
            subprocess.run(
                ["ping", "-c", "1", "-W", "1", ip],
                capture_output=True, timeout=3,
            )
        except Exception:
            pass

    def _sweep_loop(self):
        while True:
            hosts = self._local_hosts()
            if hosts:
                with ThreadPoolExecutor(max_workers=32) as pool:
                    pool.map(self._ping, hosts)
            self._poll_neigh_once()
            self._flush_pending()
            time.sleep(SWEEP_INTERVAL_SEC)

    # ---- SSDP / UPnP ------------------------------------------------------ #
    def _ssdp_loop(self):
        msg = (
            "M-SEARCH * HTTP/1.1\r\n"
            "HOST:239.255.255.250:1900\r\n"
            'MAN:"ssdp:discover"\r\n'
            "MX:2\r\nST:ssdp:all\r\n\r\n"
        ).encode()
        while True:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.settimeout(3)
                s.sendto(msg, ("239.255.255.250", 1900))
                deadline = _now() + 4
                while _now() < deadline:
                    try:
                        data, addr = s.recvfrom(2048)
                    except socket.timeout:
                        break
                    self._handle_ssdp(data.decode(errors="replace"), addr[0])
                s.close()
            except Exception as exc:
                print(f"[network] ssdp: {exc!r}")
            time.sleep(SSDP_SEARCH_SEC)

    def _handle_ssdp(self, text, ip):
        server = st = ""
        for line in text.split("\r\n"):
            low = line.lower()
            if low.startswith("server:"):
                server = line.split(":", 1)[1].strip()
            elif low.startswith("st:") or low.startswith("nt:"):
                st = line.split(":", 1)[1].strip()
        self._meta_for_ip(ip, active=True, ssdp_hint=f"{server} {st}")

    # ---- eero cloud (on demand only) -------------------------------------- #
    def kick_eero(self, force=False):
        """Ask for a one-shot eero refresh in the background, if one is due.

        Called when the Network app is opened (and on an explicit Refresh), so
        eero's cloud is contacted only while someone is actually looking -- never
        on a timer. Rate-limited by EERO_MIN_REFRESH_SEC. Returns immediately.
        """
        now = _now()
        with self.lock:
            if self._eero_busy:
                return
            if not force and self.eero_ok and (now - self.eero_ts) < EERO_MIN_REFRESH_SEC:
                return
            self._eero_busy = True
        threading.Thread(target=self._guard(self._refresh_eero), daemon=True).start()

    def _refresh_eero(self):
        """Pull names, wired/wifi, node, and per-device usage once. Best-effort.

        Dormant until eero_login.py has stored a token. Never required -- passive
        discovery works without it.
        """
        import eero_api
        try:
            token = eero_api.load_token()
            if not token:
                self.eero_ok = False
                return
            try:
                devices, new_token = eero_api.fetch_all(token, EERO_WINDOW_HOURS)
            except eero_api.EeroAuthError as exc:
                self.eero_ok = False
                print(f"[network] eero token invalid ({exc}); re-run eero_login.py")
                return
            if new_token and new_token != token:
                eero_api.save_token(new_token)
            self._apply_eero(devices)
            self.eero_ok = True
            self.eero_ts = _now()
        except Exception as exc:
            print(f"[network] eero: {exc!r}")
        finally:
            with self.lock:
                self._eero_busy = False

    def _apply_eero(self, devices):
        for d in devices:
            mac = normalize_mac(d.get("mac"))
            if not mac or not d.get("connected"):
                continue
            self._touch(
                mac, ip=d.get("ip") or None,
                eero_name=d.get("name"), conn=d.get("conn"), node=d.get("node"),
                dl_bytes=d.get("dl_bytes") or 0, ul_bytes=d.get("ul_bytes") or 0,
            )

    # ---- mDNS (zeroconf) -------------------------------------------------- #
    def _mdns_start(self):
        from zeroconf import Zeroconf, ServiceBrowser  # optional dep

        monitor = self

        class _Listener:
            def add_service(self, zc, type_, name):
                self._resolve(zc, type_, name)

            def update_service(self, zc, type_, name):
                self._resolve(zc, type_, name)

            def remove_service(self, zc, type_, name):
                pass

            def _resolve(self, zc, type_, name):
                try:
                    info = zc.get_service_info(type_, name, timeout=2500)
                except Exception:
                    info = None
                if not info:
                    return
                try:
                    addrs = info.parsed_addresses()
                except Exception:
                    addrs = []
                host = (info.server or "").rstrip(".")
                friendly = _friendly_from_props(getattr(info, "properties", None))
                for ip in addrs:
                    monitor._meta_for_ip(ip, active=True, hostname=host,
                                         friendly=friendly, service=type_)

        self._zc = Zeroconf()
        ServiceBrowser(self._zc, MDNS_TYPES, _Listener())
        while True:                     # keep the browser thread alive
            time.sleep(3600)

    # ---- snapshot / API --------------------------------------------------- #
    def _status(self, dev, now):
        if now - dev["last_seen"] > OFFLINE_AFTER_SEC:
            return "offline"
        if dev["last_active"] and now - dev["last_active"] <= ACTIVE_WINDOW_SEC:
            return "active"
        return "idle"

    def get_devices(self):
        now = _now()
        recent = [m for (ts, m) in self.events if now - ts <= CHATTER_WINDOW_SEC]
        chatter = {}
        for m in recent:
            chatter[m] = chatter.get(m, 0) + 1
        out = []
        with self.lock:
            for dev in self.devices.values():
                status = self._status(dev, now)
                name = (dev["label"] or dev.get("eero_name") or dev.get("friendly")
                        or _display_host(dev["hostname"]) or dev["vendor"]
                        or dev["ip"] or dev["mac"])
                out.append({
                    "mac": dev["mac"],
                    "ip": dev["ip"],
                    "name": name,
                    "label": dev["label"],
                    "hostname": dev["hostname"],
                    "vendor": dev["vendor"],
                    "kind": dev["kind"] or "Device",
                    "services": sorted(dev["services"]),
                    "conn": dev.get("conn", ""),
                    "node": dev.get("node", ""),
                    "dl_bytes": dev.get("dl_bytes", 0),
                    "ul_bytes": dev.get("ul_bytes", 0),
                    "status": status,
                    "activity": chatter.get(dev["mac"], 0),
                    "first_seen": dev["first_seen_iso"],
                    "last_seen": _iso(dev["last_seen"]),
                    "last_active": _iso(dev["last_active"]) if dev["last_active"] else None,
                })
        rank = {"active": 0, "idle": 1, "offline": 2}
        out.sort(key=lambda d: (rank.get(d["status"], 3),
                                -(d["dl_bytes"] + d["ul_bytes"]), _ip_key(d["ip"])))
        return out

    def summary(self):
        devs = self.get_devices()
        return {
            "total": len(devs),
            "active": sum(1 for d in devs if d["status"] == "active"),
            "online": sum(1 for d in devs if d["status"] != "offline"),
            "sample": self.sample_mode,
            "eero": self.eero_ok,
            "eero_window_h": EERO_WINDOW_HOURS,
            "eero_ts": _iso(self.eero_ts) if self.eero_ts else None,
        }

    def set_label(self, mac, label):
        mac = normalize_mac(mac)
        if not mac:
            return False
        label = (label or "").strip()[:60]
        with self.lock:
            dev = self.devices.get(mac)
            if dev is None:
                return False
            dev["label"] = label
            self._remember(mac, dev)
        return True

    # ---- dev-box sample --------------------------------------------------- #
    def _load_sample(self):
        now = _now()
        GB = 1_000_000_000
        # mac, ip, label, host, kind, services, chatter, conn, dl_bytes, ul_bytes
        # Synthetic demo devices (fake MAC/IP/names) so the UI renders on a dev
        # box; real devices replace these on the Pi. MACs use the RFC 7042
        # documentation range (00:00:5e:00:53:xx).
        samples = [
            ("00:00:5e:00:53:10", "192.168.1.10", "Raspberry Pi", "kiosk-pi", "Computer",
             ["_workstation._tcp.local."], 0, "wired", int(0.3 * GB), int(0.1 * GB)),
            ("00:00:5e:00:53:01", "192.168.1.1", "Router", "", "Router / Gateway", [], 5,
             "wired", 0, 0),
            ("00:00:5e:00:53:42", "192.168.1.42", "Desktop PC", "desktop-pc",
             "Computer", ["_spotify-connect._tcp.local."], 9, "wired",
             int(25.7 * GB), int(0.9 * GB)),
            ("00:00:5e:00:53:21", "192.168.1.21", "Phone", "phone", "Apple device",
             ["_airplay._tcp.local."], 3, "wifi", int(4.2 * GB), int(1.0 * GB)),
            ("00:00:5e:00:53:52", "192.168.1.52", "Media Player", "media-player",
             "Smart TV / Media", ["_airplay._tcp.local."], 0, "wifi",
             int(7.0 * GB), int(0.03 * GB)),
        ]
        with self.lock:
            for mac, ip, label, host, kind, svcs, chat, conn, dl, ul in samples:
                active = bool(chat)
                self.devices[mac] = {
                    "mac": mac, "ip": ip, "vendor": oui_vendor(mac) or "Sample",
                    "hostname": host, "friendly": "", "eero_name": "",
                    "label": label if label != oui_vendor(mac) else "",
                    "kind": kind, "services": set(svcs),
                    "conn": conn, "node": "", "dl_bytes": dl, "ul_bytes": ul,
                    "first_seen": now - 86400, "first_seen_iso": _iso(now - 86400),
                    "last_seen": now, "last_active": now - (0 if active else 400),
                }
                for _ in range(chat):
                    self.events.append((now - 10, mac))
        self.eero_ok = True        # pretend eero is live so the dev UI shows usage
        self.eero_ts = now


def _ip_key(ip: str):
    try:
        return (0, int(ipaddress.ip_address(ip)))
    except ValueError:
        return (1, ip)


# Module-level singleton used by app.py.
monitor = Monitor()


def start():
    monitor.start()


def get_devices():
    return monitor.get_devices()


def kick_eero(force=False):
    """Trigger an on-demand eero refresh (no-op if one ran very recently)."""
    monitor.kick_eero(force=force)


def summary():
    return monitor.summary()


def set_label(mac, label):
    return monitor.set_label(mac, label)
