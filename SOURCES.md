# Sources

Every outside input this repo uses or ships, with its licence and what it is used for. All three real
sources are NASA works. NASA's media guidelines
(https://www.nasa.gov/nasa-brand-center/images-and-media/, checked 2026-12-08) say NASA material is
generally not subject to copyright in the United States, should credit NASA as the source, and may be
used in a factual way that does not imply endorsement. The NASA insignia and logotype are not public domain.
No committed cut or frame includes NASA's logo slates (the cuts play only speech, and each video's closing
slate is never in a bite), and no card or end card uses the insignia. The NASA wordmark is visible where it is
painted on the X-59 aircraft in NASA's own footage, and the NASA logo is on a cap one speaker wears in the
Iceland video.

**No endorsement.** NASA did not make, review or endorse this tool or the cuts it makes. Every rendered
real-source cut carries "Video: NASA" on screen and a credit line on its end card that says NASA does
not endorse the edit (`brand.badge` and `brand.credit` in `examples/real/*/config.yaml`).

**What is committed and what isn't.** NASA's source videos are not committed. `scripts/fetch_real_inputs.sh`
downloads them from NASA's servers and checks each file's size and SHA-256 against the value recorded at first
retrieval. The only committed video is the static demo (`docs/demo/`): 540-pixel-wide copies of the rendered
cuts of those three videos, 6 clips of 27-40 s that play speech only, each with "Video: NASA" on screen and the
credit end card. Committed:

- text snapshots of the three stories (`examples/real/*/story.md`, with page furniture and press-contact
  names, phone numbers and emails removed);
- short caption excerpts used as test fixtures (`tests/fixtures/real/`);
- the model replies recorded from live runs (`examples/real/*/replay.json`);
- derived media made by `scripts/make_demo.sh` from the rendered cuts: `docs/demo.gif` (15 s of IM-1 cut
  a2-30), `docs/frames.png`, `docs/source-vs-cut.png` (one frame of NASA's video beside the same instant in
  the cut), and screenshots of the review page (`docs/review.png`, `docs/review-phone.png`, `docs/held.png`);
- terminal screenshots of the tool's own output when run on the IM-1 job (`docs/cli-run.png`,
  `docs/cli-crosscheck.png`, made by `scripts/make_terminal_shots.py`), and `docs/review-views.webp`
  (the review page, cropped from the screenshots above);
- the static demo in `docs/demo/` (made by `s2s publish`, see above) with each job's review page and captions;
- the second machine transcript of the IM-1 audio (`examples/real/im1/second.srt`, described under source 3);
- per-source job output in `docs/real/<source>/`: a review-page screenshot, four derived frames, the cuts'
  caption files (NASA's caption text, re-timed), plan, cut and edit-plan JSON, the novelty report and the post
  copy.

Every frame strip says under the frames that they are derived from NASA video and that NASA does not endorse the edits; the GIF ends on the end card's credit line, and every frame carries the "Video: NASA" tag. Titles,
cards, post copy and model-review findings in these files were written by a language model (qwen3.5:9b), not
by NASA, and are labelled that way.

## 1. X-59 Team Reflects on Completing First Flight

| | |
| --- | --- |
| Video | NASA ID `NHQ20251231ARMD01`, https://images.nasa.gov/details/NHQ20251231ARMD01 (file `~medium.mp4`, 1080x608, 79 s) |
| Captions | NASA's SRT for the same item (`NHQ20251231ARMD01.srt`), sentence case, no speaker labels |
| Creator | NASA Headquarters / NASA Armstrong Flight Research Center (AFRC video team), dated 2025-12-31 |
| Story | "NASA's X-59 Completes First Flight, Prepares for More Flight Testing", NASA, https://www.nasa.gov/centers-and-facilities/armstrong/nasas-x-59-completes-first-flight-prepares-for-more-flight-testing/ |
| Licence | US government work; NASA media guidelines above. No third-party "courtesy" credit in the item's metadata |
| Retrieved | 2026-12-08 |
| Used for | A real job (`examples/real/x59/`); the whole SRT as a test fixture (`tests/fixtures/real/x59.srt`) |

## 2. Artemis II Crew Geology Training in Iceland

| | |
| --- | --- |
| Video | NASA ID `jsc2025m000399_Artemis_II_Crew_Geology_Training_Iceland`, https://images.nasa.gov/details/jsc2025m000399_Artemis_II_Crew_Geology_Training_Iceland (file `~medium.mp4`, 1280x720, 3 min 14 s) |
| Captions | NASA's SRT for the same item; hand-typed, with typos and fragments |
| Creator | NASA Johnson Space Center (videographer Robert Markowitz per metadata), dated 2025-02-28 |
| Story | "NASA's Artemis II Crew Uses Iceland Terrain for Lunar Training", NASA Science, https://science.nasa.gov/missions/artemis/nasas-artemis-ii-crew-uses-iceland-terrain-for-lunar-training/ |
| Licence | US government work; NASA media guidelines above. CSA astronauts appear on camera; the video is NASA-produced. No "courtesy" credit in metadata |
| Retrieved | 2026-12-08 |
| Used for | A real job (`examples/real/iceland/`); the whole SRT as a test fixture (`tests/fixtures/real/iceland.srt`) |

## 3. NASA News Conference on Intuitive Machines' First Lunar Landing

| | |
| --- | --- |
| Video | NASA HQ, 2024-02-23, https://images.nasa.gov/details/NHQ_2024_0223_NASA%20News%20Conference%20on%20Intuitive%20Machines'%20First%20Lunar%20Landing ; the job uses 340-640 s of `~medium.mp4` |
| Captions | NASA's SRT for the item: live broadcast captions, ALL CAPS, `>>` at speaker changes |
| Creator | NASA Headquarters. Speakers include Intuitive Machines staff at a NASA briefing |
| Story | "NASA Tech Contributes to Soft Moon Landing, Agency Science Underway", NASA, https://www.nasa.gov/news-release/nasa-tech-contributes-to-soft-moon-landing-agency-science-underway/ |
| Licence | US government work; NASA media guidelines above. Images Intuitive Machines supplied and shown on screen during the briefing may be theirs: no frame showing them is committed |
| Retrieved | 2026-12-08 |
| Used for | A real job (`examples/real/im1/`); about 5 minutes of the SRT as a test fixture (`tests/fixtures/real/im1_full_excerpt.srt`) |

The IM-1 caption fixes in `examples/real/im1/config.yaml` were checked against a second machine transcript
of the same audio (whisper-large-v3-turbo through mlx-whisper, run locally on the 300 s clip, 2026-12-09).
That transcript is committed as `examples/real/im1/second.srt` (segment times; a speech transcript of NASA's
public-domain audio, with thousands separators changed to commas) and is used as the input to the tool's
caption cross-check (`captions.second_transcript`). It is a witness, not NASA's text: the captions that play
are still NASA's, with the fixes in the config. A 100 s excerpt is a test fixture
(`tests/fixtures/real/im1_second_excerpt.srt`). The whisper medium and small models, run on a 14 s stretch,
gave the same "25,000" as turbo.

## Synthetic demo

`s2s demo` draws its own footage and plays a tone for each word of a fictional interview. The people,
outlet and story in it are invented; nothing in it is a real source. Some older timed runs in
docs/results.md used fictional interviews voiced with macOS `say`; those inputs aren't committed.
