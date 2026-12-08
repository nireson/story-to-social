# Editorial checks and approvals

Every planned cut goes through two passes before it renders:

1. **Rules** (`editorial.py`) catch the mechanical failures every time.
2. **A standards-editor model pass** (optional; `prompts/review.md`) reads each cut as viewers will hear and
   read it, with the original context around every soundbite and the text of every cited source.

Any `block` holds the cut: it still renders, but with a small "Editorial review" tag in the corner, and
`social_copy.md` marks it "do not post until approved".

## What blocks a cut

- A soundbite that ends right before a negation or qualifier from the same speaker without a full stop
  (`...the start date is safe` | `unless we miss the hiring target`).
- A soundbite that starts right after a negation or condition (`[not] safe for the March start`).
- A soundbite that cuts a number in half.
- Numbers on screen or in VO that don't appear in the sources the planner cited. Rounding within 1.5% is a
  warning, not a block.
- A title card whose wording drifts from its source: a fact-changing word the source doesn't use
  (*early, every, all, never, banned, cancelled, first, only...*). On other graphics this is a warning.
- Anything the standards-editor model marks `block` (meaning, fact, attribution, fairness, legal).

## Warnings (shown, not blocking)

Mid-sentence starts or ends, bites played out of the order they were said, the speaker's next sentence
starting with *but/however/unless*, the hook already being in the published story, reporter-voiced
soundbites, and the model review not running.

## Handling a hold

1. Open `review.html`. Each issue names the beat and a suggested fix.
2. Prefer fixing over approving: edit `cuts/<id>.json` (`w0`/`w1` are word indices into
   `analysis/words.json`), then `s2s recheck <job>` and `s2s render <job> --cuts <id>`.
3. If the flag is a false positive: `s2s approve <job> <cut> --by NAME --note "checked context"`, then
   re-render. The approval stores a fingerprint of every word on air and on screen; any later edit to the
   cut clears it.

## Planning rules the model is held to

The planner prompt (`prompts/plan.md`) asks for these, and plan validation enforces the checkable ones with
repair rounds (the errors go back to the model, which returns a corrected plan):

- soundbites reference transcript units by id, with optional exact `start_at`/`end_at` words;
- units in one bite are consecutive and from one speaker;
- every on-screen fact and VO line cites a story sentence or transcript unit, and its numbers appear there;
- the cut lands within the duration tolerance of its target;
- no VO in formats that don't use it;
- the last bite finishes a sentence (it is extended up to 3 s, or trimmed back to a phrase end).

A graphic that fails is dropped rather than failing the cut. If no model cut survives, the rules-only planner
takes over and the review page says so.
