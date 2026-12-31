"""Optional local benchmark settings. Never imported by the venue worker."""
import math
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path
from queue import SimpleQueue
from threading import BoundedSemaphore, Lock

from edith_voice.malaysian import MalaysianTransducer
from edith_voice.rojak import RojakWhisper
from edith_voice.speech import Speech, prepare


def trial_arguments(parser):
    parser.add_argument("--trial-offload", metavar="TRANSDUCER_DIR",
                        help="let free CPU readers take long clips from the guided trial")
    parser.add_argument("--trial-guided", metavar="TINY_DIR",
                        help="use a local Whisper Tiny language hint and shorter padding on CUDA")
    parser.add_argument("--trial-scicom", choices=("transducer", "ctc"),
                        help="score one local Scicom reader alone on CPU, using --model and --cpu-slots")
    parser.add_argument("--trial-scicom-gpu", action="store_true",
                        help="batch the offline Scicom v8 transducer on CUDA 0")
    parser.add_argument("--trial-short-pair", nargs=2, metavar=("WHISPER_DIR", "TRANSDUCER_DIR"),
                        help="with GPU Scicom, keep the original pair for under eight seconds of speech")
    parser.add_argument("--trial-short-gate", metavar="STUDENT_DIR",
                        help="use the distilled model's confidence before calling the large short reader")
    policy = parser.add_mutually_exclusive_group()
    policy.add_argument("--trial-short-agreement", action="store_true",
                        help="also send disagreements between the two fast readings to the large reader")
    policy.add_argument("--trial-short-strict", action="store_true",
                        help="use the Phase 9 confidence threshold even when the two fast readers agree")
    policy.add_argument("--trial-short-preserve", action="store_true",
                        help="check for lost language switches, amounts and negatives in short speech")
    parser.add_argument("--trial-large-engine", choices=("fp16", "int8", "fused", "checked", "stable"),
                        help="benchmark Phase 9 with a selected Large engine and skip redundant student calls")
    parser.add_argument("--trial-large-batch", type=int, choices=(8, 12, 16),
                        help="limit the experimental Large decoder batch (default 12)")
    parser.add_argument("--trial-adaptive", action="store_true",
                        help="group ready Large requests by age and speech length on the stable path")
    parser.add_argument("--trial-device-output", action="store_true",
                        help="keep the Stable encoder output on CUDA 0 for the decoder")
    parser.add_argument("--trial-short-only", action="store_true",
                        help="isolate short readers, set --model to the pair's Whisper directory")
    parser.add_argument("--trial-cascade", type=float, metavar="CUTOFF",
                        help="send uncertain fast readings to a second local pass")
    parser.add_argument("--trial-teacher", help="local large Whisper directory for the cascade")
    parser.add_argument("--trial-checker", help="local CPU transducer directory for the cascade")
    parser.add_argument("--trial-beam-size", type=int, choices=(1, 2, 5),
                        help="experimental batched Whisper beam, leaving fallback unchanged")
    preparation = parser.add_mutually_exclusive_group()
    preparation.add_argument("--trial-prep-slots", type=int, choices=range(1, 9),
                             help="limit CPU preparation threads for single-reader batched Whisper")
    preparation.add_argument("--trial-prep-processes", type=int, choices=range(1, 5),
                             help="prepare clips in separate CPU processes before GPU batching")


class PreparedReader:
    """Do not occupy an audio preparation slot while waiting for the GPU."""

    def __init__(self, reader, slots, *, processes=False, preprocess=None):
        self.reader = reader
        self.preprocess = preprocess or prepare
        self.preparing = BoundedSemaphore(slots)
        self.pool = (ProcessPoolExecutor(max_workers=slots, mp_context=multiprocessing.get_context("spawn"))
                     if processes else None)

    def prepared(self, audio):
        with self.preparing:
            return self.pool.submit(self.preprocess, audio).result() if self.pool else self.preprocess(audio)

    def __call__(self, audio):
        return self.reader(self.prepared(audio))

    def close(self):
        if self.pool:
            self.pool.shutdown()
        if hasattr(self.reader, "close"):
            self.reader.close()


