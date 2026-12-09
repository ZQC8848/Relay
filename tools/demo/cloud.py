"""The demo team on Google Cloud: put it at the recording's starting point, and say what state it is in.

    python3 tools/demo/cloud.py reset [--build] [--model vertex:...] [--story base|conflict]
    python3 tools/demo/cloud.py digest
    python3 tools/demo/cloud.py check          the minimal scenario (after --story conflict: the
                                               research scenario) against the cloud

`reset` leaves nothing over from an earlier run that a question could reach:

  1. builds the demo history (tools/demo/build_demo.py) and uploads the team repository as a
     git bundle, which every Liaison clones when it starts;
  2. creates a new workspace and three new members (Alice, Bo, Kai) with their time zones;
  3. registers the three Liaisons with a new hub credential each, kept in Secret Manager;
  4. deletes each Liaison's stored snapshot and redeploys it, so it starts empty;
  5. uploads each member's sessions through the hub, as their machine would, with the hub
     clock at the moment that member last synced;
  6. sets the hub clock to the scenario's first moment.

Earlier workspaces stay in the database, unreachable from the new one. The members' own
credentials are written to ~/.config/qca2a/demo-cloud.json (mode 600), never printed.
`digest` prints what a second reset must reproduce: members, each Liaison's stored files
(hashed), and the audit log by kind of event.
"""
import argparse
import hashlib
import io
import json
import os
import subprocess
import tarfile
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOME = Path(os.environ.get("QCA2A_HOME", Path.home() / ".config/qca2a"))
STATE = HOME / "demo-cloud.json"
PROJECT = os.environ.get("QCA2A_PROJECT", "qc-async-a2a-platform")
REGION = os.environ.get("QCA2A_REGION", "us-west1")
BUCKET = f"{PROJECT}-liaison-state"
# 10:00 in Los Angeles, 02:00 in Shanghai, 19:00 in Berlin, on the day after the story's last commit.
START = {"base": "2026-12-08T18:00:00Z", "conflict": "2026-12-09T18:00:00Z"}
HOMES = Path(os.environ.get("RELAY_DEMO_HOME", Path.home() / "relay-demo"))
SEED = json.loads((ROOT / "tools/demo/seed.json").read_text())


def sh(*args: str, stdin: str | None = None, env: dict | None = None, quiet: bool = True) -> str:
    done = subprocess.run(args, input=stdin, capture_output=quiet, text=True, env={**os.environ, **(env or {})})
    if done.returncode:
        raise SystemExit(f"{' '.join(args[:4])} ... failed: {(done.stderr or '')[-400:]}")
    return (done.stdout or "").strip()


def admin_token() -> str:
    for line in (HOME / "admin.env").read_text().splitlines():
        if "QCA2A_ADMIN_TOKEN=" in line:
            return line.split("=", 1)[1].strip()
    raise SystemExit("no admin token in ~/.config/qca2a/admin.env (deploy/setup-gcp.sh writes it)")


def http(method: str, url: str, token: str = "", body=None, headers: dict | None = None, data: bytes | None = None, timeout: int = 120):
    payload = data if data is not None else json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=payload, method=method, headers={**({"content-type": "application/json"} if body is not None else {}), **({"x-qca2a-token": token} if token else {}), **(headers or {})})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw[:1] in (b"{", b"[") else raw)
        except urllib.error.HTTPError as e:
            raw = e.read()
            if e.code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(5 * (attempt + 1))  # a service that is starting, or one request too many
                continue
            return e.code, (json.loads(raw) if raw[:1] == b"{" else raw)
    raise AssertionError


def gcs(method: str, path: str, data: bytes | None = None, upload: bool = False):
    auth = {"authorization": f"Bearer {sh('gcloud', 'auth', 'print-access-token')}"}
    base = "https://storage.googleapis.com/upload/storage/v1" if upload else "https://storage.googleapis.com/storage/v1"
    return http(method, f"{base}/b/{BUCKET}/{path}", headers={**auth, **({"content-type": "application/octet-stream"} if data is not None else {})}, data=data)


def service_url(name: str) -> str:
    return sh("gcloud", "run", "services", "describe", name, f"--project={PROJECT}", f"--region={REGION}", "--format=value(status.url)")


