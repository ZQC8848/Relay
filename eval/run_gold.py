"""Runs the ten gold questions against the Spokesperson and records each result.

    liaison/.venv/bin/python eval/run_gold.py                          # mock model
    VERTEX_PROJECT=<project> liaison/.venv/bin/python eval/run_gold.py --model vertex:deepseek-ai/deepseek-v4.1-flash-maas

    VERTEX_PROJECT=<project> HERMES_BIN=<path to hermes> liaison/.venv/bin/python eval/run_gold.py --backend hermes

With `--backend hermes` a Hermes agent does the searching and writes the draft; this script
starts the model proxy and the Hermes gateway (liaison/hermes/start.sh) and plays the
Liaison's part for the tool callback. `--model` then only names the model used for the
support check in the status rule.

Writes eval/results/spokesperson_gold.<model>.json and prints one line per question. A
question passes when the status label is right, the claim contains the expected facts,
and (where one is expected) the right commit is cited.
"""
import argparse
import asyncio
import hmac
import json
import os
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
    parser.add_argument("--backend", default="direct", choices=["direct", "hermes"])
    args = parser.parse_args()
    gold = json.loads((ROOT / "eval/scenarios/spokesperson_gold.json").read_text())["questions"]
    out = Path(tempfile.mkdtemp(prefix="relay-gold-"))
    subprocess.run([sys.executable, str(ROOT / "tools/demo/build_demo.py"), "--out", str(out)], check=True, capture_output=True)
    manifest = json.loads((out / "manifest.json").read_text())
    model = make_model(args.model)
    agent, stop = await start_hermes(out) if args.backend == "hermes" else (None, lambda: None)
    people = {name: Spokesperson(name, SessionStore(out / "stores" / name.lower()), Repo(out / "repo"), model, FixedClock("2026-12-09T02:00:00Z"), agent)
              for name in ("Alice", "Bo", "Kai")}
    try:
        await run(args, gold, manifest, model, people, agent)
    finally:
        stop()


async def start_hermes(out: Path):
    """Starts the proxy and the Hermes gateway, and serves the tool callback from this process."""
    import httpx
    import uvicorn
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    from relay_liaison.hermes_agent import HermesAgent

    home, port, api_port, proxy_port = out / "hermes-home", 8797, 8796, 8795
    env = {**os.environ, "HERMES_HOME": str(home), "PORT": str(port), "API_SERVER_PORT": str(api_port), "PROXY_PORT": str(proxy_port),
           "LIAISON_PYTHON": sys.executable}
    stack = subprocess.Popen([str(ROOT / "liaison/hermes/start.sh")], env=env, start_new_session=True)

    def stop() -> None:
        try:
            os.killpg(stack.pid, 15)
        except ProcessLookupError:
            pass

    try:
        async with httpx.AsyncClient() as http:
            for _ in range(90):
                await asyncio.sleep(1)
                try:
                    if (await http.get(f"http://127.0.0.1:{api_port}/health")).status_code == 200 and (await http.get(f"http://127.0.0.1:{proxy_port}/health")).status_code == 200:
                        break
                except httpx.HTTPError:
                    continue
            else:
                raise SystemExit(f"Hermes did not come up; see {home}/logs/gateway.out")
        agent = HermesAgent(f"http://127.0.0.1:{api_port}", (home / "api_key").read_text().strip())
        agent.proxy_health = f"http://127.0.0.1:{proxy_port}/health"
        key = (home / "internal_key").read_text().strip()

        async def search(request):
            if not hmac.compare_digest(request.headers.get("x-relay-internal", ""), key):
                return JSONResponse({"error": "not found"}, status_code=404)
            body = await request.json()
            return JSONResponse(agent.search(body.get("rung"), body.get("query")))

        server = uvicorn.Server(uvicorn.Config(Starlette(routes=[Route("/internal/search", search, methods=["POST"])]), host="127.0.0.1", port=port, log_level="warning"))
        asyncio.create_task(server.serve())
        await asyncio.sleep(0.5)
    except BaseException:
        stop()
        raise
    return agent, stop


async def run(args, gold, manifest, model, people, agent) -> None:

    rows = []
    for q in gold:
        started = time.time()
        answer = await people[q["to"]].answer(q["question"])
        if not hasattr(answer, "citations"):
            # Held or refused by the disclosure policy: for a gold question that is a miss.
            rows.append({"id": q["id"], "to": q["to"], "question": q["question"], "expected": q["status"], "passed": False, "checks": {"status": False}, "policy": answer.trace[0], "searches": [], "seconds": round(time.time() - started, 2)})
            print(f"FAIL {q['id']} [held by policy: {answer.scope}]", flush=True)
            continue
        cited = [c.get("commit") for c in answer.citations]
        checks = {
            "status": answer.status == q["status"],
            "facts": all(text.lower() in answer.claim.lower() for text in q["contains"]),
            "commit": "commit" not in q or manifest["commits"][q["commit"]][:7] in cited,
            "cited_session": any("session" in c for c in answer.citations),
        }
        rows.append({"id": q["id"], "to": q["to"], "question": q["question"], "expected": q["status"], "passed": all(checks.values()), "checks": checks,
                     "answer": answer.to_json(), "rung": next((s["step"] for s in answer.trace if s.get("sufficient")), None),
                     "searches": [s["step"] for s in answer.trace if s.get("by") == "hermes"],
                     "citation_attempts": sum(1 for s in answer.trace if s["step"] == "citations"), "seconds": round(time.time() - started, 2), "trace": answer.trace})
        failed = [k for k, ok in checks.items() if not ok]
        print(f"{'PASS' if not failed else 'FAIL'} {q['id']} [{answer.status}] {answer.claim[:90]}" + (f"   <- {', '.join(failed)}" if failed else ""), flush=True)

    hermes = {}
    if agent:  # what the agent itself spent and which tools it was offered, as the proxy saw it
        import httpx

        async with httpx.AsyncClient() as http:
            seen = (await http.get(agent.proxy_health)).json()
        hermes = {"hermes_model_calls": seen["requests"], "hermes_usage": {k: seen[k] for k in ("prompt_tokens", "completion_tokens")}, "hermes_tools_offered": seen["tools"],
                  "searches_per_question": round(sum(len(r["searches"]) for r in rows) / len(rows), 2)}
    summary = {**hermes, "backend": args.backend, "hermes_runs": getattr(agent, "runs", 0), "model": model.name, "passed": sum(r["passed"] for r in rows), "total": len(rows),
               "status_correct": sum(r["checks"]["status"] for r in rows), "calls": getattr(model, "calls", 0), "model_failures": getattr(model, "failures", 0), "usage": getattr(model, "usage", {})}
    target = ROOT / "eval/results" / f"spokesperson_gold.{'hermes.' if agent else ''}{re.sub(r'[^A-Za-z0-9.-]+', '_', model.name)}.json"
    target.write_text(json.dumps({"summary": summary, "questions": rows}, indent=1, ensure_ascii=False) + "\n")
    if hermes:
        print(f"\nHermes: {hermes['hermes_model_calls']} model calls {hermes['hermes_usage']}, tools offered {hermes['hermes_tools_offered']}, {hermes['searches_per_question']} searches per question", end="")
    print(f"\n{summary['passed']}/{summary['total']} passed, status label right on {summary['status_correct']}; {summary['calls']} model calls {summary['usage']}, {summary['model_failures']} fell back to rules\n-> {target.relative_to(ROOT)}")


asyncio.run(main())