class LengthReader(PreparedReader):
    """Choose by detected speech alone, independently of load and upload order."""

    def __init__(self, reader, pair, slots, *, processes=False, gate=None):
        from scicom_gpu import prepare_features

        super().__init__(reader, slots, processes=processes, preprocess=partial(prepare_features, route_short=True))
        self.pair = pair
        self.gate = gate
        self.lock = Lock()
        self.short = self.long = self.retries = 0

    def warm(self, audio):
        from scicom_gpu import features

        clip = prepare(audio)
        self.reader(features(clip))
        if self.gate:
            self.gate.student(clip)
        return self.pair(clip)

    def __call__(self, audio):
        prepared = self.prepared(audio)
        if isinstance(prepared, Speech):
            with self.lock:
                self.short += 1
            return (self.gate or self.pair)(prepared)
        text = self.reader(prepared)
        with self.lock:
            self.long += 1
            if any(c.isalnum() for c in text):
                return text
            self.retries += 1
        return self.pair(prepare(audio))

    def close(self):
        try:
            super().close()
        finally:
            try:
                if self.gate:
                    self.gate.close()
            finally:
                self.pair.close()
        print(f"Short clips {self.short}, long GPU {self.long}, empty GPU retries {self.retries}", flush=True)


def short_clip(audio):
    import gc

    try:
        clip = prepare(audio)
        if sum(r["end"] - r["start"] for r in clip.regions) >= 8 * 16000:
            raise ValueError("short-only benchmark received a long question")
        return clip
    finally:
        gc.collect(0)


class ShortOnly(PreparedReader):
    """Measure a short-only workload without reserving memory for a second GPU encoder."""

    def __init__(self, pair, gate, slots, *, processes):
        super().__init__(gate or pair, slots, processes=processes, preprocess=short_clip)
        self.pair, self.gate = pair, gate

    def warm(self, audio):
        clip = self.prepared(audio)
        if self.gate:
            self.gate.student(clip)
        return self.pair(clip)

    def close(self):
        try:
            super().close()
        finally:
            if self.gate:
                self.pair.close()


class SplitReader(PreparedReader):
    """Give long speech to an idle CPU slot without queuing behind a busy one."""

    def __init__(self, reader, cpu, limit, slots, *, processes=False):
        super().__init__(reader, slots, processes=processes)
        self.cpu = cpu
        self.free = BoundedSemaphore(limit)
        self.lock = Lock()
        self.accepted = self.retries = self.calls = 0

    def warm(self, audio):
        clip = self.prepared(audio)
        self.cpu(clip)
        return self.reader(clip)

    def __call__(self, audio):
        clip = self.prepared(audio)
        length = sum(r["end"] - r["start"] for r in clip.regions)
        with self.lock:
            self.calls += 1
        # Measure detected speech, not the duration of a padded transport file.
        if length >= 8 * 16000 and self.free.acquire(blocking=False):
            try:
                text = self.cpu(clip).strip()
            finally:
                self.free.release()
            with self.lock:
                if any(c.isalnum() for c in text):
                    self.accepted += 1
                    return text
                self.retries += 1
        return self.reader(clip)

    def close(self):
        super().close()
        print(f"CPU completed {self.accepted}/{self.calls}, empty CPU retries {self.retries}", flush=True)


class MalaysianCTC(MalaysianTransducer):
    """Use exactly the same VAD, context and one-stream-per-clip policy as the transducer."""

    def __init__(self, directory, slots):
        root = Path(directory)
        model, tokens = root / "model.int8.onnx", root / "tokens.txt"
        if not model.is_file() or not tokens.is_file():
            raise ValueError("expected a local Tiny Malaysian STT CTC bundle")
        from sherpa_onnx import OfflineRecognizer

        self.available = SimpleQueue()
        for _ in range(slots):
            self.available.put(OfflineRecognizer.from_zipformer_ctc(
                model=str(model), tokens=str(tokens), num_threads=1, feature_dim=80, sample_rate=16000))


