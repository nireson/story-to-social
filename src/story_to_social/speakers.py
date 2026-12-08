"""Match transcript speaker labels ("S1", "DANA", "Dana Reyes", "SPEAKER_01") to the speakers in the brand config."""

from __future__ import annotations

import re


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", str(s or "").lower()).strip()


def speaker_info(label, brand: dict) -> dict | None:
    """brand['speakers'] entry for a transcript label: exact key, or key/name matching the label's
    full name, first name or last name (case-insensitive)."""
    if not label:
        return None
    sp = brand.get("speakers") or {}
    lab = _norm(label)
    if not lab:
        return None
    for k, v in sp.items():
        if _norm(k) == lab:
            return v
    parts = lab.split()
    for k, v in sp.items():
        cands = {_norm(k), _norm(v.get("name"))}
        cands |= {c.split()[0] for c in cands if c} | {c.split()[-1] for c in cands if c}
        if lab in cands or (parts and (parts[0] in cands or parts[-1] in cands) and len(parts[0]) > 2):
            return v
    return None


def is_reporter(label, brand: dict) -> bool:
    info = speaker_info(label, brand)
    if info:
        return bool(info.get("is_reporter"))
    rep = _norm((brand.get("reporter") or {}).get("name"))
    if not rep:
        return False
    lab = _norm(label)
    return bool(lab) and (lab == rep or lab in rep.split() or rep.split()[0] in lab.split())
