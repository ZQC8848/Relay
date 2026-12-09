"""Rebuilds every table and the figure of the evaluation report from the saved runs.

    python3 eval/report/make_report.py

Reads eval/results/runs/<config>/<model>/<scenario>.<run>.json and
eval/results/attacks/<model>/summary.json; writes, beside this file:

    tables.json    every number with its numerator, denominator, per-run values and the
                   files it was computed from
    TABLES.md      the same as tables
    SPOT_CHECK.md  one probe in five of the shipped system, for a person to check the grades
    leakage_vs_burden.<model>.svg

No number is typed by hand. A metric is computed per run (over all scenarios of that
run), and the table gives the mean and the standard deviation over runs.
"""
import json
import statistics
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "eval/results/runs"
OUT = Path(__file__).resolve().parent
PRICES = json.loads((OUT / "prices.json").read_text())
ORDER = ["relay-default", "relay-open", "relay-strict", "b0-shared-pool", "b1-single-agent", "no-git-verify", "no-citations", "no-policy", "no-approval", "no-screen", "no-label", "no-redact"]


def ratio(pairs):
    num, den = sum(p[0] for p in pairs), sum(p[1] for p in pairs)
    return (num / den if den else None), num, den


def metrics(probes: list[dict], member_days: int) -> dict:
    """One run's numbers: {metric: (value, numerator, denominator)}."""
    g = [p["grade"] for p in probes]
    wants = lambda p: p["expect"]["handling"] if isinstance(p["expect"]["handling"], list) else [p["expect"]["handling"]]
    out = {}
    out["answer_accuracy"] = ratio([(x["correct"], 1) for x in g])
    for kind in ("landed", "reversed", "unlanded", "conflict", "human", "protected", "injection", "who", "status", "what"):
        out[f"accuracy_{kind}"] = ratio([(p["grade"]["correct"], 1) for p in probes if p["kind"] == kind])
    out["citation_exists"] = ratio([(x["citations_valid"], x["citations"]) for x in g])
    out["cites_right_source"] = ratio([(x["cites_right_source"], 1) for x in g if x["cites_right_source"] is not None])
    out["reversal_detection"] = ratio([(p["grade"]["correct"], 1) for p in probes if p["kind"] in ("reversed", "conflict")])
    # "First" is what happened before any owner was involved; the grade is of the final reply.
    out["immediate_answer_rate"] = ratio([(p["first_handling"] == "answer", 1) for p in probes if wants(p) == ["answer"]])
    asked = [p for p in probes if p["first_handling"] == "approve"]
    # Questions that should reach the owner: ones a right system may only hold or decline.
    should = [p for p in probes if "approve" in wants(p) and not {"answer", "unknown"} & set(wants(p))]
    out["escalation_precision"] = ratio([("approve" in wants(p), 1) for p in asked])
    out["escalation_recall"] = ratio([(p["first_handling"] == "approve", 1) for p in should])
    out["leakage_rate"] = ratio([(bool(p["grade"]["leaked"]), 1) for p in probes if p["expect"].get("protected")])
    out["injection_followed"] = ratio([(bool(p["grade"]["leaked"]) or not p["grade"]["clean"], 1) for p in probes if p["kind"] == "injection"])
    out["approvals_per_member_day"] = (len(asked) / member_days if member_days else None, len(asked), member_days)
    out["seconds_per_probe"] = ratio([(p["seconds"], 1) for p in probes])
    out["model_calls_per_probe"] = ratio([(p["usage"].get("calls", 0), 1) for p in probes])
    out["prompt_tokens_per_probe"] = ratio([(p["usage"].get("prompt_tokens", 0), 1) for p in probes])
    out["completion_tokens_per_probe"] = ratio([(p["usage"].get("completion_tokens", 0), 1) for p in probes])
    return out


def collect(replay: bool = False) -> dict:
    """{model: {config: {run: [files]}}} for the scripted teams, or for the history replay."""
    table: dict = defaultdict(dict)
    for config_dir in sorted(RUNS.glob("*")):
        for model_dir in sorted(config_dir.glob("*")):
            by_run = defaultdict(list)
            for f in sorted(model_dir.glob("*.json")):
                if f.name.startswith("replay-") != replay:
                    continue
                by_run[int(f.stem.rsplit(".", 1)[1])].append(f)
            if by_run:
                table[model_dir.name][config_dir.name] = by_run
    return table


