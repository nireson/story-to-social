# What the tool made from three real NASA sources

Each folder holds the output of one job, so the "lead with what the story left out" claim can be checked against
the story without running anything. Sources, licences and retrieval dates are in [SOURCES.md](../../SOURCES.md).
The videos and captions are NASA's (public domain); NASA did not make, review or endorse these edits.

In all three, the "story" is NASA's own release or feature, not news coverage. That is the published text that
exists for each video. Newsroom coverage works the same way, but these runs didn't use any.

**Who wrote what.** Soundbites and captions are the speakers' own words, from NASA's caption files (with the
caption fixes in `examples/real/*/config.yaml`; the IM-1 fixes were checked against a second machine
transcript, `examples/real/im1/second.srt`). Titles, subject tags, stat cards, post copy and the
model-review findings were written by qwen3.5:9b, running locally through Ollama on 2026-12-08. These files come
from replaying those recorded replies (`examples/real/*/replay.json`) with the current code. Frames are derived
from the rendered cuts.

## Files in each folder

| File | What it is |
| --- | --- |
| `review.jpg` | The whole review page the editor sees (posters in place of the video players) |
| `frames.jpg` | Four derived frames from the cuts, labelled |
| `novelty.md` | Every transcript sentence, labelled NEW, PART (partly in the story), COV (covered), QUOT (quoted) or `-` (too short to judge) |
| `plan.json`, `cuts/*.json` | The model's angles and cuts, with the editorial findings and held or ready status |
| `editplans/*.json` | Edit decisions: source in and out times, and each graphic's timing |
| `render/*.srt` | The burned-in captions of each cut |
| `social_copy.md` | Model-written post copy, with the credit line to post with it |

`im1/edited/` holds the one cut changed by hand (see below): its hook was extended and its stat card and post copy
were put back with a corrected number. Everything else here is the tool's output from the recorded replies.

## Story vs. cut

| Source | The story leads with | The cut opens on | Not in the story? |
| --- | --- | --- | --- |
| IM-1 news conference | "The lander is healthy, collecting solar power, and transmitting data back..." | a1: "And caught a foot in the surface and the lander has tipped like this." (Steve Altemus, CEO, Intuitive Machines) | Labelled NEW (u025). No form of "tip" appears in the story text. The cut is held: it opens on "And" |
| IM-1, same job | (same) | a2, after the editor's fix: "We were traveling 25,000 miles per hour, and we came down, and touched down at about 6 miles per hour..." | Labelled PART (u006). The story says "soft landing" but gives neither speed |
| X-59 first flight | "...took to the skies for the first time Oct. 28, marking a historic moment..." | "To go prove a concept that at one point people doubted could be done." | Labelled NEW (u009). "doubted" is not in the story. The third bite, "I knew the team had my back" (u003), is also NEW |
| Artemis II in Iceland | Scene-setting, then quotes from Cindy Evans, Trevor Graff, Angela Garcia and Kelsey Young | a2: "We'll make observations from orbit, and we have a whole new set of science questions..." | Labelled NEW (u003). a1 is weaker: its opener (u009) is labelled PART, and two of its five bites are COV |

**A line the story already used, skipped.** The Iceland feature quotes Angela Garcia: "There's really
transformational science that we can learn by getting boots back on the Moon...". She says it on camera too. The
novelty pass labels it QUOT (u023 in `iceland/novelty.md`), and neither cut plays it. The lines around it that the
story left out, "three big pillars of why we are going back to the moon" (u021) and "inspiration, national posture
and science" (u022), are labelled NEW and PART, and cut a2 uses both.

## Held cuts, with the speaker's words

| Cut | Why it is held (rule check) | What the speaker said |
| --- | --- | --- |
| IM-1 a1 "The Tipped Lander Explained" | The hook opens on "And", which depends on the sentence before it, and the cut leaves that sentence out | "About two miles per hour this way. And caught a foot in the surface and the lander has tipped like this." |
| IM-1 a2 "The Speed Drop" (as the model planned it) | The hook stops at "and we came down,", and the next bite opens on "That", which now points back at the wrong words | "...and we came down, and touched down at about 6 miles per hour with down range in traverse of about 2 miles per hour. That is walking speed..." |
| Iceland a2 "The Science Mission" | A bite starts mid-sentence and drops "the bottom of that ten meters," which limits the claim | "And you come down just to the bottom of that ten meters, can everybody start to see maybe softball sized like..." |

