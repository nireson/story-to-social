"""Configuration: built-in defaults, optional YAML files, and `--set key.path=value` overrides."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

from .util import S2SError

DEFAULTS: dict[str, Any] = {
    "llm": {
        # anthropic = Claude API (ANTHROPIC_API_KEY); ollama = a local model; none = rules only
        "provider": "anthropic",
        "model": "claude-sonnet-5-5",
        "ollama_model": "qwen3:14b",
        "ollama_url": "http://127.0.0.1:11434",
        "max_tokens": 16000,
        "timeout_s": 600,
        "retries": 2,  # repair rounds when a JSON reply fails validation
    },
    "asr": {"model": "small.en", "language": "en"},
    "story": {"user_agent": "story-to-social/0.1 (+https://github.com/nireson/story-to-social)", "fetch_timeout_s": 30},
    "analysis": {
        "max_unit_words": 32,
        "pause_split_s": 0.8,
        "llm_adjudicate": True,
        "thresholds": {"covered": 0.55, "partial": 0.33},
    },
    "plan": {
        "angles": 2,
        "targets": [30],
        "aspects": ["9x16"],
        "format": "auto",  # auto | presenter | montage | reported
        "mode": "soundbite",  # soundbite | vo_sot | vo (VO only in the reported format)
        "novelty_weight": 0.7,
        "duration_tolerance": 0.25,
        "max_units_in_prompt": 400,
    },
    "vo": {"words_per_second": 2.7, "max_line_words": 22},
    "editorial": {"llm_review": True, "block_on_untraced_numbers": True, "block_on_dropped_negation": True},
    "edit": {
        "remove_fillers": True,
        "remove_repeats": True,
        "max_pause_s": 0.45,
        "keep_pause_s": 0.16,
        "pad_in_s": 0.06,
        "pad_out_s": 0.12,
        "min_piece_s": 0.35,
        "hook_max_s": 8.0,
    },
    "captions": {"enabled": True, "max_words": 7, "max_chars": 32, "fixes": {}},
    "graphics": {"max_per_30s": 3, "hook_text_s": 2.6, "subject_s": 2.8, "stat_s": 2.6, "lower_third_s": 3.2},
    "render": {
        "width": 1080,  # output width; height follows the aspect
        "layout": "crop",  # crop = full-bleed centre crop | fit = whole frame over a blurred fill
        "fps": 30,
        "crf": 20,
        "preset": "medium",
        "audio_kbps": 192,
        "loudness_lufs": -14.0,
        "true_peak_db": -1.0,
    },
    "brand": {
        "name": "",
        "reporter": {"name": "", "title": ""},
        "speakers": {},  # transcript label -> {name, title, is_reporter}
        "accent": "#E4572E",
        "hashtags": [],
    },
}


def deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def apply_set(cfg: dict[str, Any], expr: str) -> None:
    """`plan.targets=[30, 60]` -> cfg['plan']['targets'] = [30, 60] (values parsed as YAML)."""
    if "=" not in expr:
        raise S2SError(f"--set needs key=value, got {expr!r}")
    key, raw = expr.split("=", 1)
    parts = key.strip().split(".")
    node = cfg
    for p in parts[:-1]:
        node = node.setdefault(p, {})
        if not isinstance(node, dict):
            raise S2SError(f"--set {key}: {p} is not a section")
    node[parts[-1]] = yaml.safe_load(raw)


def load_config(paths: list[str | Path] | None = None, sets: list[str] | None = None) -> dict[str, Any]:
    cfg = copy.deepcopy(DEFAULTS)
    for p in paths or []:
        path = Path(p).expanduser()
        if not path.exists():
            raise S2SError(f"config not found: {path}")
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise S2SError(f"{path} must contain a YAML mapping")
        cfg = deep_merge(cfg, data)
    for s in sets or []:
        apply_set(cfg, s)
    return cfg
