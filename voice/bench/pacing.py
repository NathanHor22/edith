"""Experimental admission pacing for the loopback transcription benchmark."""
from edith_voice.cooling import Cooling


def paced_guard(parser, args, guard):
    if (guard is None or guard.index != 0 or args.device_index != 0
            or args.trial_large_engine != "stable" or not args.simultaneous):
        parser.error("thermal pacing requires simultaneous Stable and --gpu-cooling on CUDA 0")
    return PacedCooling(guard)


class PacedCooling(Cooling):
    """Slow new claims near the limit, preserving Cooling's stop and hysteresis."""

    def __init__(self, guard):
        self.sensor = guard.read
        super().__init__(guard.index, guard.pause, guard.resume, read=self._sample, clock=guard.clock)
        self.previous = None
        self.last_claim = None
        self.spacing = 0.
        self.delays = 0
        self.delayed_seconds = 0.

    def _sample(self, index):
        degrees = self.sensor(index)
        now = self.clock()
        # Estimate one second ahead, ignoring stale history after a quiet room.
        # Cooling still uses actual readings for both the pause and resume.
        rise = 0.
        if self.previous is not None:
            then, old = self.previous
            if .5 <= now - then <= 3:
                rise = min(2., max(0., (degrees - old) / (now - then)))
        self.previous = (now, degrees)
        margin = self.pause - degrees - rise
        self.spacing = .12 if margin <= 1 else .08 if margin <= 2 else .04 if margin <= 3 else 0.
        return degrees

    def ready(self, stop):
        if not super().ready(stop):
            return False
        now = self.clock()
        if self.last_claim is not None:
            delay = self.last_claim + self.spacing - now
            if delay > 0:
                self.delays += 1
                cancelled = stop.wait(delay)
                self.delayed_seconds += self.clock() - now
                # Waiting may have crossed the next mandatory sensor check.
                if cancelled or not super().ready(stop):
                    return False
        self.last_claim = self.clock()
        return not stop.is_set()
