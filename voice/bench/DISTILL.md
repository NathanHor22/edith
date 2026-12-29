# Two passes for conference questions

Run locally on one RTX 3060 (12 GB), 30 December 2026. This is a benchmark
experiment. The venue worker and the badge experience are unchanged.
**Keep the paired reader.** Training and selective review cut errors on
short synthetic questions. With long recordings the new model missed the
[one-minute target](#the-500-question-deadline) even without review.

## What changed

1. **Teach the first model.** A local pair, Malaysian Whisper Large v3 Turbo
   and Scicom, transcribes training recordings. Keep its preferred complete
   draft only when it matches the script after [normalization](score.py).
   Train Malaysian Whisper Small to predict that text. This is hard-label
   sequence distillation with script verification. The experiment cannot
   separate the value of the teacher from the value of fine-tuning on
   verified synthetic speech. It does not use teacher probabilities.
2. **Decide when to listen again.** Small reads every recording with beam
   size 1. Use the average token log probability it already computed. Send
   low scores, empty drafts, repetition loops and retries without a usable
   score to the local pair. Each selected clip costs a full extra reading.
   Use the pair's preferred draft and preserve any alternative privately.
   Do not join transcripts. The same [decision](cascade.py) drives the
   saved-prediction comparison and the real load test.
3. **Calibrate separately.** Use 24 development questions to choose each
   fast model's threshold. Minimize edits with at most 12 discretionary
   and mandatory reviews combined, preferring fewer reviews on ties.
   Mandatory checks always run, even if they alone exceed the budget.
   Freeze the thresholds before opening the test split. The fraction sent
   back can grow with harder audio. A fixed confidence threshold gives
   no upper bound on latency.

## Results on 48 new short questions

[The test](student-check.tsv) has 12 questions in each group. Score only
the preferred completed text. Each English or Malay word, number or Han
character is a unit. Count insertions, deletions and substitutions against
337 reference units. An exact match ignores case and punctuation as in
the [existing scorer](score.py). Each question also has one required
phrase with optional accepted variants. Phrase retention can miss a
change in meaning elsewhere in the sentence.

| First pass and routing | Edits | Error rate | Exact | Key phrases | Sent to pair |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original Small | 201 | 59.64% | 11 | 23 | 0 |
| Trained Small | 154 | 45.70% | 16 | 30 | 0 |
| Original Small with cascade | 55 | 16.32% | 31 | 41 | 29 |
| Trained Small with cascade | 36 | 10.68% | 34 | 44 | 25 |
| Existing large pair on every question | 30 | 8.90% | 36 | 43 | 48 |

The trained model alone reduced edits by 23.4% relative to original Small.
Combining it with selective review reduced edits by 82.1% relative to
original Small and 34.5% relative to the original cascade. Against that
cascade, five clips improved, two got worse and 41 had the same edit count.
Both the model and its calibrated threshold changed. The existing pair
still made six fewer edits overall. The one-phrase advantage over that
pair is too small to establish better semantic accuracy.

| Group | Units | Original Small edits | Trained Small edits | Trained cascade edits | Pair edits | Trained cascade phrases |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| English | 85 | 6 | 5 | 5 | 4 | 12/12 |
| Malay | 63 | 45 | 26 | 6 | 5 | 12/12 |
| Mandarin | 104 | 98 | 95 | 16 | 7 | 9/12 |
| Language switches | 85 | 52 | 28 | 9 | 14 | 11/12 |

## How the experiment was controlled

- [Generate](student_corpus.py) 210 training scripts from 21 frames and
  ten topics. Keep 24 different development scripts and 48 different test
  scripts. The same three synthetic voices appear in all splits. Switches
  concatenate different voices. These are unseen sentences from familiar
  voices. This does not measure accuracy on human speakers, in a hall
  or with competing voices. Language tags supply the training prefix and reporting
  groups only. Both readers detect language from audio at evaluation time.
- [Label](label_student.py) only training clips using the existing paired
  reader with beam 5. Keep 143 matches (50 English, 24 Malay, 40 Mandarin
  and 29 mixed) and reject 67. Exact filtering favors easy speech. No
  rejected transcript or test label becomes a training target.
- [Train](train_student.py) rank-8 LoRA with scale 2 on query and value
  projections of the decoder's self-attention and cross-attention. Freeze
  the rest and cache encoder outputs. Train 589,824 parameters in bfloat16
  for four fixed epochs with AdamW, batch 8, peak learning rate 0.0005,
  gradient clipping at 1 and seed 42. Merge and export as float16 for
  CTranslate2. The deployed model size is unchanged. The unadapted export
  and the existing Small model had identical model.bin SHA-256 values.
- [Evaluate](evaluate_student.py) every reader on the same audio encoded
  as 20 kbps mono Opus, padded to 20 seconds. Compare routing by reusing
  per-clip outputs, with no reference text passed to a reader. Count
  unusable drafts as empty. Only the separate burst measures runtime.
  The chosen cutoffs were -0.25401128455996513 for original Small and
  -0.16472828574478626 for trained Small. Both referred 12/24 on development.
  Scores and batch composition can vary slightly on reruns.

The student starts from the [Malaysian Whisper Small v3 checkpoint](https://huggingface.co/mesolitica/malaysian-whisper-small-v3/tree/ea0c0732303a436a8795dd00b4d844e4cb191b63).
Our training recipe uses selected transcripts. The [Distil-Whisper paper](https://arxiv.org/abs/2311.00430)
describes a broader approach with additional training objectives.

## Cross-check on the earlier workload

Use the [original fixtures](MINUTE.md#1-score-the-wording) as diagnostics.
The 44 short recordings include 32 marked phrases. The 12 long recordings
join several of the same sentences and average 18.36 seconds. No model
matched any long recording exactly. These sets were already used to compare
models, so they cannot provide new independent validation.

| Reader | Edits on 44 short clips | Key phrases | Edits on 12 long clips |
| --- | ---: | ---: | ---: |
| Original Small, earlier three-process run | 192/391 | 12/32 | 479/706 |
| Trained Small | 108/391 | 18/32 | 477/706 |
| Trained Small with cascade | 58/391 | 21/32 | 393/706 |
| Existing pair, earlier run | 56/391 | 22/32 | 417/706 |

The new readings used two preparation threads and beam 1 for Small.
We recorded the first pass and the selected output on each clip. The
cascade sent 16/44 short and 10/12 long clips back for a second reading.
On the long set the trained first pass still made almost as many edits as
the original. The final error rate of 55.67% is too high for automatic
publication. Earlier runs used different batching and preparation settings.
Small differences in edit counts are inconclusive.

## The 500-question deadline

One warm run per new configuration. Start the timer at 500 simultaneous
permit requests. Stop on the last **completed private draft visible in the
speaker browser**. Each simulated badge submits a separate Opus file.
The burst repeats the 12 long combinations across 500 clients. Every clip
is decoded independently. Counts of completed drafts tell us nothing about
whether the wording was correct. This is a loopback load test. It excludes
badge recording time, venue Wi-Fi, grouping, moderation and public posting.

| Reader | First | Median | p95 | Last | Visible by 60 s | Second passes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Trained Small | 1.781 s | 43.214 s | 80.824 s | 84.599 s | 353/500 | 0 |
| Trained Small with cascade | 3.448 s | 129.633 s | 238.953 s | 245.206 s | 99/500 | 417 |

With the trained model alone, the server received all uploads within
11.068 s. The GPU peaked at 80°C with no cooling pauses. The worker
missed the deadline even with no reviews.
The [earlier untrained model](MINUTE.md) took 59.371 s and 59.429 s.
This single run cannot isolate the causes of the slowdown.

The cascade acknowledged every upload within 10.574 seconds. The active
upload limit was 25. All 500 clients stayed online and the projector stayed
clear. There was one 15.81 s pause in claiming new jobs for GPU cooling. Peak sampled
temperature was 84°C. Even without that pause, the one-minute deadline
would be out of reach. The earlier paired-only trial took 187.024 s.
Running both models on most long clips adds substantial work. The 25/48
rate on short test questions gave a poor estimate of this cost.

**Decision.** Keep the existing venue worker unchanged. Next, gather
consented single-speaker badge audio, especially 15–20 second questions
and Malay–Mandarin–English switches in room noise. Split by speaker
and event before training. Keep the hardest examples and have bilingual
reviewers label them independently. Test a first model trained on that
length distribution, then measure the quality lost at each possible
second-pass budget using development data. Check names, amounts, negation,
final clauses and confidently wrong transcripts. Freeze the model and
budget before a new independent test. Repeat the [release checks](MINUTE.md#3-qualify-a-candidate)
before changing the venue worker.

## Reproduce the experiment

Use the repository root, the [existing local voice environment](MINUTE.md)
and the same local teacher models. The evaluation environment uses
Faster-Whisper 1.2.1, CTranslate2 4.9.5, PyAV 18.1.1 and sherpa-onnx
2.0.4. The conversion environment has a different CTranslate2 pin for
compatibility with Transformers 4.55.4. Keep the environments separate.
The following PowerShell uses the paths on the test machine.

### Use the saved model

```powershell
$t = 'C:/tmp/edith-tools'
$r = "$t/qa-distill"
$v = './voice/.venv/Scripts/python.exe'
$env:PATH = "$t/cuda-028/nvidia/cublas/bin;" + $env:PATH
$env:HF_HUB_OFFLINE = '1'
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:PYTHONUTF8 = '1'
$teacher = "$t/whisper-malaysia-028"
$checker = "$t/edith-0283-Transducer"
$clips = "$t/rojak-eval-028"
$cut = (Get-Content -Raw "$r/comparison/cutoffs.json" | ConvertFrom-Json).student
$threshold = ([double]$cut).ToString("R", [Globalization.CultureInfo]::InvariantCulture)
$student = @('--device', 'cuda', '--workers', '32', '--batch-size', '24',
             '--trial-beam-size', '1', '--model', "$r/pilot/ct2")
$review = @('--trial-cascade', $threshold, '--trial-teacher', $teacher,
            '--trial-checker', $checker)
$burst = @('--clips', "$clips/long283", '--count', '500', '--simultaneous',
           '--private', '--measure-gpu', '0', '--gpu-cooling', '0', '82', '70',
           '--trial-prep-processes', '3')
& $v -B voice/bench/burst.py @student @review @burst
```

Omit `@review` for the trained first pass alone. To repeat the diagnostic
scores, set `$reader = $student + $review + @('--trial-prep-slots', '2')`
and use the four [scoring commands](MINUTE.md#1-score-the-wording) with
`$tools = $t`, `$speech = $clips` and `$python = $v`. Use the cutoff
that belongs to the model. All three extra cascade arguments are required.

Rerun just the comparison in a new directory. Each split summary contains
counts only. The command reads locally stored audio and never sends it to
a provider.

```powershell
& $v -B voice/bench/evaluate_student.py --corpus "$r/audio" --base "$r/plain-ct2" --student "$r/pilot/ct2" --teacher $teacher --checker $checker --out "$r/comparison-repeat"
```

### Rebuild from the source checkpoint

The saved adapter uses the decoder parameter names in the training script.
Use the merged export for inference. The original safetensors file has
SHA-256 `c9dc3a0bbe4005ceac495f85efc2cf8c4acc4b708470e92b2af6fded7cdc2434`.
Stage that file and the JSON and TXT files from the linked checkpoint under
`original`. The synthesis script expects the English lessac-medium and
Mandarin huayan-medium Piper ONNX voices and their matching JSON files
under the existing `en` and `zh` directories in `$clips`. It uses eSpeak
NG for Malay. Keep enough free space for the CUDA wheel, model exports
and the Windows page file. The temporary training environment's PyTorch
package was removed after export to reclaim space. Reinstall it only for
retraining or converting.

```powershell
$new = "$r/rebuild"
$synth = "$new/synth-env/Scripts/python.exe"
$p = "$new/train-env/Scripts/python.exe"
uv venv --python 3.12 "$new/synth-env"
uv pip install --python $synth piper-tts==1.9.2 espeakng-loader==0.2.4 av==18.1.1
uv venv --python 3.12 "$new/train-env"
uv pip install --python $p --no-cache --index https://download.pytorch.org/whl/cu128 --index-strategy unsafe-best-match torch==2.8.0+cu128
uv pip install --python $p --no-cache transformers==4.55.4 safetensors==0.6.2 ctranslate2==4.6.0 numpy==2.3.4 setuptools==79.0.1
& $synth -B voice/bench/student_corpus.py --voices $clips --out "$new/audio"
& $v -B voice/bench/label_student.py --corpus "$new/audio" --model $teacher --transducer $checker --out "$new/labels"
& $p -B voice/bench/train_student.py --base "$r/original" --labels "$new/labels" --out "$new/pilot"
$convert = "$new/train-env/Scripts/ct2-transformers-converter.exe"
$format = @('--quantization', 'float16', '--copy_files', 'tokenizer.json', 'preprocessor_config.json')
& $convert --model "$r/original" --output_dir "$new/plain-ct2" @format
& $convert --model "$new/pilot/merged" --output_dir "$new/pilot/ct2" @format
& $v -B voice/bench/evaluate_student.py --corpus "$new/audio" --base "$new/plain-ct2" --student "$new/pilot/ct2" --teacher $teacher --checker $checker --out "$new/comparison"
```

Use a fresh output directory for each rebuild. To measure a new model,
set `$r = $new` and rebuild the PowerShell argument arrays before testing.
The [experiment checks](../tests/test_student.py) can run without CUDA.
All 139 tests passed in the [full local suite](MINUTE.md#4-run-the-software-checks),
including the optional Opus burst, display and offline replay checks.
