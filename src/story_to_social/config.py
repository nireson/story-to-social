"""Configuration: built-in defaults, optional YAML files, and `--set key.path=value` overrides."""

from __future__ import annotations

import copy
import difflib
from pathlib import Path
from typing import Any

import yaml

from .util import S2SError, log

DEFAULTS: dict[str, Any] = {
    "llm": {
        # anthropic = Claude API (ANTHROPIC_API_KEY or 'ant auth login'); ollama = a local model; none = rules only
        "provider": "anthropic",
        "model": "claude-sonnet-5-5",
        # Leave empty: the SDK finds credentials itself (ANTHROPIC_API_KEY, or 'ant auth login'). Set only to
        # read the key from a differently named env var.
        "api_key_env": "",
        "ollama_model": "qwen3.5:9b",  # the local model this was tested with; any Ollama chat model works
        "ollama_url": "http://127.0.0.1:11434",
        "num_ctx": 32768,  # Ollama context ceiling; each call asks only for what its prompt needs
        # require=True: if the model backend fails, stop with an error instead of falling back to rules.
        # On by default when --llm is given on the command line.
        "require": False,
        "max_tokens": 16000,
        "timeout_s": 600,
        "retries": 2,  # repair rounds when a JSON reply fails validation
    },
    "asr": {"model": "small.en", "language": "en"},
    "story": {"user_agent": "story-to-social/0.1 (+https://github.com/nireson/story-to-social)", "fetch_timeout_s": 30},
    "analysis": {
        "max_unit_words": 32,
        "pause_split_s": 0.8,
        "snap_window_s": 0.5,  # cue-timed transcripts: how far a sentence end may move to reach a pause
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
    "captions": {
        "enabled": True,
        "max_words": 6,
        "max_chars": 28,
        "highlight": True,  # colour the word being spoken
        "numerals": True,  # "eleven of the thirty-two" -> "11 of the 32", matching the cards
        "highlight_color": "",  # default: the brand accent
        "fixes": {},  # caption text -> what was said: names, spellings, mis-hearings ("lanner": "lander")
        "unclear": [],  # mis-heard phrases nobody can fix from the tape: lines holding one are never used
        # a second, independent transcript of the same audio (any format the tool reads, e.g. a local whisper
        # run), relative to this config file. Spoken bites are compared with it: a number it doesn't have holds
        # the cut, content words it doesn't have are a warning. "" = no cross-check
        "second_transcript": "",
    },
    "graphics": {
        "max_per_30s": 3,
        "hook_text_s": 2.6,
        "subject_s": 2.8,
        "stat_s": 2.6,
        "lower_third_s": 3.2,
        "end_card_s": 2.5,  # closing slate (outlet, headline, brand.site); 0 = none
        "outlet_mark": True,  # brand.name as a small mark, top right
        # where stat and text cards sit: upper (clear of captions) | lower (just above the captions, where the
        # name tag goes; for tight head-and-shoulders shots, where the upper band covers the face)
        "card_band": "upper",
    },
    "render": {
        "width": 1080,  # short edge in pixels: 9x16 -> 1080x1920, 1x1 -> 1080x1080, 16x9 -> 1920x1080
        "punch_in": 1.1,  # alternate a tighter crop on every new bite and jump cut, so edits read; 1 = off
        "layout": "crop",  # crop = full-bleed centre crop | fit = whole frame over a blurred fill
        # source-time spans [[start_s, end_s], ...] where the footage has its own burned-in name tag or lower
        # third. The tool doesn't detect these; list them. Those stretches use the fit layout so the tag is
        # never cut in half by the centre crop
        "burned_in": [],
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
        "site": "",  # shown on the end card: "Full story at <site>"
        # source credit and terms, small at the foot of the end card, in the review page and social_copy.md:
        # "Video: NASA/JSC. NASA does not endorse this edit."
        "credit": "",
        "badge": "",  # a fixed tag top left on every frame: "Courtesy WXYZ", "File video", "Synthetic demo footage"
        "hashtags": [],
        "extra_hashtags": False,  # allow model hashtags beyond this list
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


# sections whose keys are the user's own (speaker labels, caption fixes), not settings
FREE_FORM = {("brand", "speakers"), ("captions", "fixes"), ("brand", "reporter")}
# optional settings that have no default value
OPTIONAL = {
    ("render", "font"),
    ("render", "keep_work"),
    ("plan", "max_speech_share"),
    ("plan", "max_interview_share"),
    ("brand", "logo"),
    ("brand", "headline"),
}


def _default_at(parts: list[str]) -> tuple[bool, Any]:
    node: Any = DEFAULTS
    for i, p in enumerate(parts):
        if tuple(parts[:i]) in FREE_FORM:
            return True, None  # anything goes inside a free-form section
        if not isinstance(node, dict) or p not in node:
            return tuple(parts[:2]) in OPTIONAL or tuple(parts[: i + 1]) in OPTIONAL, None
        node = node[p]
    return True, node


# natural guesses that difflib can't reach ("outlet" is nothing like "name")
ALIASES = {
    "brand.outlet": "brand.name",
    "brand.publication": "brand.name",
    "brand.website": "brand.site",
    "brand.url": "brand.site",
    "brand.color": "brand.accent",
    "brand.colour": "brand.accent",
    "brand.tags": "brand.hashtags",
    "speakers": "brand.speakers",
    "outlet": "brand.name",
    "site": "brand.site",
    "hashtags": "brand.hashtags",
    "targets": "plan.targets",
    "aspects": "plan.aspects",
    "plan.lengths": "plan.targets",
    "plan.length": "plan.targets",
    "llm.ollama.model": "llm.ollama_model",
}


def _suggest(parts: list[str]) -> str:
    alias = ALIASES.get(".".join(parts))
    if alias:
        return f" (did you mean {alias}?)"
    parent: Any = DEFAULTS
    for p in parts[:-1]:
        parent = parent.get(p, {}) if isinstance(parent, dict) else {}
    near = difflib.get_close_matches(parts[-1], list(parent) if isinstance(parent, dict) else [], n=1)
    return f" (did you mean {'.'.join([*parts[:-1], near[0]])}?)" if near else ""


def _coerce(key: str, value: Any, default: Any) -> Any:
    """Check a value against the type of its default; a scalar given for a list becomes a one-item list."""
    if default is None:
        return value
    if isinstance(default, bool):
        if isinstance(value, bool):
            return value
        raise S2SError(f"{key} must be true or false, got {value!r}")
    if isinstance(default, (int, float)):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
        raise S2SError(f"{key} must be a number, got {value!r}")
    if isinstance(default, list):
        items = value if isinstance(value, list) else [value]
        if default and isinstance(default[0], (int, float)):
            bad = [x for x in items if not isinstance(x, (int, float)) or isinstance(x, bool)]
            if bad:
                raise S2SError(f"{key} must be a list of numbers, e.g. [20, 45]; got {value!r}")
        return items
    if isinstance(default, dict):
        if isinstance(value, dict):
            return value
        raise S2SError(f"{key} is a section; set one of its keys, e.g. {key}.{next(iter(default), 'x')}=...")
    if isinstance(default, str):
        return value if isinstance(value, str) else ("" if value is None else str(value))
    return value


def _check_tree(data: dict[str, Any], where: str, prefix: list[str] | None = None) -> None:
    """Warn about unknown keys and reject wrong types in a YAML config file."""
    for k, v in data.items():
        parts = [*(prefix or []), str(k)]
        known, default = _default_at(parts)
        key = ".".join(parts)
        if not known:
            log(f"warning: {where}: unknown config key {key}{_suggest(parts)}; ignored")
            continue
        if isinstance(v, dict) and isinstance(default, dict) and tuple(parts) not in FREE_FORM:
            _check_tree(v, where, parts)
        else:
            data[k] = _coerce(f"{where}: {key}", v, default)


def apply_set(cfg: dict[str, Any], expr: str) -> None:
    """`plan.targets=[30, 60]` -> cfg['plan']['targets'] = [30, 60] (values parsed as YAML, type-checked)."""
    if "=" not in expr:
        raise S2SError(f"--set needs key=value, got {expr!r}")
    key, raw = expr.split("=", 1)
    key = key.strip()
    parts = key.split(".")
    try:
        value = yaml.safe_load(raw)
    except yaml.YAMLError as e:
        raise S2SError(f"--set {key}: can't parse {raw!r} ({e.__class__.__name__})") from e
    known, default = _default_at(parts)
    if not known:
        log(f"warning: unknown config key {key}{_suggest(parts)}; set anyway")
    value = _coerce(f"--set {key}", value, default)
    node = cfg
    for p in parts[:-1]:
        node = node.setdefault(p, {})
        if not isinstance(node, dict):
            raise S2SError(f"--set {key}: {p} is not a section")
    node[parts[-1]] = value


ASPECTS = ("9x16", "4x5", "1x1", "16x9")


def check_aspects(aspects: Any, where: str = "plan.aspects") -> list[str]:
    items = aspects if isinstance(aspects, list) else [aspects]
    bad = [a for a in items if str(a) not in ASPECTS]
    if bad or not items:
        raise S2SError(
            f"{where}: unknown aspect {', '.join(map(str, bad)) or '(none)'}; use one of {', '.join(ASPECTS)}"
        )
    return [str(a) for a in items]


def validate(cfg: dict[str, Any]) -> dict[str, Any]:
    """Checks that would otherwise fail late, after minutes of model time."""
    cfg["plan"]["aspects"] = check_aspects(cfg["plan"]["aspects"])
    bad = [t for t in cfg["plan"]["targets"] if not 5 <= float(t) <= 600]
    if bad or not cfg["plan"]["targets"]:
        raise S2SError(f"plan.targets: lengths must be 5-600 seconds, got {cfg['plan']['targets']}")
    spans = cfg["render"]["burned_in"]
    for sp in spans:
        if not (isinstance(sp, (list, tuple)) and len(sp) == 2 and all(isinstance(x, (int, float)) for x in sp)):
            raise S2SError(f"render.burned_in: each span is [start_s, end_s], got {sp!r}")
        if sp[1] <= sp[0]:
            raise S2SError(f"render.burned_in: a span must end after it starts, got {sp!r}")
    return cfg


def load_config(
    paths: list[str | Path] | None = None, sets: list[str] | None = None, base: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Defaults, then `base` (a job's saved config), then YAML files, then --set overrides."""
    cfg = deep_merge(DEFAULTS, base) if base else copy.deepcopy(DEFAULTS)
    for p in paths or []:
        path = Path(p).expanduser()
        if not path.exists():
            raise S2SError(f"config not found: {path}")
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as e:
            mark = getattr(e, "problem_mark", None)
            at = f" line {mark.line + 1}, column {mark.column + 1}" if mark else ""
            raise S2SError(f"{path.name}:{at} is not valid YAML ({getattr(e, 'problem', None) or e})") from e
        if not isinstance(data, dict):
            raise S2SError(f"{path} must contain a YAML mapping")
        _check_tree(data, path.name)
        sec = (data.get("captions") or {}).get("second_transcript") if isinstance(data.get("captions"), dict) else None
        if sec and not Path(str(sec)).expanduser().is_absolute():
            data["captions"]["second_transcript"] = str(path.expanduser().resolve().parent / str(sec))
        cfg = deep_merge(cfg, data)
    for s in sets or []:
        apply_set(cfg, s)
    return validate(cfg)
