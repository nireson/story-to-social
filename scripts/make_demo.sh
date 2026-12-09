#!/usr/bin/env bash
# Regenerate the README media and the per-source artefacts in docs/real/ from the three real NASA jobs.
#
# Everything here is real footage: NASA's public-domain videos and captions (fetched by
# scripts/fetch_real_inputs.sh, not committed) and NASA's published stories (examples/real/*/story.md). The
# model's part (novelty labels, plan, cards, post copy, review) is replayed from the replies recorded on a live
# claude-sonnet-5-5 run of 2026-12-09 (examples/real/*/replay.json; the earlier qwen3.5:9b replies are kept as
# replay.qwen3.5-9b.json), so this needs no model or key and gives the same cuts every time.
#
#   scripts/make_demo.sh
#
# Steps:
#   1. fetch any missing inputs (about 175 MB, SHA-256 checked)
#   2. run the three jobs from the recorded replies into jobs/replay-{x59,iceland,im1}/
#   3. (no hand edits: the tool held IM-1 cut a2-30 and that is shown as it is)
#   4. draw the media (scripts/make_demo_media.py): docs/demo.gif, docs/frames.jpg, docs/source-vs-cut.jpg,
#      docs/review.png, docs/held.png, and docs/real/<source>/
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

uv run python scripts/make_demo_media.py

# the static demo: landing page, review pages and web-sized playable cuts (opens from disk; fits GitHub Pages)
rm -rf docs/demo
uv run s2s publish docs/demo x59=jobs/replay-x59 iceland=jobs/replay-iceland im1=jobs/replay-im1 -q \
  --intro "Three NASA videos, each cut into vertical social clips that lead with what NASA's own story left out. Open a review page to play the cuts, see which lines the story already used, and why some cuts are held." \
  --note "Video, captions and stories are NASA's (public domain). NASA did not make, review or endorse these edits." \
  --note "Titles, subject tags, stat cards, post copy and the one-line summaries were written by Claude (claude-sonnet-5-5) on a live run on 2026-12-09 and replayed here from the recorded replies; nothing was edited by hand. IM-1 cut a2 is held by the tool and left held. The earlier local-model (qwen3.5:9b) results are in docs/results.md." \
  --note "Playable copies are 540 pixels wide to keep the page light; the tool renders 1080 x 1920." \
  --credit "Video and captions: NASA (X-59 first flight, Armstrong Flight Research Center; Artemis II geology training, Johnson Space Center; IM-1 news conference, Feb. 23, 2024). Cut by story-to-social."