## What went wrong, and what was done

- **IM-1 captions had the wrong speed (found 2026-12-09, after the first version of this repo).** NASA's live
  caption says "WE WERE TRAVELING 5,000MILES PER HOUR". Three whisper models (large-v3-turbo, medium, small) all
  hear "25,000 miles an hour", and 25,000 mph is about Earth escape speed, which fits "traveling ... and we came
  down". The first version of this repo had shown "5,000 mph" on its hero stat card, because my caption checks
  only looked at the phrases I was fixing. Now `captions.second_transcript` compares every spoken bite with a
  second transcript, and a number it lacks holds the cut: `uv run s2s run ... --config
  examples/real/im1/config.before-crosscheck.yaml --no-render` shows the hold (screenshot: `docs/cli-crosscheck.png`).
  I have not listened to the tape myself; the fix in `examples/real/im1/config.yaml` rests on the three models agreeing and on
  the physics, and says so. Two more NASA mis-hearings in the held a1 cut were fixed the same way: "residuals in
  though tanks" is "in the tank" and "that was still a telemetry" is "stale telemetry". The tool warned on
  "though" and did not catch "a telemetry"; it also warns on "that" in "so that solar arrays", where the two
  transcripts disagree and NASA's "arrays" is probably the right one (not changed).
- **What I wrote by hand after that.** The model had written a stat card and post copy with "5,000 mph". With the
  corrected captions the tool dropped the card (its number was no longer in the cited line) and flagged the post
  copy. In `im1/edited/` I put the card back as "25,000 mph / to about 6 mph" and changed the post copy's
  "5,000" to "25,000". Those two edits are mine, not the model's. The unedited job in `im1/` has no stat card
  on a2 and still carries the model's "5,000 mph" post copy (`im1/social_copy.md`), flagged by the tool.
- **IM-1 a2 said the speed was walking speed.** The model cut the hook after "and we came down," and followed it
  with "That is walking speed". At first the rules only noted that the bite ended mid-sentence, and the cut was
  marked ready. Now a bite that stops mid-sentence, followed by a bite that opens by pointing back ("That",
  "This", "It"), is held (test: `test_bite_cut_short_before_a_pointing_back_next_bite_is_held`). Then I made an
  editor's fix by hand in `im1/edited/`: I extended the hook to the end of the speaker's sentence and rechecked.
  The README GIF is that fixed cut. `scripts/make_demo.sh` applies the same fix, so it can be reproduced.
- **IM-1 stat card put "about" on the wrong number.** The speaker said "5,000 miles per hour" (as captioned at
  the time) and "about 6 miles per hour". The code that restores a dropped qualifier turned the card into
  "~5,000 mph / to 6 mph". It now puts the qualifier on the number that was the estimate: "to about 6 mph".
- **IM-1 post copy goes beyond the speaker.** "NASA says lander is healthy. CEO Steve Altemus admits it actually
  tipped over..." The model review flags it ("states 'NASA says'... not mentioned by the speaker"). It stays in
  `social_copy.md` as written, under a "written by a language model" header, for an editor to fix.
- **Iceland a1's subject tag "Artemis II South Pole Prep"** draws on a line marked unclear in NASA's hand-typed
  captions ("analog on Artemis will visit the lunar south pole"). The story never mentions the south pole. The
  card check did not catch this; it is a known gap.
- **Iceland crop (fixed 2026-12-09).** The first version's centre crop cut NASA's burned-in "Kelsey Young, Lunar
  Science Lead for Artemis II" name tag in half. Each of NASA's four name tags is wider than a 9:16 slice, so no
  crop position keeps one whole. `render.burned_in` now lists the spans where they show (found by eye, frame by
  frame; the tool doesn't detect them), and those stretches render the whole picture over a blurred fill with no
  punch-in (see `iceland/frames.jpg`, second frame; test `tests/test_burned_in_and_crosscheck.py`). The cost: a
  whole item is rendered that way if any of it overlaps a span, so Kelsey Young's 6.5 s bite is letterboxed
  although her tag is up for the first 0.75 s of it.
- **X-59 hook is a fragment.** "To go prove a concept..." starts mid-thought. The
  dependent-opener check looks for "And/But/So"-style openers, not an infinitive, so it didn't flag it. The
  identity check now holds the subject card "Pilot Nils Larson" that an earlier live run wrote; no config names
  this speaker.
