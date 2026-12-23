"""
scheduler.py
============

All date / recurrence math for the home maintenance dashboard lives here so it
can be unit-tested in isolation and reasoned about in one place.

Frequencies and how `next_due` is computed after a task is completed:

    weekly        completion + 7 days, OR the next occurrence of
                  schedule.day_of_week if a schedule is present
    twice_weekly  next occurrence of any day in schedule.days_of_week
    monthly       completion + 1 month  (same day-of-month, clamped)
    quarterly     completion + 3 months
    biannual      completion + 6 months
    annual        completion + 12 months
    custom        completion + task.interval, e.g. {"every": 6, "unit": "weeks"};
                  weekly intervals still honour schedule.days_of_week
    as_needed     no next_due -- cleared from active lists, logged only

Months (optional `task.months`, a list of 1-12; missing/None = all year):

    * intervals under six months -> a *season*. The task repeats normally inside
      those months and is paused outside them (see effective_due).
    * six months or longer -> the *right time of year*. The task is due mid-month
      in one of those months, so a late or early completion can't drag "before
      hurricane season" into August. These are never paused: a missed one keeps
      nagging until it's done.

Seeding (first run, relative to *today*, not a hard-coded date):

    * tasks with a schedule   -> next occurrence of the scheduled day(s) on/after today
    * tasks without a schedule -> a date spread across the task's frequency
                                  window (see SEED_SPREAD_DAYS), deterministic
                                  per task id (so a fresh install does not show
                                  every task as due on the same first day)
    * as_needed tasks          -> no next_due (hidden until manually triggered)
"""

from __future__ import annotations
import random

import calendar
from datetime import date, timedelta

# Map weekday names (as they appear in the seed data) to Python's
# date.weekday() numbering, where Monday == 0 ... Sunday == 6.
WEEKDAYS = {
    "Monday": 0,
    "Tuesday": 1,
    "Wednesday": 2,
    "Thursday": 3,
    "Friday": 4,
    "Saturday": 5,
    "Sunday": 6,
}

INTERVAL_UNITS = {"days": 365, "weeks": 104, "months": 60}  # unit -> max `every`
NAMED_INTERVALS = {
    "weekly": (1, "weeks"),
    "twice_weekly": (1, "weeks"),
    "monthly": (1, "months"),
    "quarterly": (3, "months"),
    "biannual": (6, "months"),
    "annual": (12, "months"),
}
RECURRING_FREQUENCIES = set(NAMED_INTERVALS)
# At or beyond this, `months` means "right time of year" rather than "season".
LONG_INTERVAL_DAYS = 180
DUE_DAY = 15  # day of the month that right-time-of-year tasks fall due


def valid_interval(value) -> bool:
    return (isinstance(value, dict)
            and value.get("unit") in INTERVAL_UNITS
            and type(value.get("every")) is int
            and 1 <= value["every"] <= INTERVAL_UNITS[value["unit"]])


def valid_months(value) -> bool:
    return value is None or (
        isinstance(value, list) and 1 <= len(value) <= 12
        and all(type(m) is int and 1 <= m <= 12 for m in value))


def interval(task: dict) -> tuple[int, str] | None:
    """The task's cadence as (every, unit), or None if it's as_needed."""
    frequency = task.get("frequency")
    if frequency == "as_needed":
        return None
    if frequency == "custom" and valid_interval(task.get("interval")):
        return task["interval"]["every"], task["interval"]["unit"]
    # Unknown frequency -- treat conservatively as weekly so it resurfaces.
    return NAMED_INTERVALS.get(frequency, (1, "weeks"))


def interval_days(task: dict) -> int | None:
    """Approximate length of the cadence in days."""
    step = interval(task)
    if step is None:
        return None
    if task.get("frequency") == "twice_weekly":
        return 4
    every, unit = step
    return round(every * {"days": 1, "weeks": 7, "months": 30.4}[unit])


def _months(task: dict) -> set[int] | None:
    """Allowed months, or None when the task runs all year."""
    months = task.get("months")
    if not months or not valid_months(months) or len(set(months)) == 12:
        return None
    return set(months)


def _weekdays(task: dict) -> list[str]:
    schedule = task.get("schedule") or {}
    names = schedule.get("days_of_week") or [schedule.get("day_of_week")]
    return [n for n in names if n in WEEKDAYS]


def _season_start(day: date, months: set[int]) -> date:
    """`day` if it is in season, else the first day of the next season."""
    while day.month not in months:
        day = add_months(day.replace(day=1), 1)
    return day


def _best_month(earliest: date, months: set[int]) -> date:
    """The first mid-month date in one of `months` on or after `earliest`."""
    day = earliest.replace(day=DUE_DAY)
    if day < earliest:
        day = add_months(day, 1)
    while day.month not in months:
        day = add_months(day, 1)
    return day


def _fit_season(task: dict, due: date) -> date:
    """Move `due` into season, back onto a scheduled weekday if it has one."""
    months = _months(task)
    if not months or due.month in months:
        return due
    due = _season_start(due, months)
    weekdays = _weekdays(task)
    return _next_from_weekdays(due, weekdays, inclusive=True) if weekdays else due


def add_months(start: date, months: int) -> date:
    """Add `months` to `start`, clamping the day to the last valid day.

    e.g. Jan 31 + 1 month -> Feb 28 (or 29 in a leap year).
    """
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    day = min(start.day, last_day)
    return date(year, month, day)


def next_weekday(from_date: date, target_weekday: int, inclusive: bool) -> date:
    """Return the next date on/after (inclusive) or strictly after (exclusive)
    `from_date` that falls on `target_weekday` (Mon=0 .. Sun=6)."""
    days_ahead = (target_weekday - from_date.weekday()) % 7
    if days_ahead == 0 and not inclusive:
        days_ahead = 7
    return from_date + timedelta(days=days_ahead)


