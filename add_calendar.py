#!/usr/bin/env python3
"""
add_calendar.py -- add a person's calendar to the dashboard.

Run it on the Pi (over SSH), once per calendar:

    cd ~/home-dashboard && .venv/bin/python add_calendar.py

It asks for a name and that calendar's private ICS link, checks the link works,
and saves it to data/calendar_config.json (gitignored, readable only by you).

The link is a secret -- anyone who has it can read the calendar -- so what you
paste is not shown on screen, and it is only ever sent to the calendar provider.
"""
from __future__ import annotations

import getpass
import json
import os
import sys
from datetime import date, timedelta

import calendar_feed as feed


def save(calendars: list[dict]) -> None:
    tmp = feed.CONFIG + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"calendars": calendars}, f, indent=2)
    os.replace(tmp, feed.CONFIG)


def main() -> int:
    calendars = feed.load_config()
    if calendars:
        print("Already set up: " + ", ".join(c["name"] for c in calendars))
    name = input("Whose calendar is this? (e.g. Family): ").strip()
    if not name:
        print("Nothing entered -- no changes made.")
        return 1
    url = feed.normalize_url(getpass.getpass("Paste the private ICS link (hidden), then Enter: "))
    if not url:
        print("That isn't a web link. It should start with https:// or webcal://")
        return 1

    print("Checking the link...")
    try:
        found = feed.fetch(url).between(date.today(), date.today() + timedelta(days=30))
    except Exception as exc:
        # Type only: some error messages repeat the link.
        print(f"Couldn't read a calendar from that link ({type(exc).__name__}). No changes made.")
        return 1
    print(f"[ok] It works: {len(found)} event(s) in the next 30 days.")

    same = next((c for c in calendars if c["name"].lower() == name.lower()), None)
    if same:
        same["url"] = url
    else:
        used = {c["color"] for c in calendars}
        color = next((c for c in feed.PALETTE if c not in used),
                     feed.PALETTE[len(calendars) % len(feed.PALETTE)])
        calendars.append({"name": name, "color": color, "url": url})
    save(calendars)
    print(f"[ok] Saved. {name} will appear on the dashboard within a minute.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nStopped -- no changes made.")
        sys.exit(1)
