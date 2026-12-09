"""Turns the narration in docs/demo/storyboard.md into one audio file per chapter (ElevenLabs).

    python3 tools/demo/record/narrate.py [--voice <voice id prefix or name>] [--only 3,4] [--dry-run]

Reads the block quotes under each "## N." heading. Writes .demo/recording/narration-N.mp3, .txt
and .json (character timings), and prints the character count first: speech is billed by the character.
The API key is read from the macOS keychain (service qc-api-keys, account ELEVENLABS_API_KEY)
and is never printed. The narration in the video is a synthetic voice; the video says so.
"""
import argparse
import base64
import json
import re
import subprocess
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / ".demo/recording"
API = "https://api.elevenlabs.io"
# How a few written forms should be said.
SAY = [("float32", "float thirty-two"), ("A2A", "A to A"), ("Liaisons", "Liaisons"), ("git", "git")]


def chapters() -> dict[int, str]:
    text = (ROOT / "docs/demo/storyboard.md").read_text()
    out = {}
    for part in re.split(r"\n## (?=\d\. )", text)[1:]:
        number = int(part[0])
        lines = [line[1:].strip() for line in part.split("\n") if line.startswith(">")]
        paragraphs = [p.strip() for p in " ".join(l if l else "\n" for l in lines).split("\n") if p.strip()]
        if paragraphs:
            out[number] = "\n\n".join(paragraphs)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", default="Eric")
    ap.add_argument("--only", default="")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    texts = chapters()
    wanted = [int(n) for n in args.only.split(",") if n] or sorted(texts)
    total = sum(len(texts[n]) for n in wanted)
    print(f"{len(wanted)} chapter(s), {total} characters, {sum(len(texts[n].split()) for n in wanted)} words")
    if args.dry_run:
        return
    key = subprocess.run(["security", "find-generic-password", "-s", "qc-api-keys", "-a", "ELEVENLABS_API_KEY", "-w"], capture_output=True, text=True, check=True).stdout.strip()
    voices = json.load(urllib.request.urlopen(urllib.request.Request(f"{API}/v1/voices", headers={"xi-api-key": key}), timeout=30))["voices"]
    voice = next(v for v in voices if v["voice_id"].startswith(args.voice) or v["name"].lower().startswith(args.voice.lower()))
    print(f"voice: {voice['name']}")
    OUT.mkdir(parents=True, exist_ok=True)
    for n in wanted:
        spoken = texts[n]
        for written, said in SAY:
            spoken = spoken.replace(written, said)
        body = {"text": spoken, "model_id": "eleven_multilingual_v2", "voice_settings": {"stability": 0.5, "similarity_boost": 0.75, "style": 0.0, "speed": 0.97}}
        req = urllib.request.Request(f"{API}/v1/text-to-speech/{voice['voice_id']}/with-timestamps?output_format=mp3_44100_128", data=json.dumps(body).encode(),
                                     headers={"xi-api-key": key, "content-type": "application/json", })
        reply = json.load(urllib.request.urlopen(req, timeout=180))
        (OUT / f"narration-{n}.mp3").write_bytes(base64.b64decode(reply["audio_base64"]))
        # Character timings, for the captions and for placing each paragraph against the picture.
        (OUT / f"narration-{n}.json").write_text(json.dumps({"spoken": spoken, "alignment": reply["alignment"]}))
        (OUT / f"narration-{n}.txt").write_text(texts[n] + "\n")
        seconds = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(OUT / f"narration-{n}.mp3")], capture_output=True, text=True).stdout or 0)
        print(f"  chapter {n}: {len(texts[n])} characters, {seconds:.1f} s")


if __name__ == "__main__":
    main()
