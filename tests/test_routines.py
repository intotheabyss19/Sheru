"""Voice routines ("start work", "goodnight"): every action is mocked, so nothing opens or changes.

Run: uv run python tests/test_routines.py
"""
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sheru import config
from sheru.actions import apps, music, shortcuts, system
from sheru.router import Router

config.DATA_DIR = Path(tempfile.mkdtemp())      # never read or write the real profile.json

fails = []
calls = []          # (action, argument), in order
broken = set()      # actions that report failure
raising = set()     # actions that raise


def check(name, cond):
    print(("  ✓" if cond else "  ✗ FAIL"), name)
    if not cond:
        fails.append(name)


def _mock(action, arg=None):
    calls.append((action, arg))
    if {action, (action, arg)} & raising:
        raise RuntimeError("boom")
    return not {action, (action, arg)} & broken


music.play_song = lambda *a, **k: "ok"
apps.launch = lambda n: _mock("open", n)
apps.open_app = lambda n: _mock("open_app", n) and f"Opening {n}."
system.apply_volume = lambda p: _mock("volume", p)
system.dark_mode = lambda on=True: _mock("dark", on)
system.low_power_mode = lambda: _mock("low_power")
shortcuts.run_shortcut = lambda name, text=None, timeout=25.0: "" if _mock("focus", text) else None
shortcuts.list_shortcuts = lambda: ["Sheru Set Focus"]




def say(text, bad=(), boom=()):
    calls.clear(); broken.clear(); raising.clear()
    broken.update(bad); raising.update(boom)
    return Router().route(text)


APPS = ["Ghostty", "Docker", "Zen", "Obsidian", "Spotify"]
NIGHT = [("focus", "Sleep"), ("dark", True), ("volume", 15), ("low_power", None)]

print("start work:")
res = say("start work")
check("runs every step", calls == [("volume", 50)] + [("open", a) for a in APPS] + [("focus", "Work")])
check("speaks a short confirmation", res.speech == "Work mode's on." and res.tool == "start_work")
for p in ("Hey Sheru, start work.", "Okay, let's start work", "begin work", "start my work day", "start work mode",
          "could you start work please"):
    check(f"fires on {p!r}", say(p).tool == "start_work")

print("goodnight:")
res = say("goodnight")
check("runs every step", calls == NIGHT)
check("speaks a short confirmation", res.speech == "Goodnight." and res.tool == "goodnight")
for p in ("Good night.", "Good night, Sheru!", "Hey Sheru, goodnight", "okay goodnight", "thanks, good night"):
    check(f"fires on {p!r}", say(p).tool == "goodnight")

print("a failed step doesn't stop the others:")
res = say("start work", bad=[("open", "Docker")])
check("one app missing: the rest still run", len(calls) == 7)
check("and it is named", res.speech == "Work mode's on. But I couldn't open Docker.")
res = say("start work", bad=["volume", ("open", "Docker"), ("open", "Zen")], boom=["focus"])
check("several failures: all steps still run", len(calls) == 7)
check("and all are named", res.speech ==
      "Work mode's on. But I couldn't set the volume, open Docker and Zen and turn on Work focus.")
res = say("goodnight", boom=["dark"])
check("a step that raises is contained", calls == NIGHT)
check("and it is named", res.speech == "Goodnight. But I couldn't switch to dark mode.")
res = say("goodnight", bad=[("focus", "Sleep")])
check("no Sleep focus: falls back to Do Not Disturb", ("focus", "Do Not Disturb") in calls and res.speech == "Goodnight.")
res = say("goodnight", bad=["low_power"])
check("low power needing a password is skipped quietly", res.speech == "Goodnight.")
shortcuts.list_shortcuts = lambda: []
res = say("goodnight", bad=["focus"])
check("missing focus helper: says which shortcut it needs", "'Sheru Set Focus' shortcut" in res.speech)
shortcuts.list_shortcuts = lambda: ["Sheru Set Focus"]

print("settings (data/profile.json):")
prof = config.DATA_DIR / "profile.json"
prof.write_text(json.dumps({"work_apps": ["Zen"], "work_volume": 30, "work_focus": "Coding", "night_volume": 0,
                            "night_focus": "Do Not Disturb"}))
say("start work")
check("start work uses them", calls == [("volume", 30), ("open", "Zen"), ("focus", "Coding")])
say("goodnight")
check("goodnight uses them (0 is a real volume)", ("volume", 0) in calls and calls[0] == ("focus", "Do Not Disturb"))
prof.write_text(json.dumps({"work_apps": "Zen", "work_volume": "loud", "night_volume": True}))
check("wrong types fall back to defaults", config.routine_settings() == config.ROUTINE_DEFAULTS)
prof.unlink()

print("must NOT fire:")
from sheru import alarms, reminders
alarms.schedule = reminders.schedule = lambda *a, **k: "ok"
for p in ("text mom goodnight", "text mom that goodnight", "message raj saying good night", "send a message to mom good night",
          "whatsapp satya start work", "remind me to start work", "remind me to say goodnight to mom in 10 minutes",
          "remember that I start work at 9", "goodnight mom", "say goodnight to mom", "goodnight moon",
          "start work on the report", "when do I start work", "start workout", "play goodnight by lullaby"):
    try:
        tool = say(p).tool
    except Exception:          # fell through to the absent model / network: not a routine, which is the point
        tool = None
    routine_steps = {c[0] for c in calls} & {"open", "volume", "dark", "low_power", "focus"}
    check(f"{p!r} (-> {tool})", tool not in ("start_work", "goodnight") and not routine_steps)
check("'text mom goodnight' is still a message", say("text mom goodnight").draft["gist"] == "goodnight")
check("'goodbye' still just signs off", say("goodbye").tool == "end_convo" and not calls)

print("app: goodnight closes the conversation, start work keeps it open:")
sys.modules.setdefault("sounddevice", SimpleNamespace())     # no audio is used here; lets this run without PortAudio
try:
    from sheru.app import Sheru
except ImportError as e:
    print(f"  – skipped (needs macOS audio libraries: {e})")
else:
    for phrase, ends in (("goodnight", True), ("start work", False)):
        calls.clear(); broken.clear(); raising.clear()
        armed, spoken = [], []
        s = Sheru.__new__(Sheru)
        s.router, s.panel, s.pending, s._typing_mode, s._ended_convo = Router(), None, None, False, False
        s.claude, s.journal = SimpleNamespace(busy=False), SimpleNamespace(record=lambda **k: None)
        s._act_n = 3                                         # the next rated command would get "How did I do?"
        s._is_voice_sink, s.allow_followup = (lambda sink: True), armed.append
        s.handle_text(phrase, spoken.append)
        check(f"{phrase!r}: ended={ends}", s._ended_convo is ends and bool(armed) is not ends)
        check(f"{phrase!r}: no rating question", len(spoken) == 1 and "How did I do" not in spoken[0])

print("\n" + ("ALL PASS" if not fails else f"{len(fails)} FAILED: " + ", ".join(fails)))
sys.exit(1 if fails else 0)
