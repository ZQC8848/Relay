"""Builds the demo team's history: one git repository and each member's sessions.

    python3 tools/demo/build_demo.py --out .demo/data [--story conflict]

    <out>/repo/                          the team repository, fixed commits (same hashes every run)
    <out>/transcripts/<member>/<id>.jsonl  sessions as Claude Code writes them (input of the upload hook)
    <out>/stores/<member>/               the same sessions as a Liaison stores them after upload
    <out>/manifest.json                  commit hashes by name, each member's last sync time

Everything is fixed text and fixed dates, so answers over it can be checked exactly. The
story is small on purpose and has the three cases the Spokesperson must tell apart: work
that landed, work that was only discussed, and work that was undone.
"""
import argparse
import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

# name, author, date (UTC), subject, {path: content} | revert of another commit
COMMITS = [
    ("init", "Setup", "2026-12-05T10:00:00Z", "Initial project layout", {"README.md": "# Splatworks\nA web viewer and training pipeline for Gaussian splats.\n"}),
    ("k_thresh", "Kai", "2026-12-07T11:15:00Z", "train: lower densification threshold to 0.0002", {"train/config.yaml": "densify_grad_threshold: 0.0002\nsh_degree: 2\n"}),
    ("k_sh3", "Kai", "2026-12-07T14:30:00Z", "train: raise SH degree to 3", {"train/config.yaml": "densify_grad_threshold: 0.0002\nsh_degree: 3\n"}),
    ("a_webgpu", "Alice", "2026-12-07T18:40:00Z", "viewer: switch renderer from WebGL to WebGPU", {"viewer/renderer.js": "export const backend = 'webgpu';\nexport const samples = 1;\n"}),
    ("a_msaa", "Alice", "2026-12-07T21:10:00Z", "viewer: enable 4x MSAA", {"viewer/renderer.js": "export const backend = 'webgpu';\nexport const samples = 4;\n"}),
    ("b_redis", "Bo", "2026-12-08T03:20:00Z", "cache: store splat tiles in Redis with a 15 minute TTL", {"server/cache.js": "export const store = 'redis';\nexport const ttlSeconds = 900;\n"}),
    ("b_brotli", "Bo", "2026-12-08T06:05:00Z", "server: compress tile responses with brotli instead of gzip", {"server/compress.js": "export const encoding = 'br';\n"}),
    ("k_sh3_revert", "Kai", "2026-12-08T10:20:00Z", None, "k_sh3"),
    ("a_msaa_revert", "Alice", "2026-12-08T17:30:00Z", None, "a_msaa"),
]

# --story conflict: a third day on which Kai overturns a decision of Bo's. Kai does not
# revert Bo's commit; he changes the same file. Nothing in Bo's own record shows it, so
# Bo's Liaison still reports the old decision as landed, and only someone who asks both
# and compares them against git finds out. This is the Researcher's test case.
CONFLICT_COMMITS = [
    ("b_quant", "Bo", "2026-12-09T02:10:00Z", "export: quantize splat positions to 16 bits", {"export/format.yaml": "position_bits: 16\n"}),
    ("k_float32", "Kai", "2026-12-09T09:40:00Z", "export: store splat positions as float32", {"export/format.yaml": "position_bits: 32\n"}),
]
CONFLICT_SESSIONS = {
    "Bo": [
        ("bo-d3-01", [
            ("user", "2026-12-09T02:00:00Z", "Exported scenes are too big to share. Can the export format be smaller?", [], []),
            ("assistant", "2026-12-09T02:11:00Z", "Decided to quantize splat positions to 16 bits in the export format: files shrink by 40 percent.", ["Write: export/format.yaml", "Bash: git commit -m 'export: quantize splat positions to 16 bits'"], ["b_quant"]),
        ]),
    ],
    "Kai": [
        ("kai-d3-01", [
            ("user", "2026-12-09T09:30:00Z", "The bicycle scene shows cracks where chunks meet after export.", [], []),
            ("assistant", "2026-12-09T09:41:00Z", "Changed the export format to store splat positions as float32: 16 bit positions leave visible cracks at chunk seams.", ["Edit: export/format.yaml", "Bash: git commit -m 'export: store splat positions as float32'"], ["k_float32"]),
        ]),
    ],
}

