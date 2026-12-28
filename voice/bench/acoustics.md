# Competing voices rehearsal

Supply four separate synthetic or consented 16 kHz mono PCM16 recordings,
each at most 20 seconds. Keep the manifest, input audio and mixed clips on the
test machine. The first recording is the questioner. Each following recording
is a different neighbour, with the closest neighbour first. Mark several
meaning-bearing phrases in the question and distinctive phrases spoken only by
each neighbour. Use verbatim references in the languages the voices speak.

The manifest is a JSON array. Each element has this form:

```json
{"wav":"target.wav","reference":"Saya tak boleh bayar RM50?","phrases":["tak boleh","RM50"]}
```

From the voice directory, generate one clean baseline and four conditions with
two total speakers and again with four total speakers.

```powershell
python bench/acoustics.py --manifest C:/fixtures/voices.json --output C:/fixtures/mixed
```

The baseline adds simultaneous sources at their recorded levels. The closer
condition boosts the target 6 dB. The placement condition attenuates nearby
voices 6 dB. The lower-gain condition attenuates the combined input 6 dB before
PCM clipping. The mixer keeps the target duration and omits any neighbour tail
beyond it. These transformations model level changes. Real placement also
changes room reflections and microphone response.

Pass the same command your local worker model arguments, including
`--model C:/models/your-local-model`, to score warmed sequential reads. It
encodes the mixtures as badge-style Opus by default. Pass `--wav` to use PCM.
It reports target unit edits, marked target phrases preserved, distinctive
neighbour voices detected, relative target level, clipping and recognition
time. Recognition time starts after encoding and excludes network and display
time. Read the original recorded audio and recognition privately when checking
meaning. A neighbour's unmarked words may still appear in a reading.

Repeat with different questioners and speech starts. In a physical trial,
compare actual placements and gain at the same positions, then observe whether
the wearer follows the speak-closer prompt. Measure stop-to-display delay and
judge intended meaning and competing-speaker attribution with consenting
listeners before changing firmware defaults.

### Batch 055 synthetic check

We mixed synthetic phrase-check recording 5 with 3, then with 3, 17
and 19, using the two local readers and badge-style Opus. The clean target
retained both marked phrases. With one competing clip the default mix
retained one. Increasing the target by 6 dB or attenuating the neighbour
by 6 dB retained both, while lowering overall gain retained one.
With three competing clips each mix retained only one. Some clips use
the same generated voice and no room acoustics were measured. This
supports testing placement before changing microphone gain. It does not
establish isolation of four independent speakers.
