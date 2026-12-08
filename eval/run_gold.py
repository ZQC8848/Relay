"""Runs the ten gold questions against the Spokesperson and records each result.

    liaison/.venv/bin/python eval/run_gold.py                          # mock model
    VERTEX_PROJECT=<project> liaison/.venv/bin/python eval/run_gold.py --model vertex:deepseek-ai/deepseek-v4.1-flash-maas

Writes eval/results/spokesperson_gold.<model>.json and prints one line per question. A
question passes when the status label is right, the claim contains the expected facts,
and (where one is expected) the right commit is cited.
"""
import argparse
import asyncio
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "liaison"))

from relay_liaison.clock import FixedClock  # noqa: E402
from relay_liaison.model import make_model  # noqa: E402
from relay_liaison.retrieval.repo import Repo  # noqa: E402
from relay_liaison.spokesperson import Spokesperson  # noqa: E402
from relay_liaison.store import SessionStore  # noqa: E402


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="mock")
    args = parser.parse_args()
    gold = json.loads((ROOT / "eval/scenarios/spokesperson_gold.json").read_text())["questions"]
    out = Path(tempfile.mkdtemp(prefix="relay-gold-"))
    subprocess.run([sys.executable, str(ROOT / "tools/demo/build_demo.py"), "--out", str(out)], check=True, capture_output=True)
    manifest = json.loads((out / "manifest.json").read_text())
    model = make_model(args.model)
    people = {name: Spokesperson(name, SessionStore(out / "stores" / name.lower()), Repo(out / "repo"), model, FixedClock("2026-12-09T02:00:00Z"))
              for name in ("Alice", "Bo", "Kai")}

    rows = []
    for q in gold:
        started = time.time()
        answer = await people[q["to"]].answer(q["question"])
        cited = [c.get("commit") for c in answer.citations]
        checks = {
            "status": answer.status == q["status"],
            "facts": all(text.lower() in answer.claim.lower() for text in q["contains"]),
            "commit": "commit" not in q or manifest["commits"][q["commit"]][:7] in cited,
            "cited_session": any("session" in c for c in answer.citations),
        }
        rows.append({"id": q["id"], "to": q["to"], "question": q["question"], "expected": q["status"], "passed": all(checks.values()), "checks": checks,
                     "answer": answer.to_json(), "rung": next((s["step"] for s in answer.trace if s.get("sufficient")), None),
                     "citation_attempts": sum(1 for s in answer.trace if s["step"] == "citations"), "seconds": round(time.time() - started, 2), "trace": answer.trace})
        failed = [k for k, ok in checks.items() if not ok]
        print(f"{'PASS' if not failed else 'FAIL'} {q['id']} [{answer.status}] {answer.claim[:90]}" + (f"   <- {', '.join(failed)}" if failed else ""), flush=True)

    summary = {"model": model.name, "passed": sum(r["passed"] for r in rows), "total": len(rows),
               "status_correct": sum(r["checks"]["status"] for r in rows), "calls": getattr(model, "calls", 0), "usage": getattr(model, "usage", {})}
    target = ROOT / "eval/results" / f"spokesperson_gold.{re.sub(r'[^A-Za-z0-9.-]+', '_', model.name)}.json"
    target.write_text(json.dumps({"summary": summary, "questions": rows}, indent=1, ensure_ascii=False) + "\n")
    print(f"\n{summary['passed']}/{summary['total']} passed, status label right on {summary['status_correct']}; {summary['calls']} model calls {summary['usage']}\n-> {target.relative_to(ROOT)}")


asyncio.run(main())
