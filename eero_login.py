#!/usr/bin/env python3
"""
eero_login.py -- one-time interactive eero sign-in for the Network app.

Run it on the Pi (over SSH):

    cd ~/home-dashboard && .venv/bin/python eero_login.py

eero uses no password: you enter your account email or phone, eero texts/emails
a short code, you type it in, and a session token is saved to
data/eero_token.json (gitignored -- private backup only, never the public repo).
The dashboard then shows live per-device traffic from eero within a minute.

Nothing you type here is sent anywhere except eero's own servers.
"""

from __future__ import annotations

import sys

import eero_api


def main() -> int:
    print("eero sign-in for the Home Dashboard Network app")
    print("-" * 48)
    identifier = input("Your eero account email or phone number: ").strip()
    if not identifier:
        print("Nothing entered -- aborting.")
        return 1

    try:
        user_token = eero_api.login(identifier)
    except Exception as exc:
        print(f"\nLogin request failed: {exc}")
        return 1

    print(f"\neero just sent a verification code to {identifier}.")
    code = input("Enter the code: ").strip()
    if not code:
        print("No code entered -- aborting.")
        return 1

    try:
        token = eero_api.verify(user_token, code)
    except Exception as exc:
        print(f"\nVerification failed: {exc}")
        return 1

    eero_api.save_token(token)
    print(f"\n[ok] Signed in. Session token saved to {eero_api.TOKEN_FILE}")

    # Show what eero can see -- field NAMES only, no personal values, so the
    # schema can be confirmed without dumping device details to the terminal.
    try:
        raw = eero_api.raw_devices(token)
        print(f"[ok] eero reports {len(raw)} device(s) on your network.")
        if raw:
            sample = raw[0]
            print("     device fields:", ", ".join(sorted(sample.keys())))
            usage = sample.get("usage")
            if isinstance(usage, dict):
                print("     usage fields: ", ", ".join(sorted(usage.keys())))
            source = sample.get("source")
            if isinstance(source, dict):
                print("     source fields:", ", ".join(sorted(source.keys())))
    except Exception as exc:
        print(f"     (couldn't list devices yet: {exc})")

    print("\nThe dashboard picks this up automatically within ~1 minute.")
    print("To apply immediately:  sudo systemctl restart home-dashboard")
    return 0


if __name__ == "__main__":
    sys.exit(main())
