# Home Maintenance Dashboard

A self-contained, touch-friendly home maintenance tracker built to run full-screen
(kiosk mode) on a Raspberry Pi touchscreen. The UI is **fully responsive** — it
scales from a small 1024×600 panel up to a large 1920×1200 display with no code
changes (the card grid simply adds columns on wider screens). It shows what home
maintenance is due, lets you mark tasks complete (which reschedules recurring
tasks automatically), and keeps a completion log — all backed by a single
human-readable JSON file, no database.

The seed task list is tailored to a Florida single-family home (pool, screen
enclosure, hurricane prep, hard-water/HVAC humidity concerns, termite bond, etc.).

---

## Table of contents

- [Architecture & why](#architecture--why)
- [Screens & features](#screens--features)
- [Quick start (any machine)](#quick-start-any-machine)
- [Raspberry Pi kiosk setup](#raspberry-pi-kiosk-setup)
- [Updating via `git pull`](#updating-via-git-pull)
- [Backups](#backups)
- [Data file format](#data-file-format)
- [Scheduling rules](#scheduling-rules)
- [Troubleshooting](#troubleshooting)
- [Project layout](#project-layout)

---

## Architecture & why

**Python (Flask) backend serving a vanilla-JS single-page app, displayed by
Chromium in kiosk mode under the `cage` Wayland compositor.**

| Decision | Why |
|---|---|
| **Flask backend** | Tiny, mature, ~1 dependency. The backend owns all date math and the atomic JSON writes; the browser is just a renderer. |
| **Vanilla JS / HTML / CSS frontend (no framework, no build step)** | Requirement #3 is "update via `git pull` without a rebuild/compile step." There is nothing to transpile or bundle — the files Chromium loads are the files in the repo. |
| **Local JSON file storage** | Required. Human-readable, hand-editable, trivially backed up. Writes are **atomic** (temp file + `os.replace`) so a power cut mid-write can't corrupt it. |
| **Chromium kiosk under `cage`** | `cage` is a ~minimal single-app Wayland compositor. No desktop environment, taskbar, or window manager is installed or running — lower RAM/CPU (priority #1) and true kiosk with no chrome (the spec's hard requirement). |
| **systemd services** | Two units (`home-dashboard` backend + `home-dashboard-kiosk`) give reliable auto-start on boot and automatic restart on crash (priority #2). |
| **Bind to `127.0.0.1`** | The dashboard is only ever viewed on the Pi itself. Nothing is exposed to the network, so no auth is needed (and none was requested). |

**Why not Electron / a native app / a JS framework?** Each adds a compile/bundle
step (breaks the `git pull` requirement) and/or much higher memory use. A local
web app in Chromium hits every priority with the least moving parts.

The Flask development server is used in production here. That is normally
discouraged, but this is a **single local user on `127.0.0.1`** with no untrusted
traffic — the usual reasons to put gunicorn/nginx in front don't apply. If you'd
rather use a WSGI server anyway, swap the `ExecStart` in
`deploy/home-dashboard.service` for gunicorn; nothing else changes.

---

## Screens & features

- **Due Soon (default view)**
  - **Overdue** — overdue tasks, red-accented and labelled `OVERDUE`.
  - **Due this week** — next 7 days.
  - **Due within 30 days** — 8–30 days out.
- **Upcoming** — everything more than 30 days out.
- **Task detail** (tap a card) — full description, frequency, category, priority,
  DIY/Hire/Either, an `FL` badge for Florida-specific tasks, "last done" date, a
  **Watch how-to video** button when a `video_url` is present, and **Mark complete**.
- **Mark complete**
  - Recurring tasks are rescheduled to their next due date and drop off the list.
  - `as_needed` tasks are simply cleared (no new due date).
  - Every completion is logged with a timestamp.
- **Log** — chronological completion history for all tasks.
- **Settings (gear icon)** — all tasks grouped by category, where you can:
  - Change **DIY / Hire / Either** or **priority** inline.
  - Tap the **schedule** to edit it: every N days / weeks / months, on which
    weekdays, and in which months (see [Scheduling rules](#scheduling-rules)).
  - **Add a task** of your own.
  - **Remove** a task (soft delete — `active: false`, restorable) / **Restore** it.
  - **Add to dashboard** an `as_needed` task (surfaces it as "due now").

Priority colours are consistent everywhere: **Critical = red, High = amber,
Medium = blue, Low = gray.** Touch targets are ≥44px; body text ≥16px; dark theme
for low-light/garage viewing.

---

## Quick start (any machine)

You can run the whole thing on your laptop to try it — no Pi required.

```bash
python3 -m venv .venv
. .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:5000>. On first run the app creates `data/tasks.json`
from `data/seed_tasks.json`, computing each task's `next_due` relative to
**today**.

Run the tests with `python -m unittest`.

---

## Raspberry Pi kiosk setup

**Assumptions:** Raspberry Pi 4 or 5, Raspberry Pi OS **Bookworm** (64-bit)
fresh install, connected to the touchscreen (any resolution — the UI is
responsive; tested 1024×600 through 1920×1200), with network access for the
initial install.

```bash
# 1. Clone the repo onto the Pi (anywhere in the pi user's home)
git clone <your-repo-url> ~/home-dashboard
cd ~/home-dashboard

# 2. Run the installer (installs Chromium, cage, Python deps; sets up services)
chmod +x setup.sh
./setup.sh

# 3. Reboot — the kiosk launches automatically
sudo reboot
```

What `setup.sh` does:

1. `apt install` Chromium, **cage**, and Python venv tooling.
2. Creates `.venv` and installs Flask.
3. Templates and installs systemd units into `/etc/systemd/system/`:
   - `home-dashboard.service` — runs `app.py` (the backend; `Restart=always`).
   - `home-dashboard-kiosk.service` — runs `cage -s -- deploy/start-kiosk.sh`,
     which waits for the backend's `/healthz` then execs Chromium with kiosk flags.
   - `home-dashboard-backup.service` + `.timer` — daily backup of your live data
     (see [Backups](#backups)).
4. Sets the default boot target to `multi-user.target` (console, no desktop) so
   `cage` owns the screen, enables the services, and disables console screen
   blanking (`consoleblank=0`) so the panel never goes dark.

Check status any time:

```bash
systemctl status home-dashboard.service          # backend
systemctl status home-dashboard-kiosk.service    # kiosk
journalctl -u home-dashboard-kiosk.service -b     # kiosk logs this boot
```

---

## Updating via `git pull`

Because there is no build step, updates are just a pull + service restart:

```bash
cd ~/home-dashboard
./update.sh
```

`update.sh` runs `git pull`, reinstalls Python deps if needed, and restarts both
services. **Your data is safe:** `data/tasks.json` is gitignored, so it is never
overwritten by a pull. (If you only changed frontend files — HTML/CSS/JS — you can
skip the restart and just reload, but the kiosk Chromium caches little, so a quick
`sudo systemctl restart home-dashboard-kiosk.service` guarantees a fresh load.)

---

## Power schedule (screen off overnight)

The wall panel can turn itself off overnight to save power. Because the kiosk
runs under **cage** (a wlroots compositor) on the full KMS driver,
`vcgencmd display_power` is a no-op — the display has to be switched off through
the compositor, so this needs a small one-time tool install:

```bash
sudo apt install -y wlr-randr     # or: wlopm
```

[`deploy/display-power.sh`](deploy/display-power.sh) then turns the HDMI output
off/on (`display-power.sh off` / `on`), auto-detecting cage's Wayland socket and
output. Schedule it from the **pi user's crontab** (no root needed):

```bash
crontab -e
# add:
0 23 * * * /home/pi/home-dashboard/deploy/display-power.sh off
0 7  * * * /home/pi/home-dashboard/deploy/display-power.sh on
```

Some panels briefly drop their HDMI connection as they go to sleep, and cage then
switches them back on a few seconds later. So `off` leaves a small background
guard running that switches the panel straight off again, and `on` ends it. Each
step is logged: `journalctl -t display-power`. To use the screen during the
night, run `display-power.sh on`.

That blanks the screen 23:00–07:00. The backend keeps running; only the display
sleeps. Adjust the hours to taste. (Touch input does not wake it — the schedule
is what turns it back on.)

---

## Photos (ambient background)

The Home overview can cross-fade through your own photos as an ambient
background behind the clock and tiles. Photos live in **`data/photos/`** on the
Pi — gitignored and **never committed** to this public repo, same as your task
and network data. Drop in `.jpg`, `.jpeg`, `.png`, `.webp`, `.gif`, or `.bmp`;
they appear within a couple of minutes (the overview re-scans the folder on a
timer — no restart needed). Remove them and the overview returns to the plain
dark background.

The backend serves them read-only: `/api/photos` lists filenames,
`/photos/<name>` serves one (`send_from_directory`, so nothing outside the
folder is reachable).

**Getting photos onto the Pi — Samba share.** So you can drag photos over from
your Mac/PC/phone, [`deploy/setup-photos-share.sh`](deploy/setup-photos-share.sh)
exposes just `data/photos/` as a password-protected network folder (the
dashboard itself stays bound to localhost):

```bash
sudo bash deploy/setup-photos-share.sh
sudo smbpasswd -a pi        # set the share password
```

Then connect as user `pi`:
- **macOS** — Finder → Go → Connect to Server → `smb://<pi-ip>/dashboard-photos`
- **Windows** — File Explorer → `\\<pi-ip>\dashboard-photos`

The share is reachable on your LAN but requires that password; the dashboard web
app is not exposed.

**Harden it (recommended).** A default Samba install also ships the `[homes]`,
`[printers]` and `[print$]` shares — and `[homes]` re-exports all of `/home/pi`
(including `data/eero_token.json` and your task data) to the `pi` SMB account.
Run [`deploy/harden-samba.sh`](deploy/harden-samba.sh) once to disable those
extra shares, refuse unknown users, and close the legacy NetBIOS ports, leaving
**only** `dashboard-photos` exposed:

```bash
sudo bash deploy/harden-samba.sh
```

It backs up `smb.conf` first and validates the result (restoring the backup if
`testparm` rejects it); it's idempotent and leaves your share and password
untouched. Undo with `sudo cp /etc/samba/smb.conf.pre-harden.bak /etc/samba/smb.conf && sudo systemctl restart smbd`.

---

## Calendar

A **Calendar** app (and a tile on the Home overview) shows the household's week,
colour-coded per person. It is read-only: events are edited in the calendar they
come from, and show up here within about 15 minutes of the provider publishing
them (Google's private links can themselves lag by several hours).

Each person's calendar is read from its **private ICS link**, so there is no
OAuth. For example, in Google Calendar on a computer: Settings, pick the calendar,
**Integrate calendar**, **Secret address in iCal format**.

Add calendars on the Pi, once per person:

```bash
cd ~/home-dashboard && .venv/bin/python add_calendar.py
```

The link is a **secret** (anyone with it can read that calendar). It is stored
only in the gitignored `data/calendar_config.json`, fetched server-side by
[`calendar_feed.py`](calendar_feed.py), and never logged or sent to the browser.
To change a colour or remove someone, edit that file.

---

## Family

Everyday household things on one screen, all set up by touch:

- **Chores** — for one person or anyone, daily or on chosen weekdays. Whoever does
  one gets its stars (1-3); totals restart each Monday. Tap a chore to edit it, or
  to credit someone who covered for its owner.
- **Shopping** — tick items off, then **Clear bought**; things bought before come
  back as one-tap suggestions.
- **Dinners** — the next seven days, with recent meals as suggestions.

These are separate from **Tasks**, which is for maintenance that repeats over
weeks or months. The data stays on the Pi in the gitignored `data/family.json`
(see [`family.py`](family.py)) and is included in the nightly
[backup](#backups).

---

## Equipment

The big things that wear out, and when to budget for new ones. Pick what you have,
add roughly when each was installed, and the top of the screen shows the next ten
years: what is likely due in each, the cost, and the yearly average.

Each item starts with a usual lifespan and a rough cost, both editable. Lifespans
come from InterNACHI's
[chart for Florida homes](https://www.nachi.org/florida-life-expectancy.htm), since
heat, humidity and salt wear things out sooner here; the few it lacks (salt cell,
pool screen, the pool pump's upper end) are from Florida trade sources. A tile
roof is listed at 20-25 years because the waterproof layer under the tiles needs
replacing then, though the tiles last far longer. Costs are mid-range 2026 prices:
good for planning, not a quote. Elsewhere, edit `CATALOG` in
[`equipment.py`](equipment.py).

**Service history** records who serviced, repaired, replaced or inspected what,
when, and the cost, with a total per year. Tap an item for its own history and when
its maintenance tasks were last done (`TASKS` in `equipment.py` links the two).
Logging a replacement resets the item's age.

**Home facts** holds the small things: filter sizes, paint colours, where the water
shuts off. Leave out alarm codes and passwords; anyone in the room can read it.

The data stays on the Pi in the gitignored `data/equipment.json` and
`data/home_facts.json` (see [`home_facts.py`](home_facts.py)). Both are included in
the nightly [backup](#backups).

---

## Lights & Music

Philips Hue rooms (on/off, brightness, scenes, all off) and Sonos speakers (play,
pause, skip, volume). The Pi talks to both directly over the home network, with no
account and no cloud, and only while this app is open. They're found through the
Network monitor, so they can take a minute or two to appear after a restart.

**Hue** needs connecting once: tap **Connect the Hue bridge**, then press the button
on the bridge. That gives the Pi a key, kept in the gitignored `data/hue.json`. It
can control every light, so it is never backed up; if it's lost, connect again. The
Pi also remembers the bridge's certificate and won't send the key to anything else
(see [`hue.py`](hue.py)). To cut the wall off, delete that file and remove
"home-dashboard" from the connected apps in the Hue app.

**Sonos** needs no setup. The wall controls what is already playing; start music
from your phone (see [`sonos.py`](sonos.py)).

Anyone who can touch the screen can use both.

---

## Weather

A **Weather** app (and a tile on the Home overview) shows current conditions,
feels-like, humidity, wind, today's high/low, UV, air quality, sunrise/sunset, and a 7-day forecast. Data comes
from [Open-Meteo](https://open-meteo.com) — free, no API key.

The Flask backend ([`weather.py`](weather.py)) fetches it on a ~20-minute
server-side cache and serves `/api/weather` on localhost, so the kiosk browser
only ever talks to the Pi (the same pattern as the eero integration). Only a
coarse lat/long leaves the Pi — no personal data.

**Set your location.** Copy the example config and edit it:

```bash
cp data/weather_config.example.json data/weather_config.json
# then set name / latitude / longitude / units
```

`data/weather_config.json` is **gitignored** (a city + coordinates is mildly
identifying, so it's LOCAL to each Pi, never committed). `temperature_unit` is
`fahrenheit` or `celsius`; `wind_speed_unit` is `mph`, `kmh`, `ms`, or `kn`.
Changes are picked up within ~20 minutes (or restart the service to apply now).

### Severe-weather alerts (US)

Active alerts for the same location come from the National Weather Service
(`api.weather.gov`, no key; cached for 2 minutes in [`alerts.py`](alerts.py)).
They need your own `data/weather_config.json`; the example location is ignored.

| Tier | Examples | On screen |
|---|---|---|
| Takeover | Tornado, Hurricane, Storm Surge, Extreme Wind Warning | Full screen until "Got it", then a banner |
| Banner | Severe Thunderstorm / Flash Flood Warning, any Severe watch | One line under the app bar until dismissed |
| Info | Advisories, statements | Listed in the Weather app only |

Updates to an alert you've dismissed stay dismissed; an escalation alerts again.
**This is not a warning system:** it makes no sound and the panel sleeps
overnight. Keep emergency alerts on your phones.

The banner also reports a stalled backup, an unreachable alert feed, or a backend
that has stopped responding. The day/dim/night palette follows the real sunrise
and sunset, and the kiosk returns to Home after 5 minutes without a touch.

---

## Backups

Your live state is `data/tasks.json` (tasks + completion history),
`data/family.json` (chores, shopping list, dinners), `data/equipment.json`
(what's in the house, its cost and service history) and `data/home_facts.json`. All are gitignored — they
never ride along with code pushes — so they need their own backup. `setup.sh`
installs a **daily backup timer** (`home-dashboard-backup.timer`, 02:30, catches
up after boot if the Pi was off) that runs [`deploy/backup.sh`](deploy/backup.sh):

1. **Local snapshots** — timestamped copies in `~/home-dashboard-backups/history/`,
   pruned to the most recent `KEEP` of each file (default 60), plus a stable latest
   copy of each. Always on, no config needed.
2. **Off-device (recommended)** — if you point it at a **private** git repo, each
   snapshot is also committed and pushed, so a copy lives off the Pi (and off the
   SD card, which is the thing most likely to die).

> ⚠️ These files hold your real home data, including your family's names, chores
> and meals. The off-device repo **must be private** — never your public code repo.

**Enable off-device backups:**

```bash
cp deploy/backup.conf.example deploy/backup.conf   # gitignored
# edit deploy/backup.conf and set, e.g.:
#   BACKUP_REMOTE="git@github.com:yourname/home-dashboard-backups.git"
```

Then give the Pi push access to that private repo with an SSH deploy key:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ""   # if you don't have one
cat ~/.ssh/id_ed25519.pub                            # add as a deploy key (write) on the repo
```

Run one now to verify: `deploy/backup.sh` (you should see a local snapshot line,
and a push line if a remote is configured).

**To restore:** stop the app, copy a snapshot over the live file, start again:

```bash
sudo systemctl stop home-dashboard.service
cp ~/home-dashboard-backups/history/tasks-YYYYmmdd-HHMMSS.json data/tasks.json
sudo systemctl start home-dashboard.service
```

The others restore the same way: copy a `family-….json` snapshot over
`data/family.json`, and likewise for `equipment` and `home_facts`.

> **Put a copy off the Pi.** Without `deploy/backup.conf`, snapshots live only on
> the Pi's SD card — if the card fails, the data *and* its backups are gone. Set
> `BACKUP_REMOTE` in `deploy/backup.conf` to a **private** git repo (SSH URL +
> deploy key) so each backup is pushed off-device. Only `tasks.json`,
> `family.json`, `equipment.json` and `home_facts.json` are backed up — never the eero token, calendar links or other
> secrets.

---

## Reliability (self-healing)

The kiosk is designed to recover on its own with nobody logged in:

- **Crash recovery** — both `home-dashboard.service` (Flask) and
  `home-dashboard-kiosk.service` (Chromium) use `Restart=always`, so a process
  that dies is relaunched automatically.
- **Hang recovery (watchdog)** — `Restart=always` can't catch a backend that's
  alive but wedged (not answering `/healthz`). `home-dashboard-watchdog.timer`
  runs [`deploy/healthcheck.sh`](deploy/healthcheck.sh) every ~60s; after 3
  consecutive failed health checks it restarts the backend. A single miss (e.g.
  the brief gap during a deploy) is tolerated.

`setup.sh` installs the watchdog on a fresh build. To add it to an existing
deployment:

```bash
sudo bash deploy/install-watchdog.sh
```

The watchdog runs as the kiosk user, not root, and restarts the backend through
the scoped sudo rule. If you installed it before that change, run the command
above again.

- **Offline fallback** — a small service worker ([`templates/sw.js`](templates/sw.js))
  lets the page load, with its last known data and a banner, while the backend is
  down. The page also reloads itself when the backend has a newer front end.

Check it: `systemctl status home-dashboard-watchdog.timer` and
`journalctl -t home-dashboard-watchdog`.

---

## Data file format

Two files live in `data/`:

- **`seed_tasks.json`** — the canonical task definitions, committed to git. Edit
  this to change the *default* task list shipped to a new Pi. It does **not**
  contain `next_due` (that's date-dependent and computed at first run).
- **`tasks.json`** — the live state, created on first run and **gitignored**.
  This is the file you'd hand-edit or back up. Structure:

```json
{
  "version": 2,
  "tasks": [
    {
      "id": "hvac-filter",
      "name": "HVAC air filter replacement",
      "category": "HVAC",
      "frequency": "monthly",
      "schedule": { "day_of_week": "Monday" },   // optional; see below
      "diy_status": "diy",                         // diy | hire | either
      "priority": "critical",                      // low | medium | high | critical
      "florida_specific": true,
      "active": true,                              // false = soft-deleted
      "description": "…",
      "video_url": null,                           // or a YouTube URL
      "next_due": "2026-07-15"                     // ISO date, or null for as_needed
    }
  ],
  "history": [
    { "task_id": "hvac-filter", "completed_at": "2026-06-15T11:07:48" }
  ]
}
```

Field notes:

- **`frequency`** — one of `weekly`, `twice_weekly`, `monthly`, `quarterly`,
  `biannual`, `annual`, `as_needed`, or `custom` (then `interval` applies, e.g.
  `{ "every": 6, "unit": "weeks" }`; units are `days`, `weeks`, `months`).
- **`months`** (optional) — a list of 1-12; see [Scheduling rules](#scheduling-rules).
- **`schedule`** (optional) — `{ "day_of_week": "Monday" }` for weekly tasks that
  must land on a specific weekday, or `{ "days_of_week": ["Tuesday","Friday"] }`
  for `twice_weekly`. A `time_of_day` hint may be present and is ignored by the
  scheduler.
- **`next_due`** — `null` means "not on the dashboard." `as_needed` tasks stay
  `null` until you trigger them from Settings.
- **`active: false`** — soft-deleted; hidden from the dashboard and all due-date
  math, restorable from Settings.

**To factory-reset:** stop the app, delete `data/tasks.json`, start it again — it
re-seeds from `seed_tasks.json`. Writes are atomic, so it's always safe to copy
`tasks.json` for a backup even while the app is running.

---

## Scheduling rules

When a task is marked complete, its next due date is computed from the
**completion date**:

| frequency | next due |
|---|---|
| `weekly` | next occurrence of `schedule.day_of_week`, else completion + 7 days |
| `twice_weekly` | next occurrence of any day in `schedule.days_of_week` |
| `monthly` | completion + 1 month (same day-of-month, clamped to last valid day) |
| `quarterly` | completion + 3 months |
| `biannual` | completion + 6 months |
| `annual` | completion + 12 months |
| `custom` | completion + `interval`; weekly ones still land on the scheduled day(s) |
| `as_needed` | no next due — cleared from active lists, completion logged |

A weekday task done up to three days early counts for the upcoming day.

**Months.** A task can be limited to some months, and what that means depends on
how often it repeats:

- **Under six months → a season.** Cutting the grass weekly, March to November:
  it repeats normally in season and is *paused* outside it, coming back on the
  first day of the next season without being overdue.
- **Six months or more → the right time of year.** Checking hurricane shutters
  yearly in May: always due on May 15, however early or late the last one was.
  These never pause; a missed one stays overdue until it's done.

The defaults suit Florida (hurricane prep in April and May, the attic in
February). Change them per task in Settings.

**First-run seeding** (relative to *today*, so it's correct whenever you clone it):

- Tasks **with a schedule** → next occurrence of the scheduled day(s), on/after today.
- Tasks **with a right time of year** → the next one.
- Other recurring tasks → spread across their interval, so they don't all land on
  day one.
- `as_needed` tasks → no due date; they stay off the dashboard until triggered
  from Settings.

All of this lives in [`scheduler.py`](scheduler.py) and is covered by
[`test_scheduler.py`](test_scheduler.py) and
[`test_scheduler_seasons.py`](test_scheduler_seasons.py).

---

## Troubleshooting

**Screen blanks / goes to sleep.** `setup.sh` already adds `consoleblank=0` to
`/boot/firmware/cmdline.txt` (effective after a reboot). If the screen still
blanks, also run `sudo raspi-config` → *Display Options* → *Screen Blanking* → off.

**Display is rotated / wrong orientation.** For the framebuffer console + cage,
add `video=HDMI-A-1:1024x600@60,rotate=90` (or 180/270) to
`/boot/firmware/cmdline.txt`. For touch input rotation use the
`libinput Calibration Matrix` via an xorg/udev rule, or — simplest — rotate the
physical panel. Confirm the connector name with `cat /sys/class/drm/*/status`.

**Touch is offset / uncalibrated.** Most modern USB/DSI touchscreens work without
calibration. If taps land off-target, install `xinput-calibrator` (X) or set a
`libinput Calibration Matrix` udev rule for the touch device. Verify the device
with `libinput list-devices`.

**Chromium shows a GPU/black screen or won't start under cage.** Try forcing
software paths by adding `--disable-gpu` (and, if needed,
`--use-gl=swiftshader`) to the flags in
[`deploy/start-kiosk.sh`](deploy/start-kiosk.sh). Check
`journalctl -u home-dashboard-kiosk.service -b` for the actual error. Also make
sure the Pi has enough GPU memory (`raspi-config` → *Performance* → *GPU Memory*).

**`chromium` vs `chromium-browser`.** The flag/launcher handle both; `setup.sh`
installs whichever the image provides. If you installed Chromium yourself and the
launcher can't find it, symlink it or edit the `command -v` line in
`start-kiosk.sh`.

**Kiosk doesn't start on boot.** Confirm the boot target is console
(`systemctl get-default` → `multi-user.target`) and the unit is enabled
(`systemctl is-enabled home-dashboard-kiosk.service`). The kiosk unit takes over
`tty1`; if you also enabled the desktop autologin, disable it
(`sudo systemctl set-default multi-user.target`).

**Backend not reachable.** `systemctl status home-dashboard.service` and
`curl -sf http://127.0.0.1:5000/api/state`. The launcher waits up to 60s for the
backend, so a slow first boot is fine.

**The YouTube video button.** It opens the URL in a new Chromium tab. In strict
kiosk mode there's no tab strip, so after watching, the back/escape gesture or a
reboot returns to the dashboard. If you prefer the video to replace the dashboard
view and return via a back button instead, that's a small change in
[`static/js/app.js`](static/js/app.js) (`openDetail`'s video handler).

---

## Adding an app

The dashboard is a **multi-app kiosk**: a row of apps across the top, one mounted
at a time. [`static/js/core.js`](static/js/core.js) is the shell — it owns the
app bar, the shared overlay/toast, the clock + health status zone, time-of-day
dimming, and the per-app badges. Each app is a self-registering plain `<script>`
(no build step). Shipping apps today: **Home (overview)**, **Tasks**, **Network**.

To add one:

1. Copy [`static/js/app-template.js`](static/js/app-template.js) to
   `static/js/app-<yourid>.js`.
2. Set its `id` / `label` / `icon` (inline SVG — **not** emoji; the Pi image may
   lack an emoji font) / `order`, fill in `mount(root)`, and uncomment
   `registerApp(...)`.
3. Add one line to [`templates/index.html`](templates/index.html) after the other
   app scripts: `<script src="{{ url_for('static', filename='js/app-<yourid>.js') }}"></script>`.

**The contract** (`registerApp`), all fields but `id`/`label`/`mount` optional:

| field | purpose |
|---|---|
| `id` | unique string (tab memory + `data-app`) |
| `label` | text on the app-bar button |
| `icon` | inline SVG string |
| `order` | sort position in the bar (lower = left; default 100) |
| `mount(root)` | build your UI into `root`; lay out your own `.topbar` + `.app-scroll` |
| `unmount()` | stop timers/listeners (called before the next app mounts) |
| `onShow()` / `onHide()` | optional, around mount/unmount |
| `badge()` | optional async; return `{count}`, `{dot:true}`, or falsy (add `warn:true` for red). Polled ~60s so the bar shows status at rest. |

Shared globals from core.js (no import): `el`, `esc`, `toast`, `api`,
`parseDate`/`daysBetween`/`fmtDate`/`fmtDateTime`, `openOverlay`/`closeOverlay`,
`pollEvery(ms, fn)` (self-managing timer — stop it in `unmount`), and
`setHealth(key, "ok"|"warn")` (feeds the app-bar health dot). The shell guards
`mount()`: if an app throws, it shows a fallback card instead of blanking the kiosk.

---

## Project layout

```
.
├── app.py                       # Flask backend + JSON API
├── scheduler.py                 # all recurrence / due-date math
├── storage.py                   # atomic JSON load/save + first-run seeding
├── equipment.py                 # Equipment app: lifespans, costs, the plan, service history
├── home_facts.py                # Home facts tab: filter sizes, shutoffs, paint
├── hue.py                       # Philips Hue lights, over the local network
├── sonos.py                     # Sonos playback and volume, over the local network
├── test_scheduler.py            # unit tests for the date logic
├── test_scheduler_seasons.py    # ... custom intervals, seasons, migration, task API
├── requirements.txt             # Flask
├── data/
│   ├── seed_tasks.json          # committed task definitions (the seed)
│   └── tasks.json               # live state (generated, gitignored)
├── templates/
│   └── index.html               # single-page shell
├── static/
│   ├── css/style.css            # responsive dark kiosk theme (all apps)
│   └── js/
│       ├── core.js              # kiosk shell: app bar, overlay, clock/health, theming
│       ├── app-home-overview.js # Home — at-a-glance landing (clock + tiles)
│       ├── app-home.js          # Tasks — the maintenance app (Due Soon / Upcoming / Log / Settings)
│       ├── app-equipment.js     # Equipment — ten-year replacement plan, service history
│       ├── home-facts.js        # ... and its Home facts tab
│       ├── app-controls.js      # Lights & Music — Hue rooms and Sonos speakers
│       ├── app-network.js       # Network — device presence + eero data usage
│       └── app-template.js      # copy-me skeleton for a new app
├── deploy/
│   ├── home-dashboard.service          # backend systemd unit (templated)
│   ├── home-dashboard-kiosk.service    # cage+Chromium kiosk unit (templated)
│   ├── home-dashboard-backup.service   # daily backup unit (templated)
│   ├── home-dashboard-backup.timer     # schedules the backup (02:30 daily)
│   ├── start-kiosk.sh                  # waits for backend, execs Chromium kiosk
│   ├── backup.sh                       # snapshots the live data files (local + optional git)
│   └── backup.conf.example             # copy to backup.conf (gitignored) to configure
├── setup.sh                     # installs deps + services (run on the Pi)
└── update.sh                    # git pull + restart services
```

### API reference (all JSON, localhost only)

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/healthz` | Liveness probe (`{"ok": true}`); the kiosk launcher waits on it. |
| `GET` | `/api/state` | Full state + server's `today`. |
| `POST` | `/api/tasks/<id>/complete` | Mark complete; reschedule or clear; log it. |
| `POST` | `/api/tasks/<id>/trigger` | Surface an `as_needed` task as due now. |
| `PATCH` | `/api/tasks/<id>` | Edit `diy_status` / `priority` / `active` / `next_due`, or the schedule: `frequency` / `interval` / `days_of_week` / `months`. |
| `GET` / `POST` | `/api/family` | Chores, shopping, dinners. `POST` runs one `action` (see `family.py`) and returns the new state. |
| `GET` / `POST` | `/api/equipment` | Equipment and the ten-year plan. `POST` runs one `action` (see `equipment.py`) and returns the new state. |
| `GET` / `POST` | `/api/home-facts` | Home facts. `POST` runs one `action` (see `home_facts.py`) and returns the new state. |
| `GET` / `POST` | `/api/lights` | Hue rooms and scenes. `POST` runs one `action` (see `hue.py`). |
| `GET` / `POST` | `/api/music` | Sonos speakers. `POST` runs one `action` (see `sonos.py`). |
| `POST` | `/api/tasks` | Add a task: `name`, `category`, and schedule fields as above. |
| `GET` | `/api/history` | Completion log, newest first, with task names. |
