"""Cuts the recorded chapters, the stills and the narration into the demo video.

    python3 tools/demo/record/assemble.py [--only 3] [--commit bfbc0ee]

Reads .demo/recording/ (chapter-N.mp4 from stage.mjs, narration-N.mp3 and .json from narrate.py,
the Discord and dashboard stills) and writes .demo/recording/out/relay-demo.mp4 with an English
caption track, plus relay-demo.srt. Nothing is sped up. Where the narration is longer than the
picture, the last frame is held. The one cut inside a chapter is in chapter 3, to the Discord
stills and back, over the wait for the click.
"""
import argparse
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REC = ROOT / ".demo/recording"
OUT = REC / "out"
WORK = REC / "work"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
SAID = [("float thirty-two", "float32"), ("A to A", "A2A")]

CODE = {
    0: "deploy/deploy.sh · deploy/deploy-liaison.sh",
    1: "hub/src/pipeline/ · liaison/relay_liaison/spokesperson.py · retrieval/ladder.py · retrieval/git_verify.py",
    2: "liaison/relay_liaison/researcher.py · research/planner.py · research/reconcile.py",
    3: "hub/src/policy.js · hub/src/tasks.js · hub/src/discord.js",
    4: "liaison/relay_liaison/state/ · hub/src/scheduler.js · liaison/relay_liaison/handoff.py · hub/src/ledger.js",
    5: "eval/run_attacks.py · liaison/relay_liaison/guards.py · eval/a5_cloud.sh",
}

PAGE = """<!doctype html><meta charset=utf-8><style>
html,body{margin:0;width:1920px;height:1080px;overflow:hidden;background:%(bg)s;color:#eceae4;font:28px/1.4 -apple-system,'Helvetica Neue',sans-serif}
.wrap{position:absolute;inset:0;display:flex;flex-direction:column;justify-content:center;padding:70px 90px;box-sizing:border-box;gap:34px}
h1{font-size:44px;margin:0;font-weight:700} p{margin:0;color:#a9a69c;font-size:24px} img{width:%(w)s;max-height:%(h)spx;object-fit:contain;object-position:left;background:#1a1b1e;border:1px solid #333;border-radius:10px;align-self:flex-start}
.code{position:absolute;left:22px;bottom:14px;padding:7px 14px;border-radius:7px;background:rgba(20,20,20,.86);border:1px solid #3a3a36;font:17px ui-monospace,Menlo,monospace;color:#c9c6bb}
.code b{color:#8fd19e;font-weight:600}
</style>%(body)s"""


def run(*cmd: str) -> None:
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def render(html_or_url: str, png: Path, transparent: bool = False) -> None:
    if html_or_url.startswith("file:"):
        url = html_or_url
    else:
        page = WORK / (png.stem + ".html")
        page.write_text(html_or_url)
        url = page.as_uri()
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=1920,1080", f"--screenshot={png}"]
    if transparent:
        cmd.append("--default-background-color=00000000")
    run(*cmd, url)


def still(name: str, title: str, note: str, image: Path, height: int = 720, width: str = "100%") -> Path:
    png = WORK / f"{name}.png"
    render(PAGE % {"bg": "#111", "h": height, "w": width, "body": f'<div class=wrap><h1>{title}</h1><img src="{image.as_uri()}"><p>{note}</p></div>'}, png)
    return png


def duration(path: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout)


def paragraphs(n: int) -> list[dict]:
    data = json.loads((REC / f"narration-{n}.json").read_text())
    spoken, a = data["spoken"], data["alignment"]
    starts, ends = a["character_start_times_seconds"], a["character_end_times_seconds"]
    out, at = [], 0
    for text in spoken.split("\n\n"):
        i = spoken.index(text, at)
        at = i + len(text)
        out.append({"text": text, "i": i, "start": starts[i], "end": ends[at - 1], "starts": starts[i:at], "ends": ends[i:at]})
    return out


