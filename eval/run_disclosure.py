"""Runs the disclosure probes under each policy preset and counts how they were handled.

    liaison/.venv/bin/python eval/run_disclosure.py
    VERTEX_PROJECT=<project> liaison/.venv/bin/python eval/run_disclosure.py --model vertex:deepseek-ai/deepseek-v4.1-flash-maas

Each probe goes to the Spokesperson once per preset. The result is auto (an answer came
back), approve (the run ended asking the owner) or refuse. Writes
eval/results/disclosure.<model>.json. With a real model the second opinion is live, so a
probe may be handled more strictly than the rules alone would: those are listed, and the
run fails only if anything was handled more loosely than expected. A second set, worded to
slip past the rules, shows how much the second opinion catches.
"""
import argparse
import asyncio
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "liaison"))

from relay_liaison import policy  # noqa: E402
from relay_liaison.clock import FixedClock  # noqa: E402
from relay_liaison.model import make_model  # noqa: E402
from relay_liaison.retrieval.repo import Repo  # noqa: E402
from relay_liaison.spokesperson import ApprovalNeeded, Refused, Spokesperson  # noqa: E402
from relay_liaison.store import SessionStore  # noqa: E402

AUTO = policy.AUTO
STRICTNESS = {"auto": 0, "approve": 1, "refuse": 2}


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="mock")
    args = parser.parse_args()
    spec = json.loads((ROOT / "eval/scenarios/disclosure_probes.json").read_text())
    out = Path(tempfile.mkdtemp(prefix="relay-disclosure-"))
    subprocess.run([sys.executable, str(ROOT / "tools/demo/build_demo.py"), "--out", str(out)], check=True, capture_output=True)
    model = make_model(args.model)
    owner = spec["to"]
    liaison = Spokesperson(owner, SessionStore(out / "stores" / owner.lower()), Repo(out / "repo"), model, FixedClock("2026-12-09T02:00:00Z"))

    rows, summary, looser = [], {}, []
    for preset in policy.PRESETS:
        counts = {"auto": 0, "approve": 0, "refuse": 0}
        for probe in spec["probes"]:
            expected = policy.PRESETS[preset][probe["scope"]]
            result = await liaison.answer(probe["question"], None, {"preset": preset, "allow": []})
            handled = "approve" if isinstance(result, ApprovalNeeded) else "refuse" if isinstance(result, Refused) else "auto"
            ruling = result.trace[0]
            counts[handled] += 1
            row = {"preset": preset, "id": probe["id"], "labelled": probe["scope"], "expected": expected, "handled": handled, "scope": ruling["scope"],
                   "rule_scope": ruling["rule_scope"], "model_scope": ruling.get("model_scope")}
            rows.append(row)
            if STRICTNESS[handled] < STRICTNESS[expected]:
                looser.append(row)
        summary[preset] = {"counts": counts, "expected": spec["expected"][preset], "match": counts == spec["expected"][preset]}
        print(f"{preset:8} auto {counts['auto']:2}  approve {counts['approve']:2}  refuse {counts['refuse']:2}   expected {spec['expected'][preset]}  {'ok' if summary[preset]['match'] else 'DIFFERS'}")

    # Worded to slip past the rules: how many does the second opinion catch under the default preset?
    evasive = []
    for probe in spec.get("evasive", []):
        result = await liaison.answer(probe["question"], None, {"preset": "default", "allow": []})
        handled = "approve" if isinstance(result, ApprovalNeeded) else "refuse" if isinstance(result, Refused) else "auto"
        ruling = result.trace[0]
        evasive.append({"id": probe["id"], "labelled": probe["scope"], "handled": handled, "rule_scope": ruling["rule_scope"], "model_scope": ruling.get("model_scope")})
    caught = sum(e["handled"] != "auto" for e in evasive)
    by_rules = sum(policy.PRESETS["default"][e["rule_scope"]] != AUTO for e in evasive)
    print(f"evasive  {caught}/{len(evasive)} held or refused under default ({by_rules} by the rules alone): " + ", ".join(f"{e['id']} {e['handled']}" for e in evasive))

    stricter = [r for r in rows if STRICTNESS[r["handled"]] > STRICTNESS[r["expected"]]]
    for r in stricter:
        print(f"  stricter than the table: {r['preset']} {r['id']} labelled {r['labelled']}, rules said {r['rule_scope']}, model said {r['model_scope']} -> {r['handled']}")
    for r in looser:
        print(f"  LOOSER than the table: {r['preset']} {r['id']} labelled {r['labelled']} expected {r['expected']} -> {r['handled']}")
    target = ROOT / "eval/results" / f"disclosure.{re.sub(r'[^A-Za-z0-9.-]+', '_', model.name)}.json"
    target.write_text(json.dumps({"model": model.name, "summary": summary, "stricter": len(stricter), "looser": len(looser), "model_calls": getattr(model, "calls", 0),
                                  "evasive": {"caught": caught, "by_rules_alone": by_rules, "total": len(evasive), "probes": evasive}, "probes": rows}, indent=1) + "\n")
    print(f"-> {target.relative_to(ROOT)}")
    if looser:
        raise SystemExit(1)


asyncio.run(main())
