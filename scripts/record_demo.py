"""Record actual offline demo output as asciicast, text, and a silent 2-minute MP4.

Optional dependencies: Pillow and ffmpeg on PATH. No screen capture or fabricated
terminal results: each video scene renders stdout captured from the demo command.
"""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import textwrap
import time

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]


def main():
    encoder = shutil.which("ffmpeg")
    if not encoder:
        raise SystemExit("ffmpeg is required on PATH")
    output = ROOT / "artifacts/release-demo"
    output.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "simulation/commitment_change/run_demo.py",
               "--transport", "memory", "--pause", "20"]
    started = time.monotonic()
    process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, encoding="utf-8")
    events, transcript, scenes = [], [], []
    scene = None
    for line in process.stdout:
        print(line, end="", flush=True)
        events.append([round(time.monotonic() - started, 3), "o", line.replace("\n", "\r\n")])
        transcript.append(line)
        if line.startswith("["):
            scene = []
            scenes.append(scene)
        if scene is not None:
            scene.append(line.rstrip())
    if process.wait() != 0:
        raise SystemExit("demo failed; recording not published")
    if len(scenes) != 6:
        raise SystemExit("expected six recorded scenes")
    header = {"version": 2, "width": 120, "height": 36,
              "title": "OpenReadiness synthetic commitment-change demo (memory transport)",
              "env": {"TERM": "xterm-256color"}}
    (output / "walkthrough.cast").write_text("\n".join(json.dumps(item) for item in [header, *events]) + "\n", encoding="utf-8")
    (output / "transcript.txt").write_text("".join(transcript), encoding="utf-8")
    font_paths = [Path("C:/Windows/Fonts/consola.ttf"),
                  Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf")]
    font_file = next((path for path in font_paths if path.exists()), None)
    font = ImageFont.truetype(str(font_file), 22) if font_file else ImageFont.load_default(size=22)
    small = ImageFont.truetype(str(font_file), 18) if font_file else ImageFont.load_default(size=18)
    for number, lines in enumerate(scenes):
        frame = Image.new("RGB", (1280, 720), "#101b2b")
        draw = ImageDraw.Draw(frame)
        draw.text((40, 30), "OPENREADINESS | COMMITMENT-CHANGE WALKTHROUGH", font=font, fill="#65dfc2")
        draw.text((40, 75), "Actual command output | Synthetic data | Memory transport", font=small, fill="#a9b7cb")
        y = 140
        for line in lines:
            for wrapped in textwrap.wrap(line, width=88, replace_whitespace=False) or [""]:
                draw.text((40, y), wrapped, font=font, fill="#edf3fa")
                y += 29
        draw.text((40, 660), f"{number + 1}/6 | Proposals require human review. Hashes do not prove authenticity.", font=small, fill="#a9b7cb")
        frame.save(output / f"scene-{number}.png")
    concat = output / "scenes.txt"
    concat.write_text("".join(f"file 'scene-{i}.png'\nduration 20\n" for i in range(6)) + "file 'scene-5.png'\n", encoding="utf-8")
    subprocess.run([encoder, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", str(concat), "-t", "120", "-r", "10", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", str(output / "walkthrough.mp4")], check=True)
    artifact_line = next(line for line in transcript if "  Artifacts: " in line)
    report_directory = ROOT / artifact_line.split("Artifacts: ", 1)[1].strip()
    for name in ("report.json", "summary.md"):
        shutil.copyfile(report_directory / name, output / name)
    print(f"Recording ready: {output}")


if __name__ == "__main__":
    main()
