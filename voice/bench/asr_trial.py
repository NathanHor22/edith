"""Optional local benchmark settings. Never imported by the venue worker."""
import math
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from queue import SimpleQueue
from threading import BoundedSemaphore, Lock

from edith_voice.malaysian import MalaysianTransducer
from edith_voice.rojak import RojakWhisper
from edith_voice.speech import prepare


def trial_arguments(parser):
    parser.add_argument("--trial-offload", metavar="TRANSDUCER_DIR",
                        help="let free CPU readers take long clips from the guided trial")
    parser.add_argument("--trial-guided", metavar="TINY_DIR",
                        help="use a local Whisper Tiny language hint and shorter padding on CUDA")
    parser.add_argument("--trial-scicom", choices=("transducer", "ctc"),
                        help="score one local Scicom reader alone on CPU, using --model and --cpu-slots")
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

    def __init__(self, reader, slots, *, processes=False):
        self.reader = reader
        self.preparing = BoundedSemaphore(slots)
        self.pool = (ProcessPoolExecutor(max_workers=slots, mp_context=multiprocessing.get_context("spawn"))
                     if processes else None)

    def prepared(self, audio):
        with self.preparing:
            return self.pool.submit(prepare, audio).result() if self.pool else prepare(audio)

    def __call__(self, audio):
        return self.reader(self.prepared(audio))

    def close(self):
        if self.pool:
            self.pool.shutdown()
        if hasattr(self.reader, "close"):
            self.reader.close()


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
