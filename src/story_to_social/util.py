"""Small shared helpers: subprocess, ffprobe, JSON IO, time formatting, logging."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from typing import Any

_QUIET = False


def set_quiet(quiet: bool) -> None:
    global _QUIET
    _QUIET = quiet


def log(msg: str) -> None:
    if not _QUIET:
        print(msg, file=sys.stderr, flush=True)


class S2SError(RuntimeError):
    """A user-facing failure with a fix-it message."""


def run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess[bytes]:
    r = subprocess.run([str(c) for c in cmd], capture_output=True)
    if check and r.returncode != 0:
        err = r.stderr.decode(errors="replace")[-1500:] if r.stderr else ""
        raise S2SError(f"command failed ({r.returncode}): {' '.join(str(c) for c in cmd[:12])} ...\n{err}")
    return r


def ffmpeg(*args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    return run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", *args], check=check)


def require_binary(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise S2SError(f"{name} not found on PATH. Install ffmpeg (it ships ffprobe): https://ffmpeg.org/download.html")
    return path


def probe(path: str | Path) -> dict[str, Any]:
    r = run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)], check=False
    )
    try:
        meta = json.loads(r.stdout or b"{}")
    except json.JSONDecodeError:
        meta = {}
    fmt = meta.get("format", {})
    streams = meta.get("streams", [])
    vs = [s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")]
    aus = [s for s in streams if s.get("codec_type") == "audio"]
    info: dict[str, Any] = {
        "path": str(Path(path).resolve()),
        "duration": float(fmt.get("duration", 0) or 0),
        "has_video": bool(vs),
        "has_audio": bool(aus),
    }
    if vs:
        v = vs[0]
        w, h = int(v.get("width", 0)), int(v.get("height", 0))
        rot = 0
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = int(float(sd["rotation"])) % 360
        if rot in (90, 270):
            w, h = h, w
        try:
            fps = Fraction(v.get("avg_frame_rate") or "30/1") or Fraction(v.get("r_frame_rate") or "30/1")
        except (ValueError, ZeroDivisionError):
            fps = Fraction(30)
        info.update({"width": w, "height": h, "fps": float(fps)})
    return info


def exact_fps(fps: float | str | Fraction) -> Fraction:
    """23.976 -> 24000/1001 etc., so frame math never drifts."""
    if isinstance(fps, Fraction):
        return fps
    if isinstance(fps, str):
        if "/" in fps:
            n, d = fps.split("/", 1)
            return Fraction(int(n), int(d))
        fps = float(fps)
    for approx, exact in (
        (23.976, Fraction(24000, 1001)),
        (29.97, Fraction(30000, 1001)),
        (59.94, Fraction(60000, 1001)),
    ):
        if abs(float(fps) - approx) < 0.01:
            return exact
    return Fraction(fps).limit_denominator(1001)


def read_json(path: str | Path, default: Any = None) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def write_json(path: str | Path, data: Any) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p


def text_fingerprint(*parts: Any) -> str:
    h = hashlib.sha1()
    for part in parts:
        h.update(json.dumps(part, sort_keys=True, default=str).encode())
    return h.hexdigest()[:16]


def tc(t: float) -> str:
    """Seconds -> M:SS.s for humans."""
    t = max(0.0, float(t))
    m, s = divmod(t, 60)
    return f"{int(m)}:{s:04.1f}"


def slug(s: str, n: int = 48) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()
    return s[:n].strip("-") or "untitled"
