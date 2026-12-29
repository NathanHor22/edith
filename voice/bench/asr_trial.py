"""Optional local benchmark settings. Never imported by the venue worker."""
import math
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from threading import BoundedSemaphore

from edith_voice.rojak import RojakWhisper
from edith_voice.speech import prepare


def trial_arguments(parser):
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

    def __call__(self, audio):
        with self.preparing:
            clip = self.pool.submit(prepare, audio).result() if self.pool else prepare(audio)
        return self.reader(clip)

    def close(self):
        if self.pool:
            self.pool.shutdown()
        self.reader.close()


def trial_model(parser, args, load_model):
    slots = args.trial_prep_slots or args.trial_prep_processes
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