def reset(args) -> None:
    hub, admin = service_url("hub"), admin_token()
    status, health = http("GET", f"{hub}/health")
    if status != 200:
        raise SystemExit(f"the hub is not answering: {status}")
    print("1  demo history and the team repository")
    sh("python3", "tools/demo/build_demo.py", "--out", ".demo/data", "--story", args.story)
    bundle = ROOT / ".demo/data/team.bundle"
    sh("git", "-C", str(ROOT / ".demo/data/repo"), "bundle", "create", str(bundle), "--all")
    status, _ = gcs("POST", "o?uploadType=media&name=" + urllib.parse.quote("repo/team.bundle", safe=""), data=bundle.read_bytes(), upload=True)
    assert status == 200, status

    print("2  a new workspace and its three members")
    _, ws = http("POST", f"{hub}/admin/workspaces", admin, {"name": SEED["workspaces"][0]["name"]})
    _, inv = http("POST", f"{hub}/admin/invites", admin, {"workspace": ws["id"], "uses": 3, "days": 1})
    members = {}
    for m in SEED["members"]:
        status, joined = http("POST", f"{hub}/join", body={"invite": inv["invite"], "name": m["name"], "tz": m["tz"], "hours": m["hours"]})
        assert status == 200, joined
        members[m["name"]] = {"id": joined["member"]["id"], "token": joined["token"]}

    print("3  the Liaisons' hub credentials, into Secret Manager")
    suffix = hub.split("//hub-", 1)[1]  # Cloud Run names services <name>-<project hash>-<region>.a.run.app
    for name, m in members.items():
        low = name.lower()
        status, reg = http("POST", f"{hub}/admin/liaisons", admin, {"workspace": ws["id"], "member": m["id"], "url": f"https://liaison-{low}-{suffix}/", "rotate": True})
        assert status == 200 and reg.get("token"), reg
        secret = f"liaison-token-{low}"
        if subprocess.run(["gcloud", "secrets", "describe", secret, f"--project={PROJECT}"], capture_output=True).returncode:
            sh("gcloud", "secrets", "create", secret, f"--project={PROJECT}", "--replication-policy=user-managed", f"--locations={REGION}")
        sh("gcloud", "secrets", "versions", "add", secret, f"--project={PROJECT}", "--data-file=-", stdin=reg["token"])

    # Where each member is asked for approval. The channel ids are the presenter's own and
    # stay outside the repository; a member without a channel is asked on the command line.
    channels = json.loads((HOME / "discord-channels.json").read_text()) if (HOME / "discord-channels.json").exists() else {}
    for name, channel in channels.items():
        if name in members:
            status, out = http("POST", f"{hub}/admin/discord", admin, {"workspace": ws["id"], "member": members[name]["id"], "channelId": channel})
            assert status == 200, (name, status)
    print(f"   Discord channels linked: {sorted(n for n in channels if n in members) or 'none'}")

    print("4  empty Liaisons: snapshots deleted, services redeployed")
    for name in members:
        gcs("DELETE", "o/" + urllib.parse.quote(f"liaisons/{name.lower()}/store.tar.gz", safe=""))
    tag = ""
    if not args.build:
        image = subprocess.run(["gcloud", "run", "services", "describe", "liaison-bo", f"--project={PROJECT}", f"--region={REGION}", "--format=value(spec.template.spec.containers[0].image)"], capture_output=True, text=True).stdout.strip()
        tag = image.rsplit(":", 1)[1] if ":" in image else ""
    sh("deploy/deploy-liaison.sh", *members, env={"QCA2A_WORKSPACE": ws["id"], "LIAISON_MODEL": args.model, **({"LIAISON_IMAGE_TAG": tag} if tag else {})}, quiet=False)

    print("5  each member's sessions, uploaded through the hub at the time they last synced")
    last_sync = json.loads((ROOT / ".demo/data/manifest.json").read_text())["last_sync"]
    for name in sorted(members, key=lambda n: last_sync[n]):
        http("POST", f"{hub}/admin/clock", admin, {"set": last_sync[name]})
        stored = 0
        for path in sorted((ROOT / f".demo/data/stores/{name.lower()}/sessions").glob("*.jsonl")):
            turns = [json.loads(line) for line in path.read_text().splitlines()]
            # A service deployed a moment ago refuses its first callers until its access policy has spread.
            for _ in range(12):
                status, out = http("POST", f"{hub}/ws/{ws['id']}/sessions", members[name]["token"], {"session": path.stem, "turns": turns}, timeout=180)
                if status != 503:
                    break
                time.sleep(15)
            assert status == 200, (name, path.name, status, out)
            stored += out.get("stored", 0)
        print(f"   {name}: {stored} turns")

    print("6  the hub clock at the scenario's first moment")
    # The scheduler only notes the boundaries already behind a member the first time it sees
    # them. That first look happens here, five minutes early, so that the first tick of the
    # demo acts on what has ended since (Kai's working day ends at the starting moment).
    http("POST", f"{hub}/admin/clock", admin, {"set": START[args.story].replace("T18:00", "T17:55")})
    http("POST", f"{hub}/admin/tick", admin, {}, timeout=180)
    http("POST", f"{hub}/admin/clock", admin, {"set": START[args.story]})
    HOME.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"hub": hub, "workspace": ws["id"], "members": members, "story": args.story, "model": args.model, "reset_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}, indent=1))
    STATE.chmod(0o600)
    homes(hub, ws, members)
    print(f"ready: workspace {ws['id']} on {hub}")
    digest(args)


