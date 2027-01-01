"""Tier 2: hand a task to Claude Code headless (`claude -p`, subscription auth) and stream spoken progress."""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import config

CLAUDE = shutil.which("claude") or str(Path.home() / ".local/bin/claude")
DEFAULT_TOOLS = "WebSearch,WebFetch,Read,Grep,Glob,LS"
KILL_AFTER_S = 3.0            # a process that ignores SIGINT this long gets killed
_SENTENCE = re.compile(r"(.+?[.!?])(?:\s+|$)")


@dataclass
class ClaudeSession:
    cwd: Path = field(default_factory=Path.home)
    allowed_tools: str = DEFAULT_TOOLS
    permission_mode: str = "default"          # acceptEdits when the user asks for file work
    max_turns: int = 25
    session_id: str | None = None
    _proc: subprocess.Popen | None = None
    _cancelled: bool = False      # the current run was cancelled: it ends silently via on_done("")
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)   # guards _proc + _cancelled

    def run(self, task: str, on_sentence: Callable[[str], None], on_done: Callable[[str], None] | None = None,
            on_error: Callable[[str], None] | None = None, resume: bool = False,
            extra_args: list[str] | None = None, max_seconds: float = 150.0) -> threading.Thread:
        """Start `claude -p`; a thread speaks text as sentences complete, then calls on_done(final_text).
        A run still in progress is stopped and superseded: it says nothing more and calls no callbacks."""
        args = [CLAUDE, "-p", task, "--output-format", "stream-json", "--verbose", "--include-partial-messages",
                "--permission-mode", self.permission_mode, "--max-turns", str(self.max_turns),
                "--allowedTools", self.allowed_tools,
                "--append-system-prompt", ("You are speaking to the user through a voice assistant named Sheru. Keep every reply "
                                           "under four short sentences of plain, natural spoken words; no markdown, no lists, no code "
                                           "unless asked to write a file. Do NOT narrate your tools, steps, or process — just give the answer directly."
                                           + config.reply_directive(task))]
        if resume and self.session_id:
            args += ["--resume", self.session_id]
        args += extra_args or []
        # Never look like a nested Claude Code session, but keep CLAUDE_CONFIG_DIR (which login to use).
        env = {k: v for k, v in os.environ.items()
               if not (k.startswith("CLAUDE_CODE") or k == "CLAUDECODE" or k in ("CLAUDE_PID", "CLAUDE_EFFORT"))}
        env.pop("ANTHROPIC_API_KEY", None)  # subscription auth only
        if config.CLAUDE_CONFIG_DIR:        # pin the personal login; default ~/.claude may be an org with Claude Code disabled
            env["CLAUDE_CONFIG_DIR"] = config.CLAUDE_CONFIG_DIR

        # Start the process here, not in the thread, so cancel()/busy/the next run() always see it (no startup race).
        proc, start_error = None, ""
        with self._lock:
            old, self._proc, self._cancelled = self._proc, None, False     # detach first, so it can't speak while dying
            self._stop(old)
            try:
                proc = self._proc = subprocess.Popen(args, cwd=self.cwd, env=env, stdout=subprocess.PIPE,
                                                     stderr=subprocess.PIPE, text=True, bufsize=1)
            except OSError as e:
                start_error = str(e)

        errored = [None]

        def _say(text: str) -> bool:
            if self._proc is not proc or self._cancelled:      # superseded or cancelled -> stay silent
                return False
            on_sentence(text)
            return True

        def _timeout():
            if proc.poll() is None:
                errored[0] = "timed out"
                self._stop(proc)

        def _pump():
            if proc is None:
                (on_error or on_sentence)(start_error)
                return
            watchdog = threading.Timer(max_seconds, _timeout)
            watchdog.daemon = True
            watchdog.start()
            buf, final, spoke, session_id = "", "", False, None
            for line in proc.stdout:
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                t = ev.get("type")
                if t == "stream_event":
                    d = ev.get("event", {}).get("delta", {})
                    if d.get("type") == "text_delta":
                        buf += d["text"]
                        while (m := _SENTENCE.match(buf)):
                            spoke = _say(m.group(1).strip()) or spoke; buf = buf[m.end():]
                elif t == "result":
                    session_id = ev.get("session_id")
                    final = ev.get("result") or ""
                    if ev.get("is_error") or ev.get("subtype", "").startswith("error"):
                        errored[0] = final or ev.get("subtype") or "unknown error"
                        final = ""
            if buf.strip():
                spoke = _say(buf.strip()) or spoke
            rc = proc.wait()
            watchdog.cancel()
            with self._lock:
                if self._proc is not proc:      # superseded: the newer run owns the session now
                    return
                self._proc = None
                cancelled = self._cancelled
                self.session_id = session_id or self.session_id
            if cancelled:
                if on_done:
                    on_done("")
                return
            if errored[0] == "timed out" and not final:
                (on_error or on_sentence)("That took too long, so I stopped it.")
                return
            if (rc not in (0, 130) or errored[0]) and not final:
                if on_error:
                    on_error(errored[0] or (proc.stderr.read() or "")[-300:])
                else:
                    on_sentence("Claude Code ran into a problem.")
                return
            if not spoke and final.strip():         # streaming produced no audio -> speak the answer so it's never a silent "success"
                on_sentence(final.strip())
            if on_done:
                on_done(final)

        th = threading.Thread(target=_pump, name="sheru-claude", daemon=True)
        th.start()
        return th

    @staticmethod
    def _stop(proc: subprocess.Popen | None) -> bool:
        """Interrupt `proc` without waiting for it; kill it if it is still there after KILL_AFTER_S."""
        if proc is None or proc.poll() is not None:
            return False
        proc.send_signal(signal.SIGINT)
        killer = threading.Timer(KILL_AFTER_S, proc.kill)      # kill() is a no-op once the process has exited
        killer.daemon = True
        killer.start()
        return True

    def cancel(self) -> bool:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                return False
            self._cancelled = True               # before the signal, so nothing it flushes on the way out is spoken
            return self._stop(self._proc)

    @property
    def busy(self) -> bool:
        with self._lock:               # waits out a run() that is swapping processes, so it never looks idle mid-swap
            return self._proc is not None and self._proc.poll() is None


def open_interactive(prompt: str, cwd: Path | None = None, resume: bool = False) -> None:
    """Escape hatch: a Ghostty window running interactive Claude Code with the prompt pre-filled.
    resume=True continues the most recent conversation in `cwd` (so the trainer keeps full Sheru context)."""
    args = ["open", "-na", "Ghostty", "--args", "--window-save-state=never",
            f"--working-directory={cwd or Path.home()}", "-e", CLAUDE]
    if resume:
        args.append("--continue")
    args.append(prompt)
    env = {**os.environ}
    if config.CLAUDE_CONFIG_DIR:            # same personal-login pin for the interactive trainer window
        env["CLAUDE_CONFIG_DIR"] = config.CLAUDE_CONFIG_DIR
    subprocess.Popen(args, env=env)