def trial_model(parser, args, load_model):
    slots = args.trial_prep_slots or args.trial_prep_processes
    if args.trial_adaptive and args.trial_large_engine != "stable":
        parser.error("adaptive batching requires --trial-large-engine stable")
    if args.trial_device_output and args.trial_large_engine != "stable":
        parser.error("device output requires --trial-large-engine stable")
    if args.trial_large_batch and not args.trial_large_engine:
        parser.error("--trial-large-batch requires --trial-large-engine")
    if args.trial_large_engine and not args.trial_short_preserve:
        parser.error("--trial-large-engine requires --trial-short-preserve")
    review_policy = args.trial_short_agreement or args.trial_short_strict or args.trial_short_preserve
    if review_policy and not args.trial_short_gate:
        parser.error("short review policies require --trial-short-gate")
    if args.trial_short_gate and not args.trial_short_pair:
        parser.error("--trial-short-gate requires --trial-short-pair")
    if args.trial_short_only and (not args.trial_short_pair or args.trial_scicom_gpu):
        parser.error("short-only requires --trial-short-pair without --trial-scicom-gpu")
    if args.trial_short_only and (not args.model or Path(args.model).resolve() != Path(args.trial_short_pair[0]).resolve()):
        parser.error("short-only uses the Whisper directory from --trial-short-pair as --model")
    if args.trial_short_pair and not (args.trial_scicom_gpu or args.trial_short_only):
        parser.error("--trial-short-pair requires GPU Scicom or --trial-short-only")
    if args.trial_scicom_gpu or args.trial_short_only:
        from scicom_gpu import ScicomGPU, prepare_features

        if (args.device != "cuda" or args.device_index or args.batch_size < 2
                or args.workers < args.batch_size or args.trial_beam_size or args.trial_guided
                or args.trial_offload or args.rojak_model or args.transducer or args.progressive
                or args.trial_scicom or args.trial_cascade is not None or args.trial_teacher or args.trial_checker):
            parser.error("Scicom and short trials need batched CUDA 0 without unrelated readers")
        if args.trial_short_pair and (args.workers < 24 or args.cpu_slots != 3):
            parser.error("short pair needs >=24 workers and three CPU slots")
        gpu = None if args.trial_short_only else ScicomGPU(args.model, args.batch_size)
        if args.trial_short_pair:
            from edith_voice.worker import local_model

            whisper, transducer = args.trial_short_pair
            gate = None
            try:
                # Preparation has already run. Supply the same clip to both local readers.
                # The gate keeps an extra Whisper model resident. Bound the
                # large reader's working set on hosts with limited commit.
                if args.trial_large_engine:
                    from large_engine import TrialLarge

                    cpu = MalaysianTransducer(transducer, 3)
                    primary = TrialLarge(whisper, args.trial_large_batch or 12, args.trial_large_engine,
                                         adaptive=args.trial_adaptive, device_output=args.trial_device_output)
                    pair = RojakWhisper(primary, cpu, parallel_slots=3)
                else:
                    pair = local_model(whisper, device="cuda", workers=args.workers,
                                       batch_size=12 if args.trial_short_gate else 24,
                                       transducer_path=transducer, cpu_slots=3)
                if args.trial_short_gate:
                    from short_gate import CUTOFF, STRICT_CUTOFF, ShortGate, ShortStudent

                    try:
                        gate = ShortGate(pair, ShortStudent(args.trial_short_gate),
                                         agreement=args.trial_short_agreement,
                                         cutoff=STRICT_CUTOFF if args.trial_short_strict else CUTOFF,
                                         preserve_switches=args.trial_short_preserve,
                                         skip_redundant=bool(args.trial_large_engine),
                                         reference=pair.primary.reference if args.trial_large_engine else None)
                        if args.trial_large_engine:
                            pair.primary.share_device(gate.student, gpu)
                    except Exception:
                        if gate:
                            gate.close()
                        pair.close()
                        raise
            except Exception:
                if gpu:
                    gpu.close()
                raise
            if args.trial_short_only:
                return ShortOnly(pair, gate, slots or 2, processes=bool(args.trial_prep_processes))
            return LengthReader(gpu, pair, slots or 2, processes=bool(args.trial_prep_processes), gate=gate)
        return PreparedReader(gpu, slots or 2, preprocess=prepare_features,
                              processes=bool(args.trial_prep_processes))
    if args.trial_offload and not args.trial_guided:
        parser.error("CPU offload requires --trial-guided")
    if args.trial_guided:
        from guided import GuidedWhisper

        if (args.device != "cuda" or args.device_index or args.batch_size < 2
                or args.workers < args.batch_size or args.trial_beam_size not in (None, 1)
                or args.rojak_model or args.transducer or args.progressive or args.trial_scicom
                or args.trial_cascade is not None or args.trial_teacher or args.trial_checker):
            parser.error("guided trial uses one batched CUDA 0 reader, beam 1 and a language detector")
        if args.trial_offload:
            if args.workers < args.batch_size + args.cpu_slots:
                parser.error("provide one worker for each CPU slot in addition to the GPU batch")
            cpu = MalaysianTransducer(args.trial_offload, args.cpu_slots)
            return SplitReader(GuidedWhisper(args.model, args.trial_guided, args.batch_size),
                               cpu, args.cpu_slots, slots or 2, processes=bool(args.trial_prep_processes))
        return PreparedReader(GuidedWhisper(args.model, args.trial_guided, args.batch_size),
                              slots or 2, processes=bool(args.trial_prep_processes))
    if args.trial_scicom:
        if (args.device != "cpu" or args.device_index or args.batch_size != 1 or args.progressive
                or args.rojak_model or args.transducer or args.trial_beam_size
                or args.trial_cascade is not None or args.trial_teacher or args.trial_checker):
            parser.error("standalone Scicom needs CPU, batch 1 and no Whisper or cascade options")
        reader = MalaysianCTC if args.trial_scicom == "ctc" else MalaysianTransducer
        return PreparedReader(reader(args.model, args.cpu_slots), slots or 2,
                              processes=bool(args.trial_prep_processes))
    if args.trial_cascade is not None:
        from cascade import Cascade, ScoredWhisper, teacher_model

        if not (args.trial_teacher and args.trial_checker and math.isfinite(args.trial_cascade)
                and -1 <= args.trial_cascade <= 0):
            parser.error("provide a cutoff from -1 to 0 and both local cascade model paths")
        if (args.device != "cuda" or args.device_index != 0 or args.batch_size != 24
                or args.workers < 24 or args.trial_beam_size not in (None, 1)
                or args.progressive or args.rojak_model or args.transducer or args.cpu_slots != 3):
            parser.error("cascade uses CUDA 0, batch 24, >=24 workers, beam 1 and its own second pass")
        first = PreparedReader(ScoredWhisper(args.model), slots or 2,
                               processes=bool(args.trial_prep_processes))
        try:
            teacher = teacher_model(args.trial_teacher, args.trial_checker)
        except Exception:
            first.close()
            raise
        return Cascade(first, teacher, args.trial_cascade)
    if args.trial_teacher or args.trial_checker:
        parser.error("use --trial-cascade with the extra model paths")
    if args.trial_beam_size is None and slots is None:
        return load_model(args)
    if args.device != "cuda" or args.batch_size == 1 or args.rojak_model:
        parser.error("trial settings require batched CUDA Whisper without a second Whisper model")
    if slots and args.transducer:
        parser.error("use --progressive for shared preparation with the paired reader")
    model = load_model(args)
    if args.trial_beam_size:
        target = model.primary if isinstance(model, RojakWhisper) else model
        target.options = replace(target.options, beam_size=args.trial_beam_size)
    if slots:
        return PreparedReader(model, slots, processes=bool(args.trial_prep_processes))
    return model