def homes(hub: str, ws: dict, members: dict) -> None:
    """One qca2a identity per member, so one laptop can be three people:
    QCA2A_HOME=~/relay-demo/alice, working directory ~/relay-demo/alice/splatworks."""
    for name, m in members.items():
        home = HOMES / name.lower()
        (home / "splatworks").mkdir(parents=True, exist_ok=True)
        home.chmod(0o700)
        for stale in ("cache.json", "uploaded.json"):
            (home / stale).unlink(missing_ok=True)
        cred = home / "credentials.json"
        cred.write_text(json.dumps({"hubs": {hub: {"token": m["token"], "member": {"id": m["id"], "name": name}}}}, indent=1))
        cred.chmod(0o600)
        (home / "splatworks/.qca2a.json").write_text(json.dumps({"hub": hub, "workspace": ws["id"], "name": ws.get("name", "Splatworks")}, indent=1) + "\n")
    print(f"   qca2a identities in {HOMES}/<member>/ (mode 600)")


def state() -> dict:
    if not STATE.exists():
        raise SystemExit("no demo state: run `python3 tools/demo/cloud.py reset` first")
    return json.loads(STATE.read_text())


def snapshot_digest(raw: bytes) -> dict:
    """What a Liaison holds: every stored file, hashed. The hub clock runs on after it is set,
    so the moment of the last upload differs between two resets by a fraction of a second;
    it is compared to the minute."""
    files, last_sync = {}, None
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        for member in sorted(tar.getmembers(), key=lambda m: m.name):
            if not member.isfile():
                continue
            data = tar.extractfile(member).read()
            if member.name.endswith("meta.json"):
                meta = json.loads(data)
                last_sync = (meta.pop("last_sync", "") or "")[:16]
                data = json.dumps(meta, sort_keys=True).encode()
            files[member.name] = hashlib.sha256(data).hexdigest()[:12]
    return {"last_sync_minute": last_sync, "files": len(files), "sha256": hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:16]}


def digest(_args) -> None:
    s, admin = state(), admin_token()
    hub, ws = s["hub"], s["workspace"]
    first = next(iter(s["members"].values()))["token"]
    _, team = http("GET", f"{hub}/ws/{ws}/members", first)
    _, audit = http("GET", f"{hub}/admin/audit?workspace={ws}&limit=1000", admin)
    _, liaisons = http("GET", f"{hub}/ws/{ws}/liaisons", first)
    snapshots = {}
    for name in s["members"]:
        status, raw = gcs("GET", "o/" + urllib.parse.quote(f"liaisons/{name.lower()}/store.tar.gz", safe="") + "?alt=media")
        snapshots[name] = snapshot_digest(raw) if status == 200 else None
    events = Counter(f"{e.get('type') or e.get('event')}:{e.get('verdict', '')}" for e in audit.get("events", []))
    out = {"members": sorted([m["name"], m["tz"], m["hours"]] for m in team["members"]), "liaisons": sorted(l["name"] for l in liaisons["liaisons"]),
           "snapshots": snapshots, "audit": dict(sorted(events.items())), "story": s["story"]}
    out["sha256"] = hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest()[:16]
    print(json.dumps(out, indent=1))


def check(_args) -> None:
    script = "tools/demo/research_scenario.py" if state()["story"] == "conflict" else "tools/demo/minimal_scenario.py"
    sys.exit(subprocess.run([str(ROOT / "liaison/.venv/bin/python"), script], cwd=ROOT, env={**os.environ, "DEMO_STATE": str(STATE), "ADMIN_TOKEN": admin_token()}).returncode)


def main() -> None:
    os.chdir(ROOT)
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("reset")
    r.add_argument("--build", action="store_true", help="build the Liaison image again (otherwise the deployed one is reused)")
    r.add_argument("--model", default="vertex:deepseek-ai/deepseek-v4.1-flash-maas")
    r.add_argument("--story", default="base", choices=["base", "conflict"])
    sub.add_parser("digest")
    sub.add_parser("check")
    args = ap.parse_args()
    {"reset": reset, "digest": digest, "check": check}[args.cmd](args)


if __name__ == "__main__":
    main()
