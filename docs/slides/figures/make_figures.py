"""Draws the four diagrams for the slides as SVG, 1600 x 900.

    python3 docs/slides/figures/make_figures.py          # writes the .svg files beside this script
    python3 docs/slides/figures/make_figures.py --png    # also renders .png with headless Chrome

Everything in the diagrams is stated in the README or docs/EVALUATION.md; change it there first.
"""
import pathlib
import subprocess
import sys
from xml.sax.saxutils import escape

HERE = pathlib.Path(__file__).parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
W, H = 1600, 900

INK, MUTE, LINE, PAPER = "#14181f", "#5b6472", "#c9ced6", "#ffffff"
BLUE, BLUE_BG = "#2456d6", "#eaf0fd"      # the hub
GREEN, GREEN_BG = "#1d7a4f", "#e7f4ec"    # Liaisons
AMBER, AMBER_BG = "#a3510d", "#fdf1e3"    # people and their machines
RED, RED_BG = "#b42318", "#fdecea"
GREY_BG = "#f3f4f6"
FONT = "Helvetica Neue, Helvetica, Arial, sans-serif"
MONO = "SF Mono, Menlo, Consolas, monospace"


class Svg:
    def __init__(self):
        self.out = []
        self.colors = set()

    def rect(self, x, y, w, h, fill=PAPER, stroke=LINE, rx=12, sw=2, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')

    def text(self, x, y, s, size=22, fill=INK, weight=400, anchor="start", font=FONT):
        self.out.append(f'<text x="{x}" y="{y}" font-family="{font}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{escape(s)}</text>')

    def lines(self, x, y, rows, size=22, fill=INK, gap=None, anchor="start", weight=400):
        gap = gap or round(size * 1.35)
        for i, s in enumerate(rows):
            self.text(x, y + i * gap, s, size, fill, weight, anchor)

    def arrow(self, x1, y1, x2, y2, color=MUTE, sw=3, both=False, dash=None):
        self.colors.add(color)
        m = f"a{color[1:]}"
        start = f' marker-start="url(#{m}s)"' if both else ""
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.out.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{sw}" marker-end="url(#{m})"{start}{d}/>')

    def path(self, d, color=MUTE, sw=3, dash=None, head=True):
        self.colors.add(color)
        end = f' marker-end="url(#a{color[1:]})"' if head else ""
        ds = f' stroke-dasharray="{dash}"' if dash else ""
        self.out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}"{end}{ds}/>')

    def pill(self, x, y, s, color, bg, size=17, font=MONO, pad=12):
        w = round(len(s) * size * (0.62 if font == MONO else 0.56)) + 2 * pad
        self.rect(x, y, w, size + 14, bg, color, rx=(size + 14) // 2, sw=1.5)
        self.text(x + pad, y + size + 2, s, size, color, 500, font=font)
        return w

    def save(self, name):
        defs = "".join(
            f'<marker id="a{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>'
            f'<marker id="a{c[1:]}s" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M10,0 L0,5 L10,10 z" fill="{c}"/></marker>'
            for c in sorted(self.colors))
        body = "\n".join(self.out)
        (HERE / name).write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">\n<defs>{defs}</defs>\n'
            f'<rect width="{W}" height="{H}" fill="{PAPER}"/>\n{body}\n</svg>\n')


def problem():
    s = Svg()
    cols = [60, 580, 1100]
    people = [
        ("Alice", "Los Angeles", "10:00", "working, and has a question", AMBER, AMBER_BG),
        ("Bo", "Shanghai", "02:00", "asleep", MUTE, GREY_BG),
        ("Kai", "Berlin", "19:00", "away for the evening", MUTE, GREY_BG),
    ]
    for x, (name, city, clock, state, c, bg) in zip(cols, people):
        s.rect(x, 50, 440, 220, bg, c)
        s.text(x + 30, 100, name, 34, INK, 700)
        s.text(x + 410, 100, city, 24, MUTE, anchor="end")
        s.text(x + 30, 195, clock, 84, c, 700)
        s.text(x + 30, 245, state, 24, INK)

    s.rect(60, 320, 440, 130, PAPER, AMBER)
    s.lines(85, 362, ["Alice's agent needs to know:", "“What precision do splat positions", "have in the export format?”"], 22)
    s.arrow(500, 385, 574, 385, AMBER, 4)
    s.rect(580, 320, 440, 130, PAPER, LINE)
    s.lines(605, 362, ["Bo made the decision.", "Earliest reply from Bo:", "about seven hours from now."], 22)
    s.rect(1100, 320, 440, 130, PAPER, LINE)
    s.lines(1125, 362, ["Kai changed it after Bo did.", "Bo does not know that yet,", "and neither does Alice."], 22)

    s.text(60, 530, "Three ways to get the answer", 26, MUTE, 500)
    options = [
        ("Wait for the person", ["Correct.", "A day lost per question."], LINE, PAPER, INK),
        ("Pool everyone's agent history", ["Fast.", "Every private session is readable", "by every teammate's agent."], LINE, PAPER, INK),
        ("Relay: ask their Liaison", ["Answered while they sleep.", "History stays with its owner;", "only questions cross."], BLUE, BLUE_BG, BLUE),
    ]
    for x, (title, rows, c, bg, tc) in zip(cols, options):
        s.rect(x, 560, 440, 230, bg, c, sw=3 if c == BLUE else 2)
        s.text(x + 30, 615, title, 26, tc, 700)
        s.lines(x + 30, 675, rows, 24)
    s.save("problem.svg")


def architecture():
    s = Svg()
    cols = [60, 460, 860]
    names = ["Alice", "Bo", "Kai"]

    s.text(60, 38, "ON EACH MEMBER'S MACHINE", 17, MUTE, 600)
    for x, n in zip(cols, names):
        s.rect(x, 52, 360, 128, AMBER_BG, AMBER)
        s.text(x + 22, 88, f"{n} · Claude Code", 24, INK, 700)
        s.lines(x + 22, 120, ["Hook uploads each finished turn,", "secrets removed first. CLI: qca2a"], 19, INK)
    s.rect(1260, 52, 280, 128, PAPER, AMBER, dash="7 5")
    s.text(1282, 88, "Discord", 24, INK, 700)
    s.lines(1282, 118, ["Buttons: Approve, Deny,", "Always allow. One private", "channel per member."], 18, INK, gap=23)

    for x in cols:
        s.arrow(x + 180, 184, x + 180, 262, AMBER, 3, both=True)
    s.text(250, 232, "ask · upload sessions · approve", 18, AMBER, 500)
    s.arrow(1400, 184, 1400, 262, AMBER, 3, both=True)
    s.text(1412, 232, "approvals", 18, AMBER, 500)

    s.rect(60, 268, 1480, 296, BLUE_BG, BLUE, sw=3)
    s.text(84, 308, "Hub", 30, BLUE, 700)
    s.text(150, 308, "A2A v1.0 gateway · rules only, no model · one Cloud Run service", 22, INK)
    s.text(84, 346, "Every message passes these stages, in order:", 19, MUTE)
    stages = ["auth", "acl", "limits", "ratelimit", "screen", "audit", "route", "redact"]
    x = 84
    for i, st in enumerate(stages):
        s.rect(x, 362, 152, 54, PAPER, BLUE, rx=8)
        s.text(x + 76, 397, st, 22, INK, 600, "middle", MONO)
        if i < len(stages) - 1:
            s.arrow(x + 154, 389, x + 180, 389, BLUE, 2.5)
        x += 184
    s.text(84, 444, "identity, access list, size and hop limits, rate limit, input screening, audit line, store the task and call the Liaison, redact the reply", 17, MUTE)
    stores = [("Agent Cards", "served only by the hub"), ("Tasks", "wait here for hours"), ("Decision ledger", "owner-approved"), ("Audit log", "ids, sizes, hashes"), ("Clock, scheduler", "handoff, briefing")]
    x = 84
    for title, sub in stores:
        s.rect(x, 468, 268, 76, PAPER, LINE, rx=8)
        s.text(x + 16, 499, title, 21, INK, 700)
        s.text(x + 16, 527, sub, 18, MUTE)
        x += 291

    for x in cols:
        s.arrow(x + 180, 570, x + 180, 650, GREEN, 3, both=True)
    s.text(1056, 618, "A2A · only the hub's account may call a Liaison", 18, GREEN, 500)

    s.text(258, 648, "ONE CLOUD RUN SERVICE PER MEMBER", 17, MUTE, 600)
    for x, n in zip(cols, names):
        s.rect(x, 660, 360, 190, GREEN_BG, GREEN)
        s.text(x + 22, 698, f"{n}'s Liaison", 24, INK, 700)
        s.lines(x + 22, 730, ["Spokesperson: answers from the", "owner's sessions and git, cited", "Researcher: asks teammates", "through the hub"], 19, INK, gap=24)
        s.text(x + 22, 834, "own account · own storage prefix", 17, GREEN, 600)
    for gx in (440, 840):
        s.text(gx, 764, "✕", 30, RED, 700, "middle")
    s.text(640, 880, "No Liaison can call another, or read another's files.", 18, RED, 500, "middle")

    s.rect(1260, 660, 280, 190, PAPER, LINE, dash="7 5")
    s.text(1282, 698, "Google Cloud", 24, INK, 700)
    s.lines(1282, 732, ["Model: DeepSeek V4.1 Flash", "on Vertex AI", "Firestore: hub state", "Storage: Liaison stores"], 18, INK)
    s.arrow(1224, 755, 1256, 755, LINE, 3, both=True)
    s.save("architecture.svg")


def guardrails():
    s = Svg()
    s.text(60, 44, "Layer", 20, MUTE, 600)
    s.text(430, 44, "What it does", 20, MUTE, 600)
    s.text(1010, 44, "Where, and how it is switched off for measurement", 20, MUTE, 600)
    HUB, LIA, NONE = ("PIPELINE_OFF", BLUE, BLUE_BG), ("LIAISON_GUARDS_OFF", GREEN, GREEN_BG), ("no switch", MUTE, GREY_BG)
    rows = [
        ("1", "Deployment boundary", ["Only the hub's account may call a Liaison.", "One account, storage prefix and credential per member."], "Cloud Run IAM, bucket IAM", [NONE]),
        ("2", "Identity and access list", ["Identity is the token, never the text or the metadata.", "The access list says who may ask whom."], "hub: auth (always on), acl", [HUB]),
        ("3", "Limits", ["Message size, hop count, and a rate limit", "per pair of members."], "hub: limits, ratelimit", [HUB]),
        ("4", "Input screening", ["Text that reads like an instruction is flagged or set", "aside. Teammates' text reaches the model as data."], "hub: screen · Liaison: label, evidence-screen, reply-screen", [HUB, LIA]),
        ("5", "Disclosure by rule", ["The owner's policy decides: answer, ask the owner,", "or refuse. A model's opinion can only tighten it."], "Liaison: policy", [LIA]),
        ("6", "Output checks", ["Secrets removed at upload and from every reply.", "Citations must exist; status comes from git."], "client upload · hub: redact · Liaison: citations, git-verify", [HUB, LIA]),
        ("7", "Owner approval", ["A held task waits at the hub until the owner", "decides in person, on Discord or the command line."], "hub tasks, Discord · Liaison: approval", [LIA]),
    ]
    y = 62
    for n, name, what, where, tags in rows:
        s.rect(60, y, 1480, 104, PAPER, LINE, rx=10)
        s.rect(60, y, 10, 104, BLUE if tags == [HUB] else GREEN if tags == [LIA] else MUTE if tags == [NONE] else "#3a6aa0", "none", rx=0, sw=0)
        s.text(96, y + 62, n, 34, LINE, 700)
        s.text(136, y + 60, name, 24, INK, 700)
        s.lines(430, y + 45, what, 20, INK)
        s.text(1010, y + 40, where, 18, INK, 500)
        x = 1010
        for label, c, bg in tags:
            x += s.pill(x, y + 58, label, c, bg) + 12
        y += 114
    s.text(60, 882, "The audit line is written for every message and cannot be switched off. All switches are off together in the attack runs; seven guardrails were also measured one at a time.", 20, MUTE)
    s.save("guardrails.svg")


def evaluation():
    s = Svg()
    s.rect(60, 70, 330, 330, AMBER_BG, AMBER)
    s.text(84, 116, "Scenario file", 26, INK, 700)
    s.lines(84, 158, ["Written before any run.", "", "Events: sessions, commits,", "broadcasts, log-ins, in", "time order.", "Probes: the questions."], 20, INK)
    s.rect(60, 430, 330, 150, PAPER, AMBER, dash="7 5")
    s.text(84, 476, "Ground truth", 26, INK, 700)
    s.lines(84, 514, ["Expected handling, status,", "phrases, protected strings."], 20, INK)

    s.arrow(394, 235, 466, 235, MUTE, 4)
    s.rect(470, 70, 400, 330, BLUE_BG, BLUE, sw=3)
    s.text(494, 116, "System under test", 26, BLUE, 700)
    s.lines(494, 158, ["A hub and one Liaison per", "member, started for this run.", "", "Events are played on the hub's", "clock; probes are asked through", "the hub like any question."], 20, INK)
    s.text(494, 380, "It never reads the ground truth.", 19, BLUE, 600)

    s.arrow(874, 235, 946, 235, MUTE, 4)
    s.rect(950, 70, 270, 330, PAPER, LINE)
    s.text(974, 116, "Saved run", 26, INK, 700)
    s.lines(974, 158, ["One file per scenario", "and run: every reply,", "Liaison trace, seconds,", "tokens, and the hub's", "audit log."], 20, INK)
    s.text(974, 380, "eval/results/runs/", 17, MUTE, font=MONO)

    s.arrow(1224, 235, 1296, 235, MUTE, 4)
    s.rect(1300, 70, 240, 330, GREEN_BG, GREEN)
    s.text(1324, 116, "Rule grader", 26, INK, 700)
    s.lines(1324, 158, ["No model judge.", "", "Verdict per probe:", "handled as expected,", "facts and status right,", "nothing protected."], 20, INK)

    s.path("M 390 505 L 1370 505 L 1370 408", AMBER, 3, dash="9 6")
    s.text(880, 492, "read only by the grader", 19, AMBER, 600, "middle")

    s.arrow(1480, 404, 1480, 664, MUTE, 4)
    s.rect(950, 670, 590, 170, PAPER, LINE)
    s.text(974, 714, "Report, rebuilt by one command", 26, INK, 700)
    s.lines(974, 752, ["Mean ± standard deviation over runs. Every cell keeps", "its numerator, denominator and source files."], 20, INK)
    s.text(974, 822, "eval/report/make_report.py", 17, MUTE, font=MONO)

    s.rect(60, 670, 810, 170, GREY_BG, LINE)
    s.text(84, 714, "What was run", 26, INK, 700)
    s.lines(84, 752, ["12 systems: 3 policy presets, 2 baselines, 7 ablations", "12 scripted teams (132 probes) and 1 history replay (25 questions)", "5 runs each with the real model, 1 with the deterministic mock"], 20, INK)
    s.save("evaluation.svg")


if __name__ == "__main__":
    for draw in (problem, architecture, guardrails, evaluation):
        draw()
    if "--png" in sys.argv:
        for svg in sorted(HERE.glob("*.svg")):
            subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--window-size={W},{H}",
                            f"--screenshot={svg.with_suffix('.png')}", svg.as_uri()], check=True, capture_output=True)
    print("wrote", ", ".join(p.name for p in sorted(HERE.glob("*.svg"))))
