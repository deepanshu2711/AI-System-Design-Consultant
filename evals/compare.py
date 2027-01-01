import json
import sys
from pathlib import Path


def load(name: str) -> dict:
    files = (Path("evals/results") / name).glob("*.json")
    return {r["case"]: r for r in (json.loads(f.read_text()) for f in files)}


old, new = load(sys.argv[1]), load(sys.argv[2])

for case in sorted(old.keys() & new.keys()):
    a, b = old[case], new[case]
    print(f"\n{case}")
    for key in ("check_score", "judge_score", "seconds"):
        print(f"  {key:12} {a.get(key, '-')} -> {b.get(key, '-')}")
    judges = {r["judge_model"] for r in (a, b) if "judge_model" in r}
    if len(judges) > 1:
        print("  WARNING: different judge models, so judge scores can't be compared")
    for name, passed in b["checks"].items():
        if a["checks"].get(name) and not passed:
            print(f"  BROKE: {name}")
        elif passed and a["checks"].get(name) is False:
            print(f"  FIXED: {name}")
