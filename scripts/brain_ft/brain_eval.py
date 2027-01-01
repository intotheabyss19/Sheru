"""Score Sheru's brain model on the test set in cases.py.

    ~/Projects/OpenJarvis/.venv/bin/python scripts/brain_ft/brain_eval.py [--adapter DIR] [--no-date] [--out FILE]

Builds exactly the request `jarvis serve` sends (system prompt and tool list captured in served_request.json),
renders it with the model's chat template (thinking off, as the server runs it), decodes greedily and checks
each next turn. --no-date leaves out the current-time line, as the brain runs today.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

MODEL = "/Users/ysh/Projects/Sheru/data/models/huihui-qwen3.6-35b-a3b-ablit-4bit"
SERVED = json.loads((HERE / "served_request.json").read_text())
TOOLS = SERVED["tools"]
SYSTEM = SERVED["messages"][0]["content"]


def now_line(dt: datetime) -> str:
    h = dt.strftime("%I").lstrip("0")
    return f"## Now\n\nIt is {dt.strftime('%A')} {dt.day} {dt.strftime('%B %Y')}, {h}:{dt.strftime('%M %p')} IST."


def system_prompt(dt: datetime | None, soul: str | None = None) -> str:
    s = SYSTEM
    if soul is not None:                     # swap in another persona (SOUL.md) to test prompt changes
        head, rest = s.split("## Agent Persona\n\n", 1)
        s = head + "## Agent Persona\n\n" + soul.strip() + "\n\n\n## User Profile" + rest.split("## User Profile", 1)[1]
    return s if dt is None else s.rstrip() + "\n\n" + now_line(dt)


# mlx_lm.server also takes a call whose closing </tool_call> is missing at the end of the reply (server.py: a
# reply that ends inside a tool call is still parsed), so this does too.
_CALL = re.compile(r"<tool_call>\s*<function=([\w.-]+)>(.*?)</function>\s*(?:</tool_call>|$)", re.S)
_PARAM = re.compile(r"<parameter=([\w.-]+)>\n?(.*?)\n?</parameter>", re.S)


def parse(text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip().replace("\u2019", "'").replace("\u2018", "'")
    calls = []
    for name, body in _CALL.findall(text):
        args = {}
        for k, v in _PARAM.findall(body):
            v = v.strip()
            try:
                args[k] = json.loads(v) if re.match(r"^[\[{\d-]", v) else v
            except json.JSONDecodeError:
                args[k] = v
        calls.append({"name": name, "args": args})
    spoken = _CALL.sub("", text).strip()
    return {"calls": calls, "text": spoken, "raw": text}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--adapter")
    ap.add_argument("--no-date", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--only", help="comma-separated case ids")
    ap.add_argument("--soul", help="a SOUL.md to use instead of the captured one")
    ap.add_argument("--samples", type=int, default=1, help="answers per case (with --temp > 0)")
    ap.add_argument("--temp", type=float, default=0.0, help="0 = greedy; the server runs at 0.7")
    ap.add_argument("--cases", default="cases", help="module with CASES (cases, cases_hard, ...)")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    from mlx_lm import generate, load
    from mlx_lm.sample_utils import make_sampler

    import importlib

    import mlx.core as mx
    cases = importlib.import_module(a.cases)
    mx.random.seed(a.seed)
    model, tok = load(MODEL, adapter_path=a.adapter)
    dt = None if a.no_date else datetime.fromisoformat(cases.NOW)
    soul = Path(a.soul).read_text() if a.soul else None
    sysmsg = {"role": "system", "content": system_prompt(dt, soul)}
    sampler = make_sampler(temp=a.temp)
    rows, by_cat = [], defaultdict(lambda: [0, 0])
    todo = [c for c in cases.CASES if not a.only or c["id"] in a.only.split(",")]
    t0 = time.time()
    for c in todo:
        prompt = tok.apply_chat_template([sysmsg] + c["msgs"], tools=TOOLS, add_generation_prompt=True,
                                         enable_thinking=False, tokenize=False)
        for _ in range(a.samples):
            out = generate(model, tok, prompt, max_tokens=350, sampler=sampler, verbose=False)
            act = parse(out)
            try:
                passed, why = c["check"](act)
            except Exception as e:  # noqa: BLE001 (a malformed argument is a failure, not a crash)
                passed, why = False, f"check error: {e}"
            by_cat[c["cat"]][0] += passed
            by_cat[c["cat"]][1] += 1
            rows.append({"id": c["id"], "cat": c["cat"], "pass": passed, "why": why, "out": act["raw"]})
            print(f"{'PASS' if passed else 'FAIL'} {c['id']:22s} {why:40s} | {act['raw'][:140]!r}", flush=True)
    total = sum(p for p, _ in by_cat.values())
    n = sum(m for _, m in by_cat.values())
    summary = {k: f"{p}/{m}" for k, (p, m) in sorted(by_cat.items())}
    print(f"\nSCORE {total}/{n}  {summary}  ({time.time() - t0:.0f}s, adapter={a.adapter}, date={not a.no_date})")
    if a.out:
        Path(a.out).write_text(json.dumps({"score": total, "n": n, "by_cat": summary, "adapter": a.adapter,
                                           "date": not a.no_date, "rows": rows}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
