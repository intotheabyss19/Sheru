"""Regression test for ClaudeSession process handling: a new run (F5 mid-Claude-turn) must stop the earlier
`claude -p` instead of orphaning it, and the superseded run must go silent. Uses a fake `claude` executable, so it
needs no Mac, network, or login. Run: uv run python tests/test_claude_session.py
"""
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sheru import claude_code  # noqa: E402

# The task text picks the behaviour: "quick" answers and exits; "slow" says one sentence, then works until SIGINT,
# after which it still flushes a late sentence; "stubborn" ignores SIGINT. Everything exits by itself after 10s.
FAKE = f"""#!{sys.executable}
import json, os, signal, sys, time
task = sys.argv[2]
def say(s): print(json.dumps({{"type": "stream_event", "event": {{"delta": {{"type": "text_delta", "text": s}}}}}}), flush=True)
def result(s): print(json.dumps({{"type": "result", "result": s, "session_id": "sess-" + task}}), flush=True)
def on_int(*_):
    if task == "stubborn": return
    say(task + " late. "); result(task + " late.")
    os._exit(130)
signal.signal(signal.SIGINT, on_int)
open(os.path.join(os.environ["FAKE_PIDS"], task), "w").write(str(os.getpid()))
say(task + " hello. ")
if task != "quick":
    end = time.time() + 10
    while time.time() < end: time.sleep(0.05)
result(task + " hello.")
"""

fails = []
def check(name, cond, detail=""):
    print(("  ✓" if cond else "  ✗"), name, "" if cond else detail)
    if not cond:
        fails.append(name)


def wait_for(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        time.sleep(0.02)
    return cond()


class Run:
    """Starts one run and records every callback it receives."""
    def __init__(self, session, task):
        self.task, self.said, self.done, self.errors = task, [], [], []
        self.thread = session.run(task, self.said.append, self.done.append, self.errors.append)

    def pid(self):
        try:
            return int((pids / self.task).read_text())
        except (OSError, ValueError):
            return None

    def alive(self):
        try:
            os.kill(self.pid(), 0)
            return True
        except (ProcessLookupError, TypeError):      # TypeError: it never got far enough to write its pid
            return False


tmp = tempfile.TemporaryDirectory()
pids = Path(tmp.name) / "pids"
pids.mkdir()
fake = Path(tmp.name) / "claude"
fake.write_text(FAKE)
fake.chmod(0o755)
os.environ["FAKE_PIDS"] = str(pids)
claude_code.CLAUDE = str(fake)
claude_code.KILL_AFTER_S = 0.5

print("NEW RUN DURING A TURN")
s = claude_code.ClaudeSession()
old = Run(s, "slow")
check("first run is speaking", wait_for(lambda: old.said == ["slow hello."]), old.said)
new = Run(s, "quick")
check("earlier process is stopped", wait_for(lambda: not old.alive(), 3), f"pid {old.pid()} still running")
new.thread.join(5); old.thread.join(5)
check("new run speaks and finishes", (new.said, new.done, new.errors) == (["quick hello."], ["quick hello."], []),
      (new.said, new.done, new.errors))
check("superseded run stays silent", (old.said, old.done, old.errors) == (["slow hello."], [], []),
      (old.said, old.done, old.errors))
check("session id comes from the new run", s.session_id == "sess-quick", s.session_id)
check("not busy afterwards", not s.busy)

print("NEW RUN WHILE THE FIRST IS STILL STARTING")
(pids / "slow").unlink()
s = claude_code.ClaudeSession()
old, new = Run(s, "slow"), Run(s, "quick")
new.thread.join(5); old.thread.join(3)
check("earlier process is stopped", not old.thread.is_alive() and not old.alive())
check("only the new run calls back", (old.said, old.done, old.errors, new.done) == ([], [], [], ["quick hello."]),
      (old.said, old.done, old.errors, new.done))

print("CANCEL DURING STARTUP")
(pids / "slow").unlink(missing_ok=True)
s = claude_code.ClaudeSession()
r = Run(s, "slow")
check("cancel() reports it stopped something", s.cancel())
r.thread.join(3)
check("process is stopped", not r.thread.is_alive() and not r.alive())
check("ends as done, not as an error", (r.said, r.done, r.errors) == ([], [""], []), (r.said, r.done, r.errors))

print("PROCESS THAT IGNORES SIGINT")
s = claude_code.ClaudeSession()
r = Run(s, "stubborn")
wait_for(lambda: r.said)
s.cancel()
check("is killed after the grace period", wait_for(lambda: not r.alive(), 3))
r.thread.join(3)

print("MISSING EXECUTABLE")
claude_code.CLAUDE = str(Path(tmp.name) / "nope")
s = claude_code.ClaudeSession()
r = Run(s, "quick2")
r.thread.join(3)
check("reports one error and is not busy", len(r.errors) == 1 and not r.done and not s.busy, r.errors)

print(f"\n{'ALL PASSED' if not fails else str(len(fails)) + ' FAILED: ' + ', '.join(fails)}")
sys.exit(1 if fails else 0)