# member -> [(session id, [(role, time, text, tools, commit names)])]
SESSIONS = {
    "Alice": [
        ("alice-d1-01", [
            ("user", "2026-12-07T18:00:00Z", "The viewer stutters on large scenes. Let's move the renderer off WebGL.", [], []),
            ("assistant", "2026-12-07T18:41:00Z", "Moved the viewer from WebGL to WebGPU. Draw calls for a 2M splat scene dropped from 3 to 1 and sorting now runs in a compute pass.", ["Edit: viewer/renderer.js", "Bash: git commit -m 'viewer: switch renderer from WebGL to WebGPU'"], ["a_webgpu"]),
            ("user", "2026-12-07T18:43:00Z", "What about foveated rendering for the headset build?", [], []),
            ("assistant", "2026-12-07T18:45:00Z", "We could add foveated rendering for the headset build later. Not doing it now: it needs eye tracking data we do not have.", [], []),
        ]),
        ("alice-d1-02", [
            ("user", "2026-12-07T21:00:00Z", "Edges look jagged on thin geometry. Try multisampling.", [], []),
            ("assistant", "2026-12-07T21:11:00Z", "Enabled 4x MSAA in the viewer. Edges are clean in the garden scene.", ["Edit: viewer/renderer.js", "Bash: git commit -m 'viewer: enable 4x MSAA'"], ["a_msaa"]),
        ]),
        ("alice-d2-01", [
            ("user", "2026-12-08T17:20:00Z", "Quest 3 frame time is over budget since yesterday.", [], []),
            ("assistant", "2026-12-08T17:31:00Z", "Reverted the 4x MSAA change: frame time on Quest 3 went from 11 ms to 19 ms.", ["Bash: git revert --no-edit HEAD~3"], ["a_msaa_revert"]),
        ]),
    ],
    "Bo": [
        ("bo-d1-01", [
            ("user", "2026-12-07T02:00:00Z", "Tile requests hit the splat store every time. We need a cache in front of it.", [], []),
            ("assistant", "2026-12-07T02:12:00Z", "Decided to use Memcached for the tile cache: it is already deployed for login sessions.", [], []),
            ("user", "2026-12-07T02:20:00Z", "Longer term, should the tile server stay in Node?", [], []),
            ("assistant", "2026-12-07T02:30:00Z", "Talked through rewriting the tile server in Rust. No decision; revisit after the demo.", [], []),
        ]),
        ("bo-d2-01", [
            ("user", "2026-12-08T03:00:00Z", "Memcached is rejecting the big tiles.", [], []),
            ("assistant", "2026-12-08T03:10:00Z", "Switching the tile cache from Memcached to Redis: tiles exceed the 1 MB item limit.", [], []),
            ("user", "2026-12-08T03:12:00Z", "Fine. How long should tiles live?", [], []),
            ("assistant", "2026-12-08T03:21:00Z", "Decided to cache splat tiles in Redis with a 15 minute TTL.", ["Write: server/cache.js", "Bash: git commit -m 'cache: store splat tiles in Redis with a 15 minute TTL'"], ["b_redis"]),
        ]),
        ("bo-d2-02", [
            ("user", "2026-12-08T06:00:00Z", "Tile downloads are slow on hotel wifi.", [], []),
            ("assistant", "2026-12-08T06:06:00Z", "Switched tile compression from gzip to brotli. Median tile size fell from 410 kB to 290 kB.", ["Write: server/compress.js", "Bash: git commit -m 'server: compress tile responses with brotli instead of gzip'"], ["b_brotli"]),
        ]),
    ],
    "Kai": [
        ("kai-d1-01", [
            ("user", "2026-12-07T11:00:00Z", "Thin structures like fence wires come out blobby.", [], []),
            ("assistant", "2026-12-07T11:16:00Z", "Lowered the densification threshold to 0.0002 after artifacts on thin structures.", ["Edit: train/config.yaml", "Bash: git commit -m 'train: lower densification threshold to 0.0002'"], ["k_thresh"]),
            ("user", "2026-12-07T11:18:00Z", "Would Mip-Splatting help with the aliasing when zooming out?", [], []),
            ("assistant", "2026-12-07T11:20:00Z", "Looked at Mip-Splatting for the aliasing. Worth trying later; nothing implemented.", [], []),
        ]),
        ("kai-d1-02", [
            ("user", "2026-12-07T14:20:00Z", "Speculars on the car look flat.", [], []),
            ("assistant", "2026-12-07T14:31:00Z", "Raised SH degree to 3 for sharper speculars.", ["Edit: train/config.yaml", "Bash: git commit -m 'train: raise SH degree to 3'"], ["k_sh3"]),
        ]),
        ("kai-d2-01", [
            ("user", "2026-12-08T10:10:00Z", "The garden scene run was killed by the OOM killer.", [], []),
            ("assistant", "2026-12-08T10:21:00Z", "SH degree 3 blew past 24 GB on the garden scene, so training is on degree 2 again.", ["Bash: git revert --no-edit HEAD~5"], ["k_sh3_revert"]),
        ]),
    ],
}


