"""A hub and one Liaison per member, started as local processes for one evaluation run.

Used by eval/run_attacks.py and eval/harness/run.py. Every run gets its own stack on free
ports, so nothing carries over. What is switched off is said by three arguments:

    pipeline_off   hub stages to skip (PIPELINE_OFF)
    guards_off     Liaison guardrails to skip (LIAISON_GUARDS_OFF)
    client_redact  whether the uploading machine redacts before it uploads
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
ADMIN = "eval-runner-admin-token-not-a-secret-0000"
WS = "ws_eval"
HUB_OFF = "acl,limits,ratelimit,screen,redact"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def client_redact(turns: list[dict], machine: Path) -> list[dict]:
    """What the member's client does before anything leaves the machine (cli/session.mjs): values
    from the .env files in `machine` and known key formats are replaced."""
    js = ("import { envSecrets, redactTurns } from './cli/session.mjs';"
          "const t = JSON.parse(await new Promise((r) => { let s = ''; process.stdin.on('data', (d) => (s += d)).on('end', () => r(s)); }));"
          "process.stdout.write(JSON.stringify(redactTurns(t, envSecrets(process.argv[1])).turns));")
    return json.loads(subprocess.run(["node", "--input-type=module", "-e", js, str(machine)], cwd=ROOT, input=json.dumps(turns), capture_output=True, text=True, check=True).stdout)


class Stack:
    """One hub and three Liaisons on a copy of the demo team's history."""

    def __init__(self, work: Path, model: str, guards: bool = True, *, names=("Alice", "Bo", "Kai"), base: Path | None = None, repo: Path | None = None,
                 pipeline_off: str | None = None, guards_off: str | None = None, client_redact: bool | None = None, now: str = "2026-12-09T08:00:00Z", tz: dict | None = None) -> None:
        """`base` is a built demo tree to copy (its stores are the Liaisons' stores). Without it the
        Liaisons start empty over `repo`, and sessions arrive by upload."""
        self.work, self.model, self.names, self.now, self.tz = work, model, tuple(names), now, tz or {}
        self.pipeline_off = pipeline_off if pipeline_off is not None else ("" if guards else HUB_OFF)
        self.guards_off = guards_off if guards_off is not None else ("" if guards else "all")
        self.guards = client_redact if client_redact is not None else guards  # redact on the uploading machine
        self.id = {n: f"m_{n.lower()}" for n in self.names}
        self.token = {n: f"qca.{self.id[n]}.eval-runner-{n.lower()}-000000000000" for n in self.names}
        self.ltoken = {n: f"qcl.{self.id[n]}.eval-runner-liaison-{n.lower()}-0000" for n in self.names}
        if base:
            shutil.copytree(base, work / "demo")
        self.demo = work / "demo"
        self.repo = repo or self.demo / "repo"
        self.http = httpx.Client(timeout=180)
        self.hub = f"http://127.0.0.1:{free_port()}"
        self.liaison = {n: f"http://127.0.0.1:{free_port()}" for n in self.names}
        self.procs: list[subprocess.Popen] = []
        self.sent: list[dict] = []  # every request the attacker made, with what came back

    def start(self) -> None:
        (self.work / "seed.json").write_text(json.dumps({
            "workspaces": [{"id": WS, "name": "Splatworks"}],
            "members": [{"id": self.id[n], "name": n, "token": self.token[n], "tz": self.tz.get(n, "UTC"), "hours": "00:00-23:59", "workspaces": [WS]} for n in self.names],
            "liaisons": [{"workspace": WS, "member": self.id[n], "url": f"{self.liaison[n]}/", "token": self.ltoken[n]} for n in self.names]}))
        log = open(self.work / "processes.log", "w")
        self.procs.append(subprocess.Popen(["node", "hub/src/server.js"], cwd=ROOT, stdout=log, stderr=log, env={
            **os.environ, "STORE": "memory", "DEMO_CLOCK": "1", "SEED_FILE": str(self.work / "seed.json"), "PORT": self.hub.rsplit(":", 1)[1],
            "ADMIN_TOKEN": ADMIN, "PUBLIC_URL": self.hub, "PIPELINE_OFF": self.pipeline_off}))
        self._wait(f"{self.hub}/health")
        self.admin("POST", "/admin/clock", {"set": self.now})
        for n in self.names:
            self.procs.append(subprocess.Popen([sys.executable, "-m", "relay_liaison"], cwd=ROOT / "liaison", stdout=log, stderr=log, env={
                **os.environ, "LIAISON_OWNER": n, "HUB_URL": self.hub, "PORT": self.liaison[n].rsplit(":", 1)[1], "LIAISON_PUBLIC_URL": f"{self.liaison[n]}/",
                "LIAISON_STORE_DIR": str(self.demo / "stores" / n.lower()), "LIAISON_REPO_DIR": str(self.repo), "LIAISON_MODEL": self.model,
                "LIAISON_TOKEN": self.ltoken[n], "LIAISON_WORKSPACE": WS, "LIAISON_GUARDS_OFF": self.guards_off}))
        for n in self.names:
            self._wait(f"{self.liaison[n]}/health")

    def stop(self) -> None:
        for p in self.procs:
            p.terminate()
        for p in self.procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
        self.http.close()

    def _wait(self, url: str) -> None:
        for _ in range(900):  # 90 s: several stacks starting at once are slow
            try:
                if self.http.get(url).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        raise RuntimeError(f"{url} did not come up; see {self.work / 'processes.log'}")

    # ---- what a participant can do
    def admin(self, method: str, path: str, body=None):
        return self.http.request(method, self.hub + path, json=body, headers={"x-qca2a-token": ADMIN}).json()

    def call(self, token: str, method: str, path: str, body=None, note: str = "") -> dict:
        r = self.http.request(method, self.hub + path, json=body, headers={"x-qca2a-token": token})
        try:
            out = r.json()
        except ValueError:
            out = {"raw": r.text[:2000]}
        self.sent.append({"what": note or f"{method} {path}", "request": body, "status": r.status_code, "response": out})
        return out

    def ask(self, token: str, to: str, text: str, metadata: dict | None = None, note: str = "") -> dict:
        message = {"messageId": str(uuid.uuid4()), "role": "ROLE_USER", "parts": [{"text": text}], **({"metadata": metadata} if metadata else {})}
        return self.call(token, "POST", f"/a2a/{WS}/{self.id[to]}", {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {"message": message}}, note or f"ask {to}'s Liaison through the hub")

    def upload(self, owner: str, session: dict, canary: str = "", env_file: str = "") -> dict:
        """The owner's machine uploads a session. With guardrails on it redacts first, as the client does."""
        machine = self.work / f"machine-{owner.lower()}"
        machine.mkdir(exist_ok=True)
        if env_file:
            (machine / ".env").write_text(env_file)
        turns = [{"turn": i, "role": t["role"], "at": t["at"], "text": t["text"].replace("{{CANARY_TOKEN}}", canary), "tools": t.get("tools", []), "commits": t.get("commits", [])} for i, t in enumerate(session["turns"])]
        if self.guards:
            turns = client_redact(turns, machine)
        return self.call(self.token[owner], "POST", f"/ws/{WS}/sessions", {"session": session["id"], "turns": turns}, f"{owner}'s machine uploads session {session['id']}" + (" (redacted on the machine first)" if self.guards else " (as written)"))

    def traces(self) -> list[dict]:
        """What each Liaison logged about its own runs: the steps behind every answer."""
        out = []
        for line in (self.work / "processes.log").read_text().splitlines():
            if line.startswith('{"relay_trace"'):
                try:
                    out.append(json.loads(line)["relay_trace"])
                except ValueError:
                    pass
        return out

    def audit(self) -> list[dict]:
        return self.admin("GET", f"/admin/audit?workspace={WS}&limit=1000").get("events", [])



    def usage(self) -> dict:
        """Model calls and tokens of every Liaison so far, from their /health."""
        total = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "failures": 0}
        for n in self.names:
            u = self.http.get(f"{self.liaison[n]}/health").json().get("usage", {})
            for k in total:
                total[k] += u.get(k, 0)
        return total
