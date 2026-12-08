#!/usr/bin/env bash
# Regenerate the README media from the offline demo (synthetic footage, replayed model replies):
#   docs/demo.gif    the first cut playing, as posted
#   docs/frames.png  four frames: title card, name tag, stat card, a held cut's review band
#   docs/review.png  the top of the review page
# Needs uv, ffmpeg and Chrome/Chromium (set CHROME=/path/to/chrome if it isn't found).
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT

uv run s2s demo --fresh --replay examples/replay_demo.json --out "$OUT" -q
JOB="$OUT/job"
R="$JOB/render"
mkdir -p docs

# GIF: the first cut, 360 px wide, 12 fps, one shared palette
ffmpeg -v error -y -i "$R/a1-20_9x16.mp4" \
  -vf "fps=12,scale=360:-2:flags=lanczos,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle" \
  docs/demo.gif

# frame strip; times come from the edit plans so the cards are on screen
t() { uv run python -c "import json,sys;g=[x for x in json.load(open(sys.argv[1]))['graphics'] if x['type']==sys.argv[2]];print(round((g[0]['t0']+g[0]['t1'])/2,2))" "$1" "$2"; }
T_HOOK=$(t "$JOB/editplans/a1-20_9x16.json" hook_text)
T_NAME=$(t "$JOB/editplans/a1-20_9x16.json" lower_third)
T_STAT=$(t "$JOB/editplans/a1-20_9x16.json" stat)
T_HELD=$(t "$JOB/editplans/a2-20_9x16.json" stat)
i=0
for spec in "a1-20:$T_HOOK" "a1-20:$T_NAME" "a1-20:$T_STAT" "a2-20:$T_HELD"; do
  ffmpeg -v error -y -ss "${spec#*:}" -i "$R/${spec%%:*}_9x16.mp4" -frames:v 1 -vf scale=405:-2 "$OUT/f$i.png"
  i=$((i + 1))
done
ffmpeg -v error -y -i "$OUT/f0.png" -i "$OUT/f1.png" -i "$OUT/f2.png" -i "$OUT/f3.png" \
  -filter_complex "[0][1][2][3]hstack=4,pad=iw+30:ih:15:0:color=0xf4f3ef" docs/frames.png

# review page screenshot
CHROME="${CHROME:-}"
for c in "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" "$(command -v chromium || true)" \
         "$(command -v chromium-browser || true)" "$(command -v google-chrome || true)"; do
  if [ -z "$CHROME" ] && [ -n "$c" ] && [ -x "$c" ]; then CHROME="$c"; fi
done
if [ -n "$CHROME" ]; then
  "$CHROME" --headless=new --hide-scrollbars --force-device-scale-factor=1 --window-size=1280,1720 \
    --screenshot="$OUT/review.png" "file://$JOB/review.html" 2>/dev/null
  ffmpeg -v error -y -i "$OUT/review.png" -compression_level 9 docs/review.png
else
  echo "Chrome/Chromium not found: skipped docs/review.png (set CHROME=...)" >&2
fi
ls -la docs/demo.gif docs/frames.png docs/review.png 2>/dev/null
