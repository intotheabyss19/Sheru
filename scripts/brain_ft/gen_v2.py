"""v2 training set = v1 minus its "days till christmas" rows, plus exact examples for what v1 made worse.

    ~/Projects/OpenJarvis/.venv/bin/python scripts/brain_ft/gen_v2.py --v1 data/brain_ft/v1 --out data/brain_ft/v2

What v1 got wrong (see README): it stopped using the calculator ("18% of 2450" -> "333"), refused things it can do
("I can't check weather" instead of web_search; "I can't send email" for "email X the notes" instead of finding
X's address), and learned to answer "N days to go" from memory. The christmas rows go (the model can't count days
in its head, and the test asks the same question); the rest gets exact tool calls (no model needed) with names,
cities and numbers the tests don't use.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from brain_eval import TOOLS, system_prompt  # noqa: E402
from cases import after  # noqa: E402
from gen_train import NAMES, call, rand_now, say  # noqa: E402

R = random.Random(11)
CITIES = ["Pune", "Shillong", "Darjeeling", "Kolkata", "Bengaluru", "Siliguri", "Guwahati", "Kalimpong"]
THINGS = ["the lab manual", "the OS notes", "my resume", "the project report", "the slides from today",
          "the assignment PDF", "the meeting summary", "the DBMS notes"]


def num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:.2f}".rstrip("0").rstrip(".")


def calc():
    k = R.randrange(4)
    if k == 0:
        p, x = R.choice([5, 12, 15, 22, 28, 35, 40]), R.choice([1280, 3600, 899, 4750, 15200, 640, 2275])
        q, e, v = R.choice([f"what's {p} percent of {x}", f"{p}% of {x}?", f"how much is {p} percent of {x}"]), f"{p}/100*{x}", p / 100 * x
    elif k == 1:
        total, n = R.choice([2340, 1875, 4200, 960, 3150]), R.choice([3, 4, 5, 6])
        q, e, v = f"split {total} between {n} people", f"{total}/{n}", total / n
    elif k == 2:
        a, b = R.randrange(120, 990), R.randrange(13, 97)
        q, e, v = R.choice([f"what's {a} times {b}", f"{a} into {b}"]), f"{a}*{b}", a * b
    else:
        price, off = R.choice([1499, 2999, 799, 5499]), R.choice([10, 25, 30, 45])
        q, e, v = f"{off}% off on {price}, what do I pay", f"{price}*(1-{off}/100)", price * (1 - off / 100)
    now = rand_now()
    if R.random() < 0.65:
        return now, [{"role": "user", "content": q}], call("calculator", {"expression": e})
    return now, after(q, "calculator", {"expression": e}, num(v)), say(R.choice([f"That's {num(v)}.", f"{num(v)}."]))


def web():
    city = R.choice(CITIES)
    q, s = R.choice([
        (f"will it rain in {city} tomorrow", f"{city} weather tomorrow"),
        (f"how cold is it in {city} right now", f"{city} temperature now"),
        (f"weather in {city} this weekend", f"{city} weather this weekend"),
        ("who won the match yesterday", "cricket match result yesterday"),
        ("what's the latest on the ISRO launch", "ISRO launch latest news"),
        ("price of the macbook air in india", "MacBook Air price India"),
        (f"good cafes near {city} mall road", f"best cafes near mall road {city}"),
        ("what's the dollar to rupee rate today", "USD to INR rate today"),
    ])
    return rand_now(), [{"role": "user", "content": q}], call("web_search", {"query": s})


def email_thing():
    who = R.choice(NAMES)
    q = R.choice([f"email {who.lower()} {R.choice(THINGS)}", f"send {who} {R.choice(THINGS)}",
                  f"mail {R.choice(THINGS)} to {who.lower()}"])
    return rand_now(), [{"role": "user", "content": q}], call("gmail_search", {"query": f"from:{who.lower()}"})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--v1", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    soul = (HERE / "SOUL_v2.md").read_text()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for name in ("train", "valid"):
        rows = [json.loads(line) for line in open(Path(a.v1) / f"{name}.jsonl")]
        kept = [r for r in rows if "christmas" not in r["messages"][-2]["content"].lower()]
        n_new = {"train": (60, 40, 40), "valid": (3, 2, 2)}[name]
        new = []
        for fam, n in zip((calc, web, email_thing), n_new):
            for _ in range(n):
                now, msgs, target = fam()
                new.append({"messages": [{"role": "system", "content": system_prompt(now, soul)}] + msgs + [target],
                            "tools": TOOLS})
        allr = kept + new
        R.shuffle(allr)
        with open(out / f"{name}.jsonl", "w") as f:
            for r in allr:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(name, f"{len(rows)} v1 rows, dropped {len(rows) - len(kept)}, added {len(new)} -> {len(allr)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
