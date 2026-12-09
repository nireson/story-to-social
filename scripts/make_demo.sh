#!/usr/bin/env bash
# Regenerate the README media and the per-source artefacts in docs/real/ from the three real NASA jobs.
#
# Everything here is real footage: NASA's public-domain videos and captions (fetched by
# scripts/fetch_real_inputs.sh, not committed) and NASA's published stories (examples/real/*/story.md). The
# model's part (novelty labels, plan, cards, post copy, review) is replayed from the replies recorded on a live
# qwen3.5:9b run (examples/real/*/replay.json), so this needs no model and gives the same cuts every time.
#
#   scripts/make_demo.sh
#
# Steps:
#   1. fetch any missing inputs (about 175 MB, SHA-256 checked)
#   2. run the three jobs from the recorded replies into jobs/replay-{x59,iceland,im1}/
#   3. the one hand edit, in jobs/edited-im1/: the tool held IM-1 cut a2-30 because its hook stopped at
#      "and we came down," and the next bite opens "That is walking speed". An editor's fix is to let the
#      hook run to the end of the speaker's sentence ("...touched down at about 6 miles per hour with down
#      range in traverse of about 2 miles per hour."), recheck and re-render. The model's "5,000 mph" stat card
#      was dropped by the caption cross-check (the speaker said 25,000); the card and the post copy's number
#      are restored by hand with the corrected figure. Nothing else is changed by hand
#   4. draw the media (scripts/make_demo_media.py): docs/demo.gif, docs/frames.png, docs/source-vs-cut.png,
#      docs/review.png, docs/review-phone.png, docs/held.png, and docs/real/<source>/
#   5. build the static demo in docs/demo/ (s2s publish: web-sized cuts, review pages, landing page)
#
# Needs uv, ffmpeg and Chrome/Chromium (set CHROME=/path/to/chrome if it isn't found). The phone-width
# screenshot uses Playwright's chrome-headless-shell if it is installed (desktop Chrome won't open a window
# narrower than about 500 px); set HEADLESS_SHELL=/path to point at one.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"

for s in x59 iceland im1; do
  [ -f "inputs/real/$s/$s.mp4" ] && [ -f "inputs/real/$s/$s.srt" ] || scripts/fetch_real_inputs.sh "$s"
done

for s in x59 iceland im1; do
  rm -rf "jobs/replay-$s"
  uv run s2s run --video "inputs/real/$s/$s.mp4" --transcript "inputs/real/$s/$s.srt" \
    --story "examples/real/$s/story.md" --config "examples/real/$s/config.yaml" \
    --replay "examples/real/$s/replay.json" --job "jobs/replay-$s" -q
done

# the editor's fix to IM-1 a2-30 (step 3 above), on a copy so jobs/replay-im1 stays exactly as the tool left it
rm -rf jobs/edited-im1
cp -R jobs/replay-im1 jobs/edited-im1
uv run python - <<'PY'
import json
from pathlib import Path

job = Path("jobs/edited-im1")
words = json.loads((job / "analysis/words.json").read_text())
words = words["words"] if isinstance(words, dict) else words
units = {u["id"]: u for u in json.loads((job / "analysis/units.json").read_text())}
p = job / "cuts/a2-30.json"
cut = json.loads(p.read_text())
hook = cut["beats"][0]
assert hook["units"] == ["u006"] and words[hook["w1"]]["text"] == "down,", "the recorded plan changed; update this fix"
hook["w1"] = units["u006"]["w1"]  # the end of the speaker's sentence: "...about 2 miles per hour."
hook["text"] = " ".join(w["text"] for w in words[hook["w0"] : hook["w1"] + 1])
hook.pop("hook_trimmed", None)
# The model's stat card and post copy say "5,000 mph", from NASA's live caption. The cross-check against a second
# transcript caught that (the speaker said 25,000; see examples/real/im1/config.yaml) and the tool dropped the
# card. These two lines are written by hand, not by the model: the card is put back with the corrected number
# and the post copy's number is corrected. Both are disclosed in docs/real/README.md.
cut["overlays"].insert(
    1, {"type": "stat", "beat": 0, "value": "25,000 mph", "label": "to about 6 mph", "sources": ["u006"]}
)
cut["social"]["caption"] = cut["social"]["caption"].replace("5,000 mph", "25,000 mph")
# the model's one-line "why" repeated the mis-heard number and was garbled; replaced by hand
cut["why"] = "Shows the touchdown at about 6 mph after a 25,000 mph approach, figures the story does not give. (Why-line rewritten by hand: the model's version carried a mis-heard 5,000 mph.)"
p.write_text(json.dumps(cut, indent=1, ensure_ascii=False))
print("edited a2-30 hook:", hook["text"])
PY
uv run s2s recheck jobs/edited-im1 --replay examples/real/im1/replay.json
uv run s2s render jobs/edited-im1 --cuts a2-30

uv run python scripts/make_demo_media.py

# the static demo: landing page, review pages and web-sized playable cuts (opens from disk; fits GitHub Pages)
rm -rf docs/demo
uv run s2s publish docs/demo x59=jobs/replay-x59 iceland=jobs/replay-iceland im1=jobs/edited-im1 -q \
  --intro "Three NASA videos, each cut into vertical social clips that lead with what NASA's own story left out. Open a review page to play the cuts, see which lines the story already used, and why some cuts are held." \
  --note "Video, captions and stories are NASA's (public domain). NASA did not make, review or endorse these edits." \
  --note "Titles, subject tags, stat cards, post copy and the one-line summaries were written by a local language model (qwen3.5:9b) on a recorded run and replayed here. The IM-1 cut a2 was fixed by hand (its hook was extended, its stat card was put back with a corrected number, and its summary line was rewritten; the model had mis-heard the number, see docs/real/README.md); both are described in docs/real/README.md." \
  --note "Playable copies are 540 pixels wide to keep the page light; the tool renders 1080 x 1920." \
  --credit "Video and captions: NASA (X-59 first flight, Armstrong Flight Research Center; Artemis II geology training, Johnson Space Center; IM-1 news conference, Feb. 23, 2024). Cut by story-to-social."