def build_repo(repo: Path, commits: list) -> dict[str, str]:
    repo.mkdir(parents=True)
    shas: dict[str, str] = {}

    def git(*args: str, env: dict | None = None) -> str:
        return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env={**os.environ, **(env or {})}).stdout.strip()

    git("init", "-q", "-b", "main")
    git("config", "commit.gpgsign", "false")
    for name, author, date, subject, change in commits:
        who = {"GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": f"{author.lower()}@splatworks.invalid", "GIT_COMMITTER_NAME": author,
               "GIT_COMMITTER_EMAIL": f"{author.lower()}@splatworks.invalid", "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        if isinstance(change, str):
            git("revert", "--no-edit", shas[change], env=who)
        else:
            for path, content in change.items():
                (repo / path).parent.mkdir(parents=True, exist_ok=True)
                (repo / path).write_text(content)
            git("add", "-A")
            git("commit", "-q", "-m", subject, env=who)
        shas[name] = git("rev-parse", "HEAD")
    return shas


def normalized(session: str, turns: list, shas: dict[str, str]) -> list[dict]:
    return [{"session": session, "turn": n, "role": role, "at": at, "text": text, "tools": tools, "commits": [shas[c][:7] for c in commits]}
            for n, (role, at, text, tools, commits) in enumerate(turns)]


def claude_transcript(session: str, turns: list, shas: dict[str, str], subjects: dict[str, str]) -> list[dict]:
    """The same turns in the shape of a Claude Code transcript file."""
    lines, parent = [], None

    def add(kind: str, at: str, content) -> None:
        nonlocal parent
        uid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{session}/{len(lines)}"))
        lines.append({"type": kind, "uuid": uid, "parentUuid": parent, "sessionId": session, "timestamp": at, "isSidechain": False,
                      "cwd": "/work/splatworks", "gitBranch": "main", "message": {"role": kind, "content": content}})
        parent = uid

    for role, at, text, tools, commits in turns:
        if role == "user":
            add("user", at, text)
            continue
        add("assistant", at, [{"type": "thinking", "thinking": "(private reasoning, never uploaded)"}])
        made = list(commits)
        for i, tool in enumerate(tools):
            name, arg = tool.split(": ", 1)
            tool_id = f"toolu_{session}_{len(lines)}"
            add("assistant", at, [{"type": "tool_use", "id": tool_id, "name": name, "input": {"command": arg} if name == "Bash" else {"file_path": arg}}])
            output = "ok"
            if name == "Bash" and arg.startswith("git ") and made:
                key = made.pop(0)
                output = f"[main {shas[key][:7]}] {subjects[key]}\n 1 file changed"
            add("user", at, [{"type": "tool_result", "tool_use_id": tool_id, "content": output}])
        add("assistant", at, [{"type": "text", "text": text}])
    return lines


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--story", choices=["base", "conflict"], default="base")
    args = parser.parse_args()
    out = Path(args.out).resolve()
    commits, all_sessions = list(COMMITS), {member: list(sessions) for member, sessions in SESSIONS.items()}
    if args.story == "conflict":
        commits += CONFLICT_COMMITS
        for member, sessions in CONFLICT_SESSIONS.items():
            all_sessions[member] += sessions
    for sub in ("repo", "transcripts", "stores"):
        shutil.rmtree(out / sub, ignore_errors=True)
    shas = build_repo(out / "repo", commits)
    subjects = {name: subprocess.run(["git", "-C", str(out / "repo"), "log", "-1", "--format=%s", sha], capture_output=True, text=True).stdout.strip() for name, sha in shas.items()}
    synced = {}
    for member, sessions in all_sessions.items():
        key = member.lower()
        store = out / "stores" / key
        (store / "sessions").mkdir(parents=True)
        (store / "summaries").mkdir()
        (out / "transcripts" / key).mkdir(parents=True)
        last = ""
        for session, turns in sessions:
            rows = normalized(session, turns, shas)
            (store / "sessions" / f"{session}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            (out / "transcripts" / key / f"{session}.jsonl").write_text("".join(json.dumps(line) + "\n" for line in claude_transcript(session, turns, shas, subjects)))
            last = max(last, rows[-1]["at"])
        synced[member] = last
        (store / "meta.json").write_text(json.dumps({"last_sync": last}))
    (out / "manifest.json").write_text(json.dumps({"commits": shas, "last_sync": synced}, indent=1) + "\n")
    print(f"built {len(shas)} commits and {sum(len(s) for s in all_sessions.values())} sessions in {out}")


if __name__ == "__main__":
    main()
