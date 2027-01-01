"""Voice routines: "start work" and "goodnight". Each runs several existing Mac actions in a row.

Every step is independent: one that fails (or raises) is named in the spoken reply and the rest still run.
Settings are read from data/profile.json on every run, so edits apply without a restart — see config.routine_settings().
"""
from __future__ import annotations

import logging
from typing import Callable

from . import apps, shortcuts, system

log = logging.getLogger("sheru.routines")

FOCUS_SHORTCUT = "Sheru Set Focus"      # the same helper Shortcut the focus/DND voice commands use
FOCUS_TIMEOUT = 10.0                    # seconds; a prompt-blocked Shortcut must not stall the whole routine


def _try(label: str, step: Callable[[], bool]) -> bool:
    try:
        ok = bool(step())
    except Exception as e:
        log.warning("routine step %r raised: %s", label, e)
        return False
    if not ok:
        log.warning("routine step %r failed", label)
    return ok


def _set_focus(*modes: str) -> bool:
    """Turn on the first Focus that works."""
    return any(shortcuts.run_shortcut(FOCUS_SHORTCUT, text=m, timeout=FOCUS_TIMEOUT) is not None for m in modes)


def _focus_label(name: str) -> str:
    """Name the failed focus step, and say so when the cause is simply that the helper Shortcut doesn't exist."""
    if FOCUS_SHORTCUT in shortcuts.list_shortcuts():
        return name
    return f"{name}, which needs a '{FOCUS_SHORTCUT}' shortcut"


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def start_work(cfg: dict) -> str:
    failed = []
    if not _try("volume", lambda: system.apply_volume(cfg["work_volume"])):
        failed.append("set the volume")
    missing = [a for a in cfg["work_apps"] if not _try(f"open {a}", lambda a=a: apps.launch(a))]
    if missing:
        failed.append("open " + _join(missing))
    if not _try("work focus", lambda: _set_focus(cfg["work_focus"])):
        failed.append("turn on " + _focus_label(f"{cfg['work_focus']} focus"))
    return _report("Work mode's on.", failed)


def goodnight(cfg: dict) -> str:
    failed = []
    if not _try("night focus", lambda: _set_focus(cfg["night_focus"], "Do Not Disturb")):
        failed.append("turn on " + _focus_label(f"{cfg['night_focus']} focus"))
    if not _try("dark mode", system.dark_mode):
        failed.append("switch to dark mode")
    if not _try("volume", lambda: system.apply_volume(cfg["night_volume"])):
        failed.append("lower the volume")
    _try("low power mode", system.low_power_mode)      # optional: needs a sudoers rule, so a refusal is only logged
    return _report("Goodnight.", failed)


def _report(done: str, failed: list[str]) -> str:
    return done if not failed else f"{done} But I couldn't {_join(failed)}."
