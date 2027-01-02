# Edith pre-event match compiler

Batches 18–20 compile approved event profile choices into reciprocal badge introductions.
Run from the Edith repository root with Python 3.10+ and the standard library.

```powershell
uv run --offline --no-project python -m matches compile matches/example.json
uv run --offline --no-project python -m matches rehearse
uv run --offline --no-project python -m unittest discover -s matches -v
```

Without uv, use the same commands starting at `python`. The compile command writes
versioned JSON to stdout. Invalid input exits with code 2 and writes a safe error to stderr.

## Input and privacy

Use the [example roster](example.json) as a template. The root has `event_id`,
`attendees` (up to 500), and `speakers` (up to 100). Each person needs an opaque
`id`, a catalog `role`, explicit Boolean `enabled`, and `availability`. Use
event-scoped identifiers allocated independently of personal data with the form
shown in the example. Identifier prefixes are `e-`, `a-`, and `s-`, followed by
one of `a` through `f` and five lowercase hexadecimal digits.
Event IDs also accept the venue's lowercase event slugs. Attendee IDs also
accept exactly 32 lowercase hexadecimal digits, including venue assignment IDs.
Both attendee formats can appear in the same roster. IDs are preserved exactly.
Speaker IDs use the catalog example format.

The [catalog](compiler.py) defines the role, slot and topic vocabulary. Optional
signal fields are `offers`, `wants`, `strategy`, `sells`, `buys`, `skills`,
`needs_skills`, `interests`, and `objectives`. Each accepts up to eight distinct
approved topic keys. Omitted fields supply no evidence. Register these as
event-approved choices. The event service can curate the catalog when adding
new event topics.

Project registrations into this contract before calling the compiler. Keep
names and contact details in the event service. The compiler rejects extra keys,
arbitrary text, duplicate JSON keys (CLI), malformed IDs and unknown choices
without printing submitted values. It emits roles, approved offers and wants,
evidence, and starters built from catalog text. Tests exercise email and URL
injection, a phone number in an ID, invisible Unicode, and malformed JSON.

## Ranking and badge handoff

A peer pair needs two enabled profiles, a shared availability slot, and relevant
evidence in both directions. Speaker suggestions require the attendee and
speaker to be enabled, overlap in availability, and have evidence in the attendee
direction. Each category contributes its full weight once when it has an exact
catalog match. Weights follow the Edith brief.

| Signal | Weight |
| --- | ---: |
| Viewer wants and other offers | 30 |
| Shared strategy | 20 |
| Viewer buys and other sells | 15 |
| Viewer needs skills and other has skills | 15 |
| Shared availability | 10 |
| Shared interests | 5 |
| Shared objectives | 5 |

A peer with no direct evidence can still help another attendee. In that case
the first complementary offer adds 15 points or a matching sale or skill adds
10. Shared availability alone never qualifies. This fallback is for peer
introductions only. It never adds a second bonus to a direct match.

An attendee can supply optional local `topic_text` descriptions keyed by
the existing signal fields. The compiler recognises exact catalog phrases
in non-negated clauses and prefers explicit structured tags. Only catalog
keys leave the parser. This is conservative phrase matching.

Peer selection gives each attendee at most one new peer per round for ten
rounds. It prefers pairs with fewer combined selections, then stronger minimum
directional score, then higher combined score, then opaque IDs. This is a greedy
allocation, so sparse profiles and competing edges can leave open slots. Each
side receives the same event-snapshot pair symbol and four-digit code, plus a
starter based on its highest-weight matching evidence. The code is a visual
cue for an introduction. Edith's meeting and consent protocol handles confirmation.
Codes can change when the roster changes. Distribute both sides from the same
published snapshot.

The output includes `schema_version`, `event_id`, `packages`, and aggregate
`stats`. The server should deliver only the intended attendee's package as
part of existing badge provisioning. Each package contains `attendee_id`,
`peers` (up to ten), and `speakers` (up to two). Opted-out attendees have
empty lists and never appear as peers. The example gives the founder a starter
about customer interviews and the researcher one about pricing experiments.

### Load a compact badge

Use the current event ID and the venue's 32-digit assignment IDs in the roster.
Use the same roster file for each badge in the event. Select only profiles with
permission to receive introductions. After issuing the badge's name card, run
the following from the repository root with the local pilot and operator token.

```powershell
uv --project pilot run --locked --extra card python -m matches.handoff --event EVENT --assignment ASSIGNMENT --port COMPORT --roster ROSTER.json
```

In the idle screen, press minus to browse. Each card shows a shared symbol and
code, a short reason and a conversation prompt. Press minus to dismiss it for
15 minutes and move to the next card. Peers with a saved local receipt are
skipped. The badge keeps up to five reciprocal cards in RAM until the current
assignment ends or the badge restarts. To remove a shortlist at the desk, use
`--clear` in place of `--roster ROSTER.json`.

The shared symbol and code help wearers compare recommendations. Bluetooth
meeting approval uses its own channel and code. The shortlist can be browsed
without Bluetooth or a model call. It does not trigger nearby alerts.

## Optional structured profile adapter

Python callers can pass `compile_event(event, profile_transport=transport)`.
Invoking the transport also requires the attendee's Boolean
`allow_profile_adapter` to be true. The transport receives Responses API request
arguments and returns a JSON string corresponding to the structured output.
Any eventual integration would supply its own model, timeout and API client.
The payload contains only approved signal keys grouped by field, with storage
disabled in the request. The adapter accepts only selections from the same
submitted field. Invalid output or a transport error uses the original local
profile. The CLI uses the deterministic local path by default. To explicitly
enable the SDK transport, install the optional `openai` package and select a
Responses API model using `--openai-model MODEL`.

```powershell
python -m matches compile matches/example.json --openai-model MODEL
```

The SDK uses its standard credential configuration. A request is made only
for enabled attendees with availability and `allow_profile_adapter: true`.
The example roster does not enable that consent. Missing SDK, client
initialization failure, and request failure all fall back to local profiles.
Tests exercise the CLI through a mocked SDK.

## Rehearsal

The synthetic fixture covers 500 attendees and 12 speakers. Of the 124,750
possible attendee pairs, 114,960 passed consent and availability. The compiler
qualified 61,294 pairs and selected 2,399. Twenty people opted out, 478 received
ten peers, and two received nine. The final local run compiled in about 1.3 seconds.
The scale test verifies the reciprocal entries, caps and evidence against the
input. This measures compiler execution with synthetic data.
