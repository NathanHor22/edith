"""Optional GPU temperature check before a venue worker takes a new question."""
import logging
import subprocess
import time


log = logging.getLogger(__name__)


def read_temperature(index):
    try:
        result = subprocess.run(
            ["nvidia-smi", "-i", str(index), "--query-gpu=temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, check=True, timeout=2,
        )
        degrees = int(result.stdout.strip())
        if 0 < degrees < 150:
            return degrees
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    raise RuntimeError(f"Cannot read NVIDIA GPU {index} temperature")


class Cooling:
    """Called only by the queue reader, outside the database transaction."""

    def __init__(self, index, pause, resume, *, read=read_temperature, clock=time.monotonic):
        if index < 0 or not 0 < resume < pause < 150:
            raise ValueError("choose a GPU index and temperatures with 0 < resume < pause < 150")
        self.index, self.pause, self.resume = index, pause, resume
        self.read, self.clock = read, clock
        self.next_check = 0
        self.pauses = 0
        self.wait_seconds = 0.0

    def ready(self, stop):
        if stop.is_set() or self.clock() < self.next_check:
            return not stop.is_set()
        degrees = self.read(self.index)
        if degrees >= self.pause:
            self.pauses += 1
            started = self.clock()
            log.warning("GPU %d at %d C. Pausing new transcription jobs until %d C.",
                        self.index, degrees, self.resume)
            try:
                while degrees > self.resume:
                    if stop.wait(1):
                        return False
                    degrees = self.read(self.index)
            finally:
                self.wait_seconds += self.clock() - started
            log.warning("GPU %d at %d C. Resuming transcription.", self.index, degrees)
        self.next_check = self.clock() + 1
        return not stop.is_set()


def add_cooling_argument(parser):
    parser.add_argument("--gpu-cooling", type=int, nargs=3, metavar=("INDEX", "PAUSE_C", "RESUME_C"),
                        help="pause new local jobs using the physical nvidia-smi GPU index")


def cooling_from_args(parser, args):
    if args.gpu_cooling is None:
        return None
    if args.device != "cuda" or getattr(args, "hosted_event", None):
        parser.error("--gpu-cooling requires local CUDA transcription")
    try:
        return Cooling(*args.gpu_cooling)
    except ValueError as error:
        parser.error(str(error))
