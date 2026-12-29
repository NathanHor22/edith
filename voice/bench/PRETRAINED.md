# Pretrained readers for the 500-question trial

The [follow-up test](GUIDED.md) uses pretrained Tiny to help choose the
language of one transcription. It includes a 500-question timing run.

Screen the existing checkpoints before considering more training. Only model
files came from the Hub. All recognition ran locally. The [voice worker](../edith_voice/worker.py)
still uses the selected venue configuration. These switches exist only in
[score.py](score.py) and [burst.py](burst.py).

## Checkpoints

Use the linked revisions, with weights outside Git. The first two root
bundles are v8 offline models. The earlier paired reader uses v6. Avoid
mixing token tables or streaming subdirectories.

| Model and revision | Local files |
| --- | --- |
| [Scicom Transducer](https://huggingface.co/Scicom-intl/Tiny-Malaysian-STT-Transducer/tree/a6d179f82f3f0e923c2d412ec59f91d0e365f5c1) | encoder, decoder and joiner `.int8.onnx` files and `tokens.txt` |
| [Scicom CTC](https://huggingface.co/Scicom-intl/Tiny-Malaysian-STT-CTC/tree/0bbd2a3cf1701c23189650cb490f4f01a1c35e82) | `model.int8.onnx` and `tokens.txt` |
| [Malaysian Whisper Tiny](https://huggingface.co/mesolitica/malaysian-whisper-tiny/tree/7a682975256b2dd9f0dad4abcd7e9d9647772fab) | Safetensors, tokenizer and configuration files, converted to CT2 |
| [Malaysian Whisper Base](https://huggingface.co/mesolitica/malaysian-whisper-base/tree/9b006ea3699dab7c2c858250d59f5497700a4acf) | Same conversion |
| [Multilingual Whisper Base](https://huggingface.co/Systran/faster-whisper-base/tree/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66) | CT2 bundle, including local tokenizer |

The Scicom authors cover Malaysian language switches. Mesolitica's Tiny
and Base focus on Malay and English. The smaller models need a Mandarin
check before use here. Confirm deployment rights before redistributing
any checkpoint. No models are included with the benchmark.

## Reproduction

Use the [local environments and synthetic corpus](DISTILL.md) and the
[Opus and GPU settings](MINUTE.md#how-to-repeat-it). The conversion needs
only the CPU version of PyTorch 2.8.0. Both exports used CTranslate2 4.6.0,
Transformers 4.55.4 and float16. No training runs are needed.

```powershell
$t = 'C:/tmp/edith-tools'
$m = "$t/qa-market"
$r = "$t/qa-distill"
$s = "$t/rojak-eval-028"
$v = './voice/.venv/Scripts/python.exe'
foreach ($name in 'base','tiny') {
    & "$r/train-env/Scripts/ct2-transformers-converter.exe" --model "$m/malaysian-whisper-$name" --output_dir "$m/$name-ct2" --quantization float16 --copy_files tokenizer.json preprocessor_config.json
}
$short = @('--clips', "$r/audio/test", '--student-labels')
$long = @('--clips', "$s/long283", '--joined-from', "$s/mixed", '--references', 'voice/bench/rojak-references.txt')
$fast = @('--device','cuda','--workers','32','--batch-size','24','--trial-beam-size','1','--trial-prep-slots','3')
foreach ($kind in 'ctc','transducer','tiny-ct2','base-ct2','faster-whisper-base') {
    if ($kind -in 'ctc','transducer') {
        $a = @('--model', "$t/scicom-v8-$kind", '--trial-scicom', $kind, '--workers','4','--cpu-slots','4')
    } else {
        $a = @('--model', "$m/$kind") + $fast
    }
    & $v -B voice/bench/score.py @a @short
    & $v -B voice/bench/score.py @a @long
}
```

Each model gets the same 20 kbps Opus inputs with padding to 20 seconds.
Each Scicom stream has its own recognition state. The two CPU models use the
same speech boundaries with 200 ms of context each side. Whisper uses
greedy batch decoding and the existing single-clip retry on low confidence.
Retries can sample different text. Batch membership can vary. Count empty
answers as deletions. No language tags, reference text or key phrases reach
the model.

## Screening results on 30 December 2026

| Reader | Short edits / 337 | Short empty / 48 | Key phrases / 48 | Long edits / 706 |
| --- | ---: | ---: | ---: | ---: |
| Scicom v8 CTC | 116 | 7 | 23 | 394 |
| Scicom v8 Transducer | 118 | 11 | 26 | 482 |
| Malaysian Whisper Tiny | 420 | 0 | 14 | 605 |
| Malaysian Whisper Base | 302 | 0 | 17 | 596 |
| Multilingual Whisper Base | 151 | 0 | 23 | 919 |
| [Earlier venue pair](DISTILL.md) | 30 | 0 | 43 | 417 |

The scorer now reports phrase hits directly. The Tiny and Base short
rows use the rerun with this counter, correcting a manual count.

**Keep the paired reader.** CTC reduced total long edits versus that earlier
run, but missed 25 key phrases on the short set. Seven short Malay inputs
produced no CTC text. The transducer returned no text on ten of the Malay
examples. The synthetic Malay voice comes from eSpeak NG. Test real voices
before drawing conclusions about spoken Malay. Repetition inflated some
Whisper scores beyond 100% because insertions count as errors.

These 48 short scripts and 12 joined recordings have been reused for model
selection. They can detect regressions in this lab. They cannot certify
performance on a new speaker or in a noisy venue.
