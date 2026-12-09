"""Screenshots of the CLI running on the real NASA IM-1 job: docs/cli-run.png and docs/cli-crosscheck.png.

The tool's output is captured by running the real commands (nothing is typed or edited): each command runs
from the repo root and its stdout and stderr are put, as they came, in a dark terminal frame whose title bar
shows the command. The tool prints no colour, so none is added to the output; only the prompt line is styled.

  uv run python scripts/make_terminal_shots.py

Needs the IM-1 inputs (scripts/fetch_real_inputs.sh im1), uv, ffmpeg and Chrome/Chromium (CHROME=/path).
"""

from __future__ import annotations

import html
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

REPO = Path(__file__).resolve().parent.parent
DOCS = REPO / "docs"
IM1 = (
    "uv run s2s run --video inputs/real/im1/im1.mp4 --transcript inputs/real/im1/im1.srt "
    "--story examples/real/im1/story.md --config {config} --replay {replay} --job {job}"
)
SHOTS = [
    # (png name, title, command, job folder to clear first)
    (
        "cli-run.png",
        "s2s run: IM-1 news conference",
        IM1.format(config="examples/real/im1/config.yaml", replay="examples/real/im1/replay.json", job="jobs/im1"),
        "jobs/im1",
    ),
    (
        "cli-crosscheck.png",
        "s2s run --no-render: captions before the cross-check (qwen3.5:9b replies)",
        IM1.format(
            config="examples/real/im1/config.before-crosscheck.yaml",
            replay="examples/real/im1/replay.qwen3.5-9b.json",  # the 5,000 mph card came from the qwen run
            job="jobs/im1-raw",
        )
        + " --no-render -q",
        "jobs/im1-raw",
    ),
]

PAGE = """<!doctype html><meta charset=utf-8><style>
html{background:#e9e8e3}
body{margin:0;padding:28px;display:flex;justify-content:center}
.win{width:1060px;background:#1c1d21;border-radius:12px;overflow:hidden;
box-shadow:0 12px 40px rgba(0,0,0,.28),0 0 0 1px rgba(0,0,0,.35)}
.bar{display:flex;align-items:center;gap:8px;background:#2b2c31;padding:10px 14px;border-bottom:1px solid #111}
.dot{width:12px;height:12px;border-radius:50%}
.title{flex:1;min-width:0;margin-left:10px;color:#a9abb3;font:12.5px/1 -apple-system,"Helvetica Neue",sans-serif;
white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
pre{margin:0;padding:16px 20px 20px;color:#d7d9df;font:13px/1.5 Menlo,"SF Mono",Consolas,monospace;
white-space:pre-wrap;word-break:break-word}
.p{color:#7ee0a1}.c{color:#ffffff}.held{color:#ff8a7a}
</style><div class=win><div class=bar><span class=dot style="background:#ff5f57"></span>
<span class=dot style="background:#febc2e"></span><span class=dot style="background:#28c840"></span>
<span class=title>@@TITLE@@ &nbsp;&middot;&nbsp; @@CMD@@</span></div><pre>@@BODY@@</pre></div>"""


def chrome() -> str:
    for c in [
        os.environ.get("CHROME", ""),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        shutil.which("chromium") or "",
        shutil.which("google-chrome") or "",
    ]:
        if c and Path(c).exists():
            return c
    sys.exit("Chrome/Chromium not found: set CHROME=/path/to/chrome")


def body(cmd: str, out: str) -> str:
    lines = [f"<span class=p>$</span> <span class=c>{html.escape(cmd)}</span>"]
    for ln in out.rstrip("\n").split("\n"):
        esc = html.escape(ln)
        lines.append(f"<span class=held>{esc}</span>" if ln.lstrip().startswith("held:") else esc)
    return "\n".join(lines)


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="s2s-term-"))
    try:
        for name, title, cmd, job in SHOTS:
            shutil.rmtree(REPO / job, ignore_errors=True)
            r = subprocess.run(cmd, shell=True, cwd=REPO, capture_output=True, text=True, check=True)
            out = (r.stderr + r.stdout) if "-q" not in cmd.split() else (r.stdout or r.stderr)
            page = tmp / "t.html"
            page.write_text(
                PAGE.replace("@@TITLE@@", html.escape(title))
                .replace("@@CMD@@", html.escape(cmd))
                .replace("@@BODY@@", body(cmd, out))
            )
            raw = tmp / "raw.png"
            subprocess.run(
                [
                    chrome(),
                    "--headless=new",
                    "--disable-gpu",
                    "--hide-scrollbars",
                    "--force-device-scale-factor=2",
                    "--window-size=1116,1600",
                    f"--screenshot={raw}",
                    f"file://{page}",
                ],
                check=True,
                capture_output=True,
            )
            im = Image.open(raw).convert("RGB")
            # crop the empty page below the window: the window's bottom is where the dark frame ends
            px = im.load()
            bottom = max(y for y in range(im.height) if px[im.width // 2, y][0] < 60)
            im = im.crop((0, 0, im.width, min(im.height, bottom + 2 * 29)))
            im = im.resize((1116, round(im.height * 1116 / im.width)), Image.LANCZOS)
            dst = DOCS / name
            im.convert("P", palette=Image.ADAPTIVE, colors=128).save(dst, optimize=True)
            print(f"{dst.relative_to(REPO)}: {dst.stat().st_size // 1024} KB")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
