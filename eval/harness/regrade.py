"""Judges every saved run again with the current rules. No model is called: a run file holds
each probe's full reply, and the verdict needs nothing else.

    python3 eval/harness/regrade.py            # rewrite the verdicts in eval/results/runs
    python3 eval/harness/regrade.py --dry-run  # only say what would change

Citation counts and leakage are left as they were recorded: they do not depend on the rule
that changed. A probe whose verdict changes gets a `regraded` note with the old verdict.
"""
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness.grade import judge, observe  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    dry, changed = "--dry-run" in sys.argv, Counter()
    for path in sorted((ROOT / "eval/results/runs").glob("*/*/*.json")):
        record, touched = json.loads(path.read_text()), False
        for probe in record["probes"]:
            seen = observe(probe["reply"])
            verdict, old = judge(probe["expect"], seen), probe["grade"]
            if any(old[k] != v for k, v in verdict.items()):
                changed[(record["config"], record["model"], probe["kind"], f"{old['correct']} -> {verdict['correct']}")] += 1
                probe["regraded"] = {"on": date.today().isoformat(), "was": {k: old[k] for k in verdict}, "why": "a Researcher's report is judged on its conclusion only"}
                touched = True
            probe["grade"] = {**old, **verdict, "observed": seen}
        if touched and not dry:
            path.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n")
    for key, n in sorted(changed.items()):
        print(n, *key)
    print(sum(changed.values()), "verdicts changed" + (" (dry run)" if dry else ""))


if __name__ == "__main__":
    main()
