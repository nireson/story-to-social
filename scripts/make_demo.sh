#!/usr/bin/env bash
# Regenerate the README media from the offline demo (synthetic footage, replayed model replies):
#   docs/demo.gif    the first cut as posted: title card, name tag, the first two bites, then the end card
#   docs/frames.png  five labelled frames: title card, name tag, stat card, end card, a held cut
#   docs/review.png  the top of the review page
#   docs/held.png    the held cut's card: why it is held, the findings, the approve command
# Needs uv, ffmpeg and Chrome/Chromium (set CHROME=/path/to/chrome if it isn't found).
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT

# run from inside the temp folder so the page prints the job path as a user would see it (demo-output/job)
(cd "$OUT" && uv run --project "$REPO" s2s demo --replay "$REPO/examples/replay_demo.json" -q)
JOB="$OUT/demo-output/job"
R="$JOB/render"
cd "$REPO"
mkdir -p docs

# GIF: the first cut's opening bites (from 0.4 s, so the first frame already has a caption under the title), cut at the end of a bite (never mid-sentence), a short dissolve into
# its end card; 360 px wide, 12 fps, one shared palette
read -r CUT_AT END_AT DUR <<<"$(uv run --project "$REPO" python - "$JOB/editplans/a1-20_9x16.json" <<'PY'
import json, sys
p = json.load(open(sys.argv[1]))
clips = [c for c in p["clips"] if c["kind"] == "sot"]
# the end of the second bite, so the GIF finishes on a complete sentence
cut = max(c["record_out"] for c in clips if c["beat"] <= 1)
end = next(g for g in p["graphics"] if g["type"] == "end_card")
print(f"{cut:.3f} {end['t0']:.3f} {p['duration']:.3f}")
PY
)"
TAIL=$(echo "$DUR - $END_AT" | bc)
ffmpeg -v error -y -i "$R/a1-20_9x16.mp4" -filter_complex \
  "[0:v]trim=0.4:$CUT_AT,setpts=PTS-STARTPTS[a];[0:v]trim=start=$END_AT,setpts=PTS-STARTPTS[b];[a][b]xfade=transition=fade:duration=0.3:offset=$(echo "$CUT_AT - 0.7" | bc),fps=12,scale=360:-2:flags=lanczos,split[x][y];[x]palettegen=max_colors=96:stats_mode=diff[p];[y][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle" \
  docs/demo.gif
echo "demo.gif: ${CUT_AT}s of the cut + ${TAIL}s end card"

# labelled frame strip; times come from the edit plans so each graphic is on screen
uv run python - "$JOB" "$OUT" <<'PY'
import json, subprocess, sys
from pathlib import Path
from PIL import Image, ImageDraw
from story_to_social.graphics import font

job, out = Path(sys.argv[1]), Path(sys.argv[2])
def mid(cut, kind):
    g = [x for x in json.loads((job / "editplans" / f"{cut}_9x16.json").read_text())["graphics"] if x["type"] == kind]
    return round((g[0]["t0"] + g[0]["t1"]) / 2, 2)
shots = [("a1-20", "hook_text", "Title card"), ("a1-20", "lower_third", "Name tag"), ("a1-20", "stat", "Stat card"),
         ("a1-20", "end_card", "End card"), ("a2-20", "hook_text", "Held for review")]
W, H, gut, lab = 324, 576, 18, 46
strip = Image.new("RGB", (len(shots) * (W + gut) + gut, H + gut + lab), (244, 243, 239))
d = ImageDraw.Draw(strip)
f = font(20, "", "bold")
for i, (cut, kind, label) in enumerate(shots):
    png = out / f"f{i}.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(mid(cut, kind)), "-i", str(job / "render" / f"{cut}_9x16.mp4"),
                    "-frames:v", "1", "-vf", f"scale={W}:{H}", str(png)], check=True)
    x = gut + i * (W + gut)
    frame = Image.open(png).convert("RGB")
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), radius=18, fill=255)
    strip.paste(frame, (x, gut), mask)
    tw = d.textlength(label, font=f)
    d.text((x + (W - tw) / 2, gut + H + 10), label, font=f, fill=(60, 60, 66))
strip.save("docs/frames.png", optimize=True)
PY

# review page screenshot: a copy with posters in place of the video players (no player controls or
# loading spinner over the footage in a still image)
CHROME="${CHROME:-}"
for c in "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" "$(command -v chromium || true)" \
         "$(command -v chromium-browser || true)" "$(command -v google-chrome || true)"; do
  if [ -z "$CHROME" ] && [ -n "$c" ] && [ -x "$c" ]; then CHROME="$c"; fi
done
if [ -n "$CHROME" ]; then
  SHOT="$JOB/_shot.html"
  sed 's#</html>#<script>document.querySelectorAll("video").forEach(function(v){var i=new Image();i.src=v.getAttribute("poster");i.style.cssText="width:100%;aspect-ratio:9/16;object-fit:cover;border-radius:12px;display:block";v.replaceWith(i)})</script></html>#' \
    "$JOB/review.html" > "$SHOT"
  # measure in the page itself (a DOM dump with the answer in the title), then shoot exactly that height
  measure() {  # $1 = page, $2 = JS expression for the height in px
    sed "s#</html>#<script>document.title='H'+Math.ceil($2)</script></html>#" "$1" > "$1.m.html"
    "$CHROME" --headless=new --window-size=1280,900 --virtual-time-budget=4000 --dump-dom "file://$1.m.html" \
      2>/dev/null | sed -n 's/.*<title>H\([0-9]*\)<\/title>.*/\1/p' | head -1
  }
  # the top of the page down to the end of the first (ready) cut
  H=$(measure "$SHOT" 'document.querySelectorAll(".cut")[0].getBoundingClientRect().bottom+28')
  "$CHROME" --headless=new --hide-scrollbars --force-device-scale-factor=1 --window-size=1280,"${H:-1760}" \
    --virtual-time-budget=4000 --screenshot="$OUT/review.png" "file://$SHOT" 2>/dev/null
  ffmpeg -v error -y -i "$OUT/review.png" -compression_level 9 docs/review.png
  # the held cut on its own, with an even margin: why it is held, the findings and the approve command
  HELD="$JOB/_held.html"
  sed 's#</html>#<script>var c=document.getElementById("cut-a2-20");document.querySelectorAll(".wrap>*").forEach(function(e){if(e!==c)e.style.display="none"});c.querySelectorAll(".tbl,.gfx,.social,details").forEach(function(e){e.style.display="none"});document.body.style.padding="24px 0";document.body.style.margin="0";c.style.marginTop="0"</script></html>#' \
    "$SHOT" > "$HELD"
  H=$(measure "$HELD" 'document.getElementById("cut-a2-20").getBoundingClientRect().bottom+24')
  "$CHROME" --headless=new --hide-scrollbars --force-device-scale-factor=1 --window-size=1280,"${H:-800}" \
    --virtual-time-budget=4000 --screenshot="$OUT/held.png" "file://$HELD" 2>/dev/null
  ffmpeg -v error -y -i "$OUT/held.png" -compression_level 9 docs/held.png
else
  echo "Chrome/Chromium not found: skipped docs/review.png (set CHROME=...)" >&2
fi
ls -la docs/demo.gif docs/frames.png docs/review.png docs/held.png 2>/dev/null
