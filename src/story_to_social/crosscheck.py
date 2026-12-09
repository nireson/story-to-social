"""Second-opinion check on caption words.

Live captions mis-hear: "stale telemetry" becomes "a telemetry", "25,000 miles an hour" loses its first digit.
Nobody can see that from the caption file alone. If the job names a second, independent transcript of the same
audio (captions.second_transcript: any format the tool reads, e.g. a local whisper run), every spoken bite is
compared with it:

  * a number in the bite that the second transcript doesn't have near the same time is a hold (a wrong number
    on screen is the costliest caption error);
  * content words the second transcript doesn't have are a warning for an editor to listen to.

The second transcript is a witness, not the truth: it can be wrong too. The check only says "these two
disagree, listen". Fixes still go in captions.fixes, by hand, after listening.
"""

from __future__ import annotations

import difflib
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

from .textnorm import norm_token, numbers_in
from .transcript import load_transcript
from .util import S2SError

PAD_S = 3.0  # cue-timed transcripts place words only to within a cue, so look this far either side
SKIP = {"um", "uh", "uh-huh", "yeah", "okay", "alright"}


@lru_cache(maxsize=8)
def load_second(path: str) -> tuple[dict, ...]:
    p = Path(path).expanduser()
    if not p.exists():
        raise S2SError(f"captions.second_transcript not found: {p}")
    return tuple(load_transcript(p)["words"])


def _window(second: tuple[dict, ...] | list[dict], t0: float, t1: float) -> list[dict]:
    return [w for w in second if w["end"] >= t0 - PAD_S and w["start"] <= t1 + PAD_S]


def _bag(ws: list[dict]) -> set[str]:
    toks = [norm_token(w["text"]) for w in ws]
    toks = [t for t in toks if t]
    # "down range" in one transcript is "downrange" in the other
    return set(toks) | {a + b for a, b in pairwise(toks)}


def compare(words: list[dict], w0: int, w1: int, second: tuple[dict, ...] | list[dict]) -> dict[str, list]:
    """Disagreements between caption words w0..w1 and the second transcript around the same time:
    {"numbers": [...numbers only the captions have], "words": [...content words only the captions have]}."""
    span = words[w0 : w1 + 1]
    if not span or not second:
        return {"numbers": [], "words": []}
    near = _window(second, span[0]["start"], span[-1]["end"])
    if not near:
        return {"numbers": [], "words": []}
    theirs = set(numbers_in(" ".join(w["text"] for w in near)))
    ours = numbers_in(" ".join(w["text"] for w in span if not w.get("filler")), significant=True)
    bad_numbers = [n for n in dict.fromkeys(ours) if n not in theirs]
    ours_w = [w for w in span if not w.get("filler") and norm_token(w["text"])]
    a = [norm_token(w["text"]) for w in ours_w]
    b = [t for t in (norm_token(w["text"]) for w in near) if t]
    bag = _bag(near)
    bad_words: list[str] = []
    # words inside the bite that the two transcripts spell differently ("in though tanks" / "in the tank");
    # the bite's own edges are skipped because the second transcript's window runs past them
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag not in ("replace", "delete") or i1 == 0 or i2 == len(a) or i2 - i1 > 4 or j2 - j1 > 4:
            continue
        for k in range(i1, i2):
            t = a[k]
            if len(t) < 4 or not t.isalpha() or t in SKIP or t in bag:
                continue
            if any(difflib.SequenceMatcher(None, t, u).ratio() >= 0.75 for u in b[j1:j2]):
                continue
            bad_words.append(ours_w[k]["text"].strip(",.;:!?"))
    return {"numbers": bad_numbers, "words": bad_words}


def fmt_number(n: float) -> str:
    return f"{n:,.0f}" if float(n).is_integer() else f"{n:g}"