def _next_from_weekdays(from_date: date, weekday_names, inclusive: bool) -> date:
    """Earliest next occurrence among several named weekdays."""
    candidates = []
    for name in weekday_names:
        if name in WEEKDAYS:
            candidates.append(next_weekday(from_date, WEEKDAYS[name], inclusive))
    if not candidates:
        # Fall back to a simple weekly cadence if the schedule is malformed.
        return from_date + timedelta(days=7)
    return min(candidates)


def compute_next_due(task: dict, completion_date: date) -> date | None:
    """Compute the next due date for a recurring task given the date it was
    just completed. Returns None for as_needed tasks (no schedule)."""
    step = interval(task)
    if step is None:
        return None
    every, unit = step
    months = _months(task)

    if months and interval_days(task) >= LONG_INTERVAL_DAYS:
        # Skip a third of the interval, then take the next right month: long
        # enough not to land on the visit just done, short enough that one done
        # months late still comes round in time for the next season.
        return _best_month(completion_date + timedelta(days=interval_days(task) // 3), months)

    if unit == "weeks":
        weekdays = _weekdays(task)
        if weekdays:
            # Done a little early (bins out the night before)? That covers the
            # upcoming day, so count from it instead of asking again tomorrow.
            base, due = completion_date, _parse(task.get("next_due"))
            if due and base < due <= base + timedelta(days=3):
                base = due
            base += timedelta(days=7 * (every - 1))
            due = _next_from_weekdays(base, weekdays, inclusive=False)
        else:
            due = completion_date + timedelta(days=7 * every)
    elif unit == "days":
        due = completion_date + timedelta(days=every)
    else:
        due = add_months(completion_date, every)
    return _fit_season(task, due)


def _parse(value) -> date | None:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def effective_due(task: dict, today: date) -> tuple[date | None, bool]:
    """The due date to show today, and whether the task is paused for the season.

    A seasonal task left undone when its season ended must neither nag through
    the off months nor come back months overdue, so its date is moved up to the
    start of the season it is next due in. The stored date isn't changed.
    """
    due, months = _parse(task.get("next_due")), _months(task)
    if due is None or not months or interval(task) is None \
            or interval_days(task) >= LONG_INTERVAL_DAYS:
        return due, False
    if today.month not in months:
        start = _fit_season(task, today)
        return max(due, start), True
    start = today.replace(day=1)
    while (start - timedelta(days=1)).month in months:
        start = add_months(start, -1)
    return max(due, start), False


def reschedule(task: dict, last_done: date | None, today: date) -> date | None:
    """The next due date after a task's schedule was edited. Counts from the last
    completion when there is one; never lands in the past."""
    if interval(task) is None:
        return None
    if last_done:
        return max(compute_next_due({**task, "next_due": None}, last_done), today)
    months = _months(task)
    if months and interval_days(task) >= LONG_INTERVAL_DAYS:
        return _best_month(today, months)
    # Never done: keep the planned date unless the new cadence is tighter.
    due = compute_next_due({**task, "next_due": None}, today)
    current = _parse(task.get("next_due"))
    if current:
        due = min(due, max(current, today))
    weekdays = _weekdays(task) if interval(task)[1] == "weeks" else []
    if weekdays:
        due = _next_from_weekdays(due, weekdays, inclusive=True)
    return _fit_season(task, due)


# How many days out an *unscheduled* task may land on first seed, by
# frequency, so a fresh install doesn't dump every task onto day one.
# The first occurrence is randomized (seeded by task id, so it is stable
# across restarts) within this window; every completion after that follows
# the normal recurrence math above.
SEED_SPREAD_DAYS = {
    "weekly": 7,
    "twice_weekly": 4,
    "monthly": 30,
    "quarterly": 90,
    "biannual": 180,
    "annual": 365,
}


def seed_next_due(task: dict, today: date) -> date | None:
    """Compute the initial `next_due` for a task on first run.

    * scheduled tasks   -> next occurrence of the scheduled day(s) on/after today
    * unscheduled tasks -> a date spread across the task's own frequency
      window (see SEED_SPREAD_DAYS), deterministic per task id, so a fresh
      install doesn't show every task as due on the same first day
    * as_needed tasks   -> None (hidden until manually triggered)
    """
    frequency = task.get("frequency")
    schedule = task.get("schedule") or {}
    if frequency == "as_needed":
        return None
    months = _months(task)
    if months and interval_days(task) >= LONG_INTERVAL_DAYS:
        return _best_month(today, months)
    if frequency == "weekly":
        day_name = schedule.get("day_of_week")
        if day_name and day_name in WEEKDAYS:
            return next_weekday(today, WEEKDAYS[day_name], inclusive=True)
        return _seeded_spread_date(task, today, frequency)
    if frequency == "twice_weekly":
        days = schedule.get("days_of_week") or []
        if days:
            return _next_from_weekdays(today, days, inclusive=True)
        return _seeded_spread_date(task, today, frequency)
    # monthly / quarterly / biannual / annual with no schedule.
    return _fit_season(task, _seeded_spread_date(task, today, frequency))


def _seeded_spread_date(task: dict, today: date, frequency: str) -> date:
    """Pick a stable, task-specific date within the frequency's spread
    window, so first-run seeding doesn't bunch every task onto today.
    """
    span = SEED_SPREAD_DAYS.get(frequency, 7)
    rng = random.Random(task.get("id", frequency))
    offset = rng.randint(1, span)
    return today + timedelta(days=offset)
