"""Volume, media, timers, clipboard — all via AppleScript / shell, no AI."""
from __future__ import annotations

import subprocess
import threading
import time

_TIMERS: list[threading.Timer] = []


def _osa(script: str) -> str:
    return subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=10).stdout.strip()


def _osa_ok(script: str) -> bool:
    """Run AppleScript and report whether it succeeded (for callers that must know, e.g. routines)."""
    return subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=10).returncode == 0


def apply_volume(percent: int) -> bool:
    return _osa_ok(f"set volume output volume {max(0, min(100, int(percent)))}")


def set_volume(percent: int) -> str:
    percent = max(0, min(100, int(percent)))
    apply_volume(percent)
    return f"Volume {percent} percent."


def dark_mode(on: bool = True) -> bool:
    return _osa_ok('tell application "System Events" to tell appearance preferences to set dark mode to '
                   + ("true" if on else "false"))


def low_power_mode() -> bool:
    """Turn on Low Power Mode. pmset needs root, and `sudo -n` NEVER prompts: it fails at once unless a sudoers
    rule allows exactly this command without a password."""
    return subprocess.run(["sudo", "-n", "/usr/bin/pmset", "-a", "lowpowermode", "1"],
                          capture_output=True, text=True, timeout=10).returncode == 0


def change_volume(delta: int) -> str:
    cur = int(_osa("output volume of (get volume settings)") or 50)
    return set_volume(cur + delta)


def mute(state: bool = True) -> str:
    _osa(f"set volume output muted {'true' if state else 'false'}")
    return "Muted." if state else "Unmuted."


def window(action: str, ack: str = "Done.") -> str:
    """Move/resize the FRONTMOST window via Rectangle's URL scheme (Rectangle is installed). One-time enable:
    `defaults write com.knollsoft.Rectangle url -bool true` then restart Rectangle. `action` is a Rectangle
    action name, e.g. left-half, right-half, maximize, center, top-left."""
    subprocess.run(["open", f"rectangle://execute-action?name={action}"], check=False)
    return ack


def media(cmd: str) -> str:
    """cmd in play|pause|next|previous — targets Spotify if running, else Music."""
    app = "Spotify" if _osa('tell application "System Events" to (name of processes) contains "Spotify"') == "true" else "Music"
    verb = {"play": "play", "pause": "pause", "next": "next track", "previous": "previous track"}[cmd]
    _osa(f'tell application "{app}" to {verb}')
    return f"{cmd.capitalize()} on {app}."


def clipboard() -> str:
    return subprocess.run(["pbpaste"], capture_output=True, text=True).stdout


def set_timer(seconds: int, on_fire, label: str = "timer") -> str:
    from .. import alarms
    alarms.schedule(label.title(), int(seconds), on_fire, spoken=f"Your {label} is done.")   # rings a bell + shows in the menu bar
    m, s = divmod(int(seconds), 60)
    human = f"{m} minute{'s' if m != 1 else ''}" if m else ""
    human += (f" {s} seconds" if s and m else f"{s} seconds" if s else "")
    return f"Timer set for {human.strip()}."


def now() -> str:
    return time.strftime("It's %I:%M %p on %A, %B %d.").replace(" 0", " ")