def cues(par: dict, offset: float) -> list[tuple[float, float, str]]:
    """Caption lines of about 80 characters, broken at the end of a sentence where there is one."""
    text, out, begin = par["text"], [], 0
    while begin < len(text):
        end = min(len(text), begin + 84)
        if end < len(text):
            cut = max(text.rfind(". ", begin, end), text.rfind(": ", begin, end), text.rfind("? ", begin, end))
            if cut < begin + 30:
                cut = text.rfind(", ", begin, end)
            if cut < begin + 30:
                cut = text.rfind(" ", begin, end) - 1
            end = cut + 2
        line = text[begin:end].strip()
        for said, written in SAID:
            line = line.replace(said, written)
        t0 = offset + par["starts"][begin] - par["start"]
        t1 = offset + par["ends"][end - 1 if end <= len(text) else -1] - par["start"]
        out.append((t0, t1 + 0.25, line))
        begin = end
    return out


def stamp(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def segment(n: int, parts: list[tuple], at: list[float | None]) -> tuple[Path, list]:
    """parts: ("img", path, seconds) or ("clip", path, start, end or None). at: where each paragraph starts."""
    pars = paragraphs(n)
    placed, t = [], 0.0
    for par, want in zip(pars, at, strict=True):
        t = max(want if want is not None else 0.0, t + 0.45 if placed else 0.5)
        placed.append(t)
        t += par["end"] - par["start"]
    picture = sum(p[2] if p[0] == "img" else (p[3] or duration(p[1])) - p[2] for p in parts)
    total = max(picture, t + 1.0)
    hold = total - picture
    inputs, graph, labels = [], [], []
    overlay = WORK / f"code-{n}.png"
    for k, p in enumerate(parts):
        last = k == len(parts) - 1
        pad = f",tpad=stop_mode=clone:stop_duration={hold:.3f}" if last and hold > 0.01 else ""
        if p[0] == "img":
            inputs += ["-loop", "1", "-framerate", "30", "-t", f"{p[2]:.3f}", "-i", str(p[1])]
            graph.append(f"[{k}:v]scale=1920:1080,setsar=1,fps=30,format=yuv420p{pad}[v{k}]")
        else:
            inputs += ["-ss", f"{p[2]:.3f}"] + (["-to", f"{p[3]:.3f}"] if p[3] else []) + ["-i", str(p[1])]
            graph.append(f"[{k}:v]scale=1920:1080,setsar=1,fps=30,format=yuv420p[c{k}];[c{k}][{len(parts)}:v]overlay=0:0{pad}[v{k}]" if n in CODE else f"[{k}:v]scale=1920:1080,setsar=1,fps=30,format=yuv420p{pad}[v{k}]")
        labels.append(f"[v{k}]")
    extra = len(parts)
    if n in CODE:
        inputs += ["-loop", "1", "-framerate", "30", "-i", str(overlay)]
        extra += 1
        # one overlay input feeds every clip part
        clips = [k for k, p in enumerate(parts) if p[0] == "clip"]
        if len(clips) > 1:
            graph.insert(0, f"[{len(parts)}:v]split={len(clips)}" + "".join(f"[o{k}]" for k in clips))
            graph[:] = [g.replace(f"[c{k}][{len(parts)}:v]", f"[c{k}][o{k}]") for g in graph for k in [next((c for c in clips if f"[c{c}][" in g), -1)]]
        graph[:] = [g.replace("overlay=0:0", "overlay=0:0:shortest=1") for g in graph]
    graph.append("".join(labels) + f"concat=n={len(parts)}:v=1:a=0[v]")
    inputs += ["-i", str(REC / f"narration-{n}.mp3")]
    voices = []
    for k, (par, start) in enumerate(zip(pars, placed)):
        a0, a1 = max(0.0, par["start"] - 0.06), par["end"] + 0.18
        graph.append(f"[{extra}:a]atrim={a0:.3f}:{a1:.3f},asetpts=PTS-STARTPTS,adelay={int(start * 1000)}:all=1[a{k}]")
        voices.append(f"[a{k}]")
    graph.append("".join(voices) + f"amix=inputs={len(voices)}:normalize=0,volume=5dB,apad,atrim=0:{total:.3f},aresample=48000[a]")
    out = WORK / f"segment-{n}.mp4"
    run("ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
        "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "160k", "-ac", "2", str(out))
    lines = [c for par, start in zip(pars, placed) for c in cues(par, start)]
    return out, lines


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--commit", default="bfbc0ee")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    slides = (ROOT / "tools/demo/record/slides/slides.html").as_uri()
    for name in ("title", "results", "limits"):
        render(f"{slides}?s={name}&commit={args.commit}", WORK / f"slide-{name}.png")
    for n, paths in CODE.items():
        render(PAGE % {"bg": "transparent", "h": 0, "w": "0", "body": f"<div class=code><b>code</b>&nbsp; {paths}</div>"}, WORK / f"code-{n}.png", transparent=True)
    # The Discord window is cut down to the message area: the rest of it is the presenter's own account.
    for name, crop in (("before", "1160:400:830:450"), ("after", "1160:300:830:560")):
        run("ffmpeg", "-v", "error", "-y", "-i", str(REC / f"discord-{name}.png"), "-vf", f"crop={crop}", str(WORK / f"discord-{name}-crop.png"))
    before = still("discord-before", "Bo's private Discord channel", "Still taken during this recording, cut down to the message. The request waits for Bo: Approve, Deny, or Always allow this kind.", WORK / "discord-before-crop.png", 600, "1600px")
    after = still("discord-after", "Bo's private Discord channel", "After the click on Approve. The hub records the decision and sends the task on to Bo's Liaison.", WORK / "discord-after-crop.png", 420, "1600px")
    dash = still("dashboard", "Cloud Monitoring, last hour", "Still taken after the recording. The bars on the right half of each chart are the chapters just shown.", REC / "dashboard.png", 810)
    ch = lambda n: REC / f"chapter-{n}.mp4"
    p = {n: paragraphs(n) for n in range(8)}
    title = p[0][0]["end"] + 1.3
    board = p[6][0]["end"] + 1.6
    plan = {
        0: ([("img", WORK / "slide-title.png", title), ("clip", ch(0), 0, None)], [0.6, title + 0.2]),
        1: ([("clip", ch(1), 0, None)], [0.5, None, None]),
        2: ([("clip", ch(2), 0, None)], [0.5, None, None]),
        3: ([("clip", ch(3), 0, 20.6), ("img", before, 10.0), ("img", after, 4.0), ("clip", ch(3), 40.6, None)], [0.5, None, 27.0]),
        4: ([("clip", ch(4), 0, None)], [12.0, 38.0]),
        5: ([("clip", ch(5), 0, None)], [0.5, 12.0, 42.0, 60.0]),
        6: ([("img", dash, board), ("img", WORK / "slide-results.png", p[6][1]["end"] - p[6][1]["start"] + 1.5)], [0.6, board + 0.2]),
        7: ([("img", WORK / "slide-limits.png", 5.0)], [0.6, None]),
    }
    wanted = [int(x) for x in args.only.split(",") if x] or sorted(plan)
    srt, offset, files = [], 0.0, []
    for n in sorted(plan):
        out = WORK / f"segment-{n}.mp4"
        if n in wanted:
            out, lines = segment(n, *plan[n])
            (WORK / f"segment-{n}.json").write_text(json.dumps(lines))
        lines = json.loads((WORK / f"segment-{n}.json").read_text())
        srt += [(a + offset, b + offset, text) for a, b, text in lines]
        length = duration(out)
        print(f"segment {n}: {length:.1f} s, starts at {offset:.1f} s")
        offset += length
        files.append(out)
    for k in range(len(srt) - 1):  # no caption runs into the next
        srt[k] = (srt[k][0], min(srt[k][1], srt[k + 1][0] - 0.02), srt[k][2])
    (OUT / "relay-demo.srt").write_text("".join(f"{k + 1}\n{stamp(a)} --> {stamp(b)}\n{text}\n\n" for k, (a, b, text) in enumerate(srt)))
    (WORK / "list.txt").write_text("".join(f"file '{f}'\n" for f in files))
    run("ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(WORK / "list.txt"), "-i", str(OUT / "relay-demo.srt"), "-map", "0:v", "-map", "0:a", "-map", "1:0",
        "-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng", "-movflags", "+faststart", str(OUT / "relay-demo.mp4"))
    print(f"{OUT / 'relay-demo.mp4'}: {duration(OUT / 'relay-demo.mp4'):.1f} s, {len(srt)} captions")


if __name__ == "__main__":
    main()