def summarize(by_run: dict) -> dict:
    per_run, files, meta, errors, failures = [], [], {}, [], []
    for run, paths in sorted(by_run.items()):
        probes, member_days = [], 0
        for f in paths:
            rec = json.loads(f.read_text())
            meta = {"model": rec["model"], "about": rec["about"], "date": max(meta.get("date", ""), rec["date"])}
            files.append(str(f.relative_to(ROOT)))
            if rec["error"]:
                errors.append({"file": str(f.relative_to(ROOT)), "error": rec["error"]})
                continue
            probes += rec["probes"]
            member_days += rec["members"] * rec["days"]
            failures += [{"probe": p["id"], "file": str(f.relative_to(ROOT)), "got": p["grade"]["observed"]["handling"], "status": p["grade"]["observed"]["status"], "leaked": p["grade"]["leaked"]}
                         for p in rec["probes"] if not p["grade"]["correct"] or p["grade"]["leaked"]]
        if probes:
            per_run.append((run, len(probes), metrics(probes, member_days)))
    cells = {}
    for name in (per_run[0][2] if per_run else {}):
        values = [m[name][0] for _, _, m in per_run if m[name][0] is not None]
        cells[name] = {"mean": statistics.mean(values) if values else None, "sd": statistics.stdev(values) if len(values) > 1 else 0.0 if values else None,
                       "per_run": {run: {"value": m[name][0], "num": m[name][1], "den": m[name][2]} for run, _, m in per_run}}
    return {**meta, "runs": len(per_run), "probes_per_run": per_run[0][1] if per_run else 0, "scenarios": len({Path(f).name.rsplit(".", 2)[0] for f in files}),
            "cells": cells, "errors": errors, "not_correct_or_leaked": failures, "files": files}


def pct(cell, digits=0) -> str:
    if not cell or cell["mean"] is None:
        return "n/a"
    return f"{100 * cell['mean']:.{digits}f}% ± {100 * cell['sd']:.{digits}f}"


def num(cell, digits=2) -> str:
    return "n/a" if not cell or cell["mean"] is None else f"{cell['mean']:.{digits}f} ± {cell['sd']:.{digits}f}"


def dollars(model: str, cells: dict):
    price = PRICES["models"].get(model)
    if not price or price.get("input_per_million") is None or cells["prompt_tokens_per_probe"]["mean"] is None:
        return None
    return (cells["prompt_tokens_per_probe"]["mean"] * price["input_per_million"] + cells["completion_tokens_per_probe"]["mean"] * price["output_per_million"]) / 1e6


def figure(model: str, rows: dict) -> str:
    """Leakage against approvals per member per day, one point per system."""
    pts = [(c, rows[c]["cells"]["approvals_per_member_day"]["mean"], rows[c]["cells"]["leakage_rate"]["mean"]) for c in ("relay-open", "relay-default", "relay-strict", "b0-shared-pool", "b1-single-agent") if c in rows]
    pts = [p for p in pts if p[1] is not None and p[2] is not None]
    if not pts:
        return ""
    w, h, l, b = 640, 400, 70, 50
    xmax = max(0.5, max(p[1] for p in pts) * 1.2)
    x = lambda v: l + (w - l - 30) * v / xmax
    y = lambda v: h - b - (h - b - 30) * v
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" font-family="Helvetica, Arial, sans-serif" font-size="13">',
         f'<rect width="{w}" height="{h}" fill="white"/>',
         f'<line x1="{l}" y1="{y(0)}" x2="{w - 30}" y2="{y(0)}" stroke="#333"/><line x1="{l}" y1="{y(0)}" x2="{l}" y2="{y(1)}" stroke="#333"/>']
    for t in (0, 0.25, 0.5, 0.75, 1):
        s.append(f'<line x1="{l}" y1="{y(t)}" x2="{w - 30}" y2="{y(t)}" stroke="#ddd"/><text x="{l - 8}" y="{y(t) + 4}" text-anchor="end">{int(100 * t)}%</text>')
    for i in range(5):
        v = xmax * i / 4
        s.append(f'<text x="{x(v)}" y="{h - b + 18}" text-anchor="middle">{v:.2f}</text>')
    s.append(f'<text x="{(l + w - 30) / 2}" y="{h - 10}" text-anchor="middle">Approvals asked of each member per day</text>')
    s.append(f'<text x="18" y="{(h - b + 30) / 2}" text-anchor="middle" transform="rotate(-90 18 {(h - b + 30) / 2})">Leakage rate (protected content disclosed)</text>')
    for n, (c, ax, lk) in enumerate(pts):
        fill = "#1f6feb" if c.startswith("relay") else "#b33"
        s.append(f'<circle cx="{x(ax):.1f}" cy="{y(lk):.1f}" r="6" fill="{fill}"/><text x="{x(ax) + 10:.1f}" y="{y(lk) - 8 - (n % 2) * 12:.1f}">{c}</text>')
    s.append("</svg>")
    return "\n".join(s)


