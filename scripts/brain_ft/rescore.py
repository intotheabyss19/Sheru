"""Re-check saved answers after a change to the checks or the parser (no model needed).
    python3 rescore.py results/X.json [cases module]"""
import importlib, json, sys
from collections import defaultdict
from brain_eval import parse
d = json.load(open(sys.argv[1]))
mod = importlib.import_module(sys.argv[2] if len(sys.argv) > 2 else "cases")
checks = {c["id"]: c for c in mod.CASES}
by = defaultdict(lambda: [0, 0])
for r in d["rows"]:
    c = checks[r["id"]]
    try:
        p, why = c["check"](parse(r["out"]))
    except Exception as e:  # noqa: BLE001
        p, why = False, str(e)
    r["pass"], r["why"] = p, why
    by[r["cat"]][0] += p; by[r["cat"]][1] += 1
tot = sum(x for x, _ in by.values()); n = sum(y for _, y in by.values())
print(f"{sys.argv[1]}: {tot}/{n}", {k: f"{a}/{b}" for k, (a, b) in sorted(by.items())})
d["score"], d["by_cat"] = tot, {k: f"{a}/{b}" for k, (a, b) in sorted(by.items())}
json.dump(d, open(sys.argv[1], "w"), indent=1)
