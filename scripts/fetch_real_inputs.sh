#!/usr/bin/env bash
# Download the real, public-domain inputs the examples/real/ jobs run on (NASA videos and NASA's own caption
# files; see SOURCES.md). Footage is not committed: this script fetches it reproducibly into inputs/real/,
# which git ignores, and checks every file against the size and SHA-256 recorded when it was first fetched.
#
#   scripts/fetch_real_inputs.sh            all three sources (about 175 MB)
#   scripts/fetch_real_inputs.sh x59        one source: x59 | iceland | im1
#
# The published stories are committed as text snapshots in examples/real/<source>/story.md, so a page that
# changes later doesn't change the result.
# Needs curl, ffmpeg and uv. Set OUT=... to fetch somewhere else.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${OUT:-$REPO/inputs/real}"
AV="https://images-assets.nasa.gov/video"

sha() { shasum -a 256 "$1" | cut -d' ' -f1; }

check() { # file, expected sha256 (empty = skip), min bytes
  local f="$1" want="$2" min="$3" size
  size=$(wc -c <"$f" | tr -d ' ')
  if [ "$size" -lt "$min" ]; then
    echo "error: $f is $size bytes, expected at least $min (truncated download?)" >&2
    exit 1
  fi
  if [ -n "$want" ] && [ "$(sha "$f")" != "$want" ]; then
    echo "error: $f does not match the recorded SHA-256 ($want). NASA may have replaced the file;" >&2
    echo "       results in docs/results.md were produced with the recorded version." >&2
    exit 1
  fi
  echo "ok  $f ($(( size / 1024 )) KB)"
}

get() { # url, dest, sha256, min bytes
  if [ -f "$2" ] && { [ -z "$3" ] || [ "$(sha "$2")" = "$3" ]; }; then
    echo "ok  $2 (already here)"
    return
  fi
  curl -fsSL --retry 3 -o "$2.part" "$1"
  mv "$2.part" "$2"
  check "$2" "$3" "$4"
}

x59() { # X-59 Team Reflects on Completing First Flight (NASA HQ / Armstrong, 2025-12-31), 79 s
  local d="$OUT/x59" id="NHQ20251231ARMD01"
  mkdir -p "$d"
  get "$AV/$id/$id~medium.mp4" "$d/x59.mp4" fe8365980d360b0ee1a68e73112138630cf8af77097924de967cb02fae2f1754 20000000
  get "$AV/$id/$id.srt" "$d/x59.srt" 471cc33217438cf04d2fae567e2956c2fd2a92f51c8c32737683a8bb5fc67e9d 2000
}

iceland() { # Artemis II Crew Geology Training in Iceland (NASA Johnson, 2025-02-28), 3 min 14 s
  local d="$OUT/iceland" id="jsc2025m000399_Artemis_II_Crew_Geology_Training_Iceland"
  mkdir -p "$d"
  get "$AV/$id/$id~medium.mp4" "$d/iceland.mp4" a683d529932dee30ce59a8981e526f7ddcf8d146fab18ecad1493f320edfe301 50000000
  get "$AV/$id/$id.srt" "$d/iceland.srt" 5d07457d5d2fa31644cfd8c5b582d333bb79fea0c27cc02d4ff86e4730032f70 4000
}

im1() { # NASA News Conference on Intuitive Machines' First Lunar Landing (NASA HQ, 2024-02-23): 340-640 s
  local d="$OUT/im1" id="NHQ_2024_0223_NASA%20News%20Conference%20on%20Intuitive%20Machines'%20First%20Lunar%20Landing"
  mkdir -p "$d"
  get "$AV/$id/$id.srt" "$d/im1_full.srt" e5a811064e130c74d8533a5546b0387043c16beb2891cc1d558b99d879294801 100000
  if [ ! -f "$d/im1.mp4" ]; then
    # ffmpeg reads only this 5-minute range of the hour-long file (about 90 MB). A stream copy can't be
    # hashed reliably across ffmpeg versions, so the check is on length instead.
    ffmpeg -nostdin -loglevel error -ss 340 -i "$AV/$id/$id~medium.mp4" -t 300 -c copy "$d/im1.mp4.part.mp4"
    mv "$d/im1.mp4.part.mp4" "$d/im1.mp4"
  fi
  local dur
  dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$d/im1.mp4")
  awk -v d="$dur" 'BEGIN { exit !(d > 295 && d < 305) }' || { echo "error: im1.mp4 is ${dur}s, expected about 300" >&2; exit 1; }
  echo "ok  $d/im1.mp4 (${dur%.*} s)"
  # the captions cover the whole conference: shift them by -340 s and keep only what the clip holds,
  # measured on the clip itself (a stream copy can come out a fraction of a second short of 300 s)
  uv run --project "$REPO" s2s trim-captions "$d/im1_full.srt" "$d/im1.srt" --start 340 --video "$d/im1.mp4"
}

which="${1:-all}"
case "$which" in
  x59) x59 ;;
  iceland) iceland ;;
  im1) im1 ;;
  all) x59; iceland; im1 ;;
  *) echo "usage: $0 [x59|iceland|im1|all]" >&2; exit 2 ;;
esac
echo "inputs in $OUT; run commands are in examples/real/README.md"