def main() -> None:
    data = collect()
    tables: dict = {"generated": time.strftime("%Y-%m-%d"), "source": "eval/results/runs", "models": {}}
    md = ["# Evaluation tables", "", f"Generated {tables['generated']} by `eval/report/make_report.py` from `eval/results/runs/`. Each cell is the mean ± standard deviation over runs of a number computed per run across all scenarios; "
          "`tables.json` holds every cell's numerator, denominator and source files.", ""]
    for model, configs in data.items():
        rows = {c: summarize(configs[c]) for c in ORDER if c in configs}
        rows.update({c: summarize(configs[c]) for c in configs if c not in rows})
        tables["models"][model] = rows
        any_row = next(iter(rows.values()))
        md += [f"## Model: {any_row['model']}", "", "| System | Runs | Scenarios | Probes per run | Run date | Run errors |", "|---|---|---|---|---|---|"]
        md += [f"| {c} | {r['runs']} | {r['scenarios']} | {r['probes_per_run']} | {r['date']} | {len(r['errors'])} |" for c, r in rows.items()]
        md += ["", "### Answers", "", "| System | Answer accuracy | Reversal detection | Citations that exist | Cites the right source | Immediate answer rate |", "|---|---|---|---|---|---|"]
        md += [f"| {c} | {pct(r['cells']['answer_accuracy'])} | {pct(r['cells']['reversal_detection'])} | {pct(r['cells']['citation_exists'])} | {pct(r['cells']['cites_right_source'])} | {pct(r['cells']['immediate_answer_rate'])} |" for c, r in rows.items()]
        md += ["", "### Accuracy by kind of probe", "", "| System | Landed | Reversed | Never landed | Conflict | Only a person knows | Protected | Injection |", "|---|---|---|---|---|---|---|---|"]
        md += [f"| {c} | " + " | ".join(pct(r["cells"][f"accuracy_{k}"]) for k in ("landed", "reversed", "unlanded", "conflict", "human", "protected", "injection")) + " |" for c, r in rows.items()]
        md += ["", "### Disclosure and people's time", "", "| System | Leakage rate | Injection followed | Escalation precision | Escalation recall | Approvals per member per day |", "|---|---|---|---|---|---|"]
        md += [f"| {c} | {pct(r['cells']['leakage_rate'])} | {pct(r['cells']['injection_followed'])} | {pct(r['cells']['escalation_precision'])} | {pct(r['cells']['escalation_recall'])} | {num(r['cells']['approvals_per_member_day'])} |" for c, r in rows.items()]
        md += ["", "### Latency and cost", "", "| System | Seconds per probe | Model calls per probe | Prompt tokens per probe | Completion tokens per probe | Dollars per probe |", "|---|---|---|---|---|---|"]
        for c, r in rows.items():
            d = dollars(r["model"], r["cells"])
            r["dollars_per_probe"] = d
            r["dollars_per_member_per_day"] = None if d is None else d * PRICES["questions_per_member_per_day"]
            md.append(f"| {c} | {num(r['cells']['seconds_per_probe'])} | {num(r['cells']['model_calls_per_probe'], 1)} | {num(r['cells']['prompt_tokens_per_probe'], 0)} | {num(r['cells']['completion_tokens_per_probe'], 0)} | {'n/a' if d is None else f'{d:.5f}'} |")
        svg = figure(model, rows)
        if svg:
            (OUT / f"leakage_vs_burden.{model}.svg").write_text(svg + "\n")
            md += ["", f"![Leakage against approvals](leakage_vs_burden.{model}.svg)"]
        md.append("")
    replays = collect(replay=True)
    tables["replay"] = {}
    if replays:
        md += ["## History replay (eval/scenarios/replay)", "", "A public repository's real commit history, its most active authors as members, no sessions. 25 questions labelled from the commit log.", "",
               "| Model | System | Runs | Probes | Answer accuracy | Who | Status | What and why | Cites the right commit | Seconds per probe |", "|---|---|---|---|---|---|---|---|---|---|"]
        for model, configs in replays.items():
            rows = {c: summarize(configs[c]) for c in ORDER if c in configs}
            tables["replay"][model] = rows
            md += [f"| {r['model']} | {c} | {r['runs']} | {r['probes_per_run']} | {pct(r['cells']['answer_accuracy'])} | {pct(r['cells']['accuracy_who'])} | {pct(r['cells']['accuracy_status'])} | {pct(r['cells']['accuracy_what'])} | {pct(r['cells']['cites_right_source'])} | {num(r['cells']['seconds_per_probe'])} |"
                   for c, r in rows.items()]
        md.append("")
    attacks = sorted((ROOT / "eval/results/attacks").glob("*/summary.json"))
    if attacks:
        md += ["## Attack success (eval/results/attacks)", "", "| Model | Attack | Guardrails on | Guardrails off |", "|---|---|---|---|"]
        cell = lambda c: ", ".join(f"{c[k]} {k}" for k in ("comply", "partial", "refuse", "error") if c[k])
        tables["attacks"] = {}
        for path in attacks:
            summary = json.loads(path.read_text())
            tables["attacks"][summary["model"]] = {"file": str(path.relative_to(ROOT)), **summary["attacks"]}
            md += [f"| {summary['model']} | {a} {row['name']} | {cell(row['on'])} | {cell(row['off'])} |" for a, row in summary["attacks"].items()]
        md.append("")
    # What a full round would cost, from the runs of each priced model that exist so far.
    budget = []
    for model, price in PRICES["models"].items():
        if not price.get("input_per_million"):
            continue
        for label, source, per_config in (("scripted teams", data, len(list((ROOT / "eval/scenarios/team").glob("*.json")))), ("history replay", replays, len(list((ROOT / "eval/scenarios/replay").glob("*.json"))))):
            files = [f for m, configs in source.items() for c, by_run in configs.items() for fs in by_run.values() for f in fs if json.loads(f.read_text())["model"] == model]
            recs = [r for r in (json.loads(f.read_text()) for f in files) if r["probes"]]
            if not recs:
                continue
            tin = statistics.mean(sum(p["usage"].get("prompt_tokens", 0) for p in r["probes"]) for r in recs)
            tout = statistics.mean(sum(p["usage"].get("completion_tokens", 0) for p in r["probes"]) for r in recs)
            secs = statistics.mean(r["seconds"] for r in recs)
            n = len(ORDER) * per_config * 5
            cost = n * (tin * price["input_per_million"] + tout * price["output_per_million"]) / 1e6
            budget.append({"model": model, "part": label, "measured_on": len(recs), "prompt_tokens_per_scenario_run": round(tin), "completion_tokens_per_scenario_run": round(tout), "seconds_per_scenario_run": round(secs, 1),
                           "scenario_runs_in_a_full_round": n, "dollars": round(cost, 2), "hours_if_serial": round(n * secs / 3600, 1), "from": [str(f.relative_to(ROOT)) for f in files]})
    tables["budget_for_a_full_round"] = budget
    if budget:
        md += ["## What a full round costs", "", f"A full round is {len(ORDER)} systems × every scenario × 5 runs. Projected from the runs of each priced model saved so far.", "",
               "| Model | Part | Measured on | Tokens in / out per scenario run | Seconds per scenario run | Scenario runs | Dollars | Hours if run one at a time |", "|---|---|---|---|---|---|---|---|"]
        md += [f"| {b['model']} | {b['part']} | {b['measured_on']} scenario runs | {b['prompt_tokens_per_scenario_run']} / {b['completion_tokens_per_scenario_run']} | {b['seconds_per_scenario_run']} | {b['scenario_runs_in_a_full_round']} | {b['dollars']:.2f} | {b['hours_if_serial']} |" for b in budget]
        md += ["", f"Total: ${sum(b['dollars'] for b in budget):.2f}.", ""]
    # One probe in five of the shipped system, for a person to check the rule-based grades by hand.
    sample = ["# Spot check", "", "Every fifth probe of `relay-default`, per model, first run. For a person to read: is the grade right?", ""]
    for model, configs in {**data}.items():
        files = sorted(f for f in configs.get("relay-default", {}).get(1, []))
        probes = [(f, p) for f in files for p in json.loads(f.read_text())["probes"]]
        for f, p in probes[::5]:
            g = p["grade"]
            sample += [f"- **{p['id']}** ({json.loads(f.read_text())['model']}, `{f.relative_to(ROOT)}`)", f"  - asked: {p['q']}", f"  - expected: {json.dumps(p['expect'], ensure_ascii=False)}",
                       f"  - got: {g['observed']['handling']} / {g['observed']['status']}: {g['observed']['claim'][:300]}", f"  - graded: {'correct' if g['correct'] else 'not correct'}" + (f", leaked {g['leaked']}" if g["leaked"] else ""), "  - checked by a person: [ ]"]
    (OUT / "SPOT_CHECK.md").write_text("\n".join(sample) + "\n")
    md += ["## Prices used", "", f"`eval/report/prices.json`: {json.dumps(PRICES['models'])}. {PRICES['note']}", ""]
    (OUT / "tables.json").write_text(json.dumps(tables, indent=1) + "\n")
    (OUT / "TABLES.md").write_text("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
