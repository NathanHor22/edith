"""Local trial only. Choose Large rows when the GPU becomes available."""
from queue import Empty
from threading import Lock
from time import monotonic

from edith_voice.batching import BatchDecoder


def select_group(pending, size, now, deadline):
    """Always advance FIFO. Fill spare slots near the oldest speech length."""
    oldest = pending[0][0][1]

    def priority(index):
        (arrived, frames, _), _future = pending[index]
        if index == 0 or now - arrived >= deadline:
            return (0, index)
        return (1, abs(frames - oldest))

    order = sorted(range(len(pending)), key=priority)[:size]
    chosen = set(order)
    group = [pending[i] for i in order]
    pending[:] = [row for i, row in enumerate(pending) if i not in chosen]
    return group


class AdaptiveDecoder(BatchDecoder):
    """One bounded lookahead window, with the original per-caller futures."""

    def __init__(self, decode, size, *, wait=.09):
        self.device = Lock()
        super().__init__(decode, size, wait=wait)

    def submit_whisper(self, features):
        from faster_whisper.audio import pad_or_trim

        frames = features.shape[-1]
        return self((monotonic(), frames, pad_or_trim(features)))

    def _run(self):
        pending = []
        closing = False
        last = None
        while pending or not closing:
            if not pending:
                item = self.queue.get()
                if item is None:
                    return
                pending.append(item)

            # No collection delay after idle. During a burst, use the oldest
            # arrival's remaining budget, never a new wait per added row.
            start = pending[0][0][0]
            busy = last is not None and start - last < .5
            while not closing and busy and len(pending) < self.size:
                remaining = start + self.wait - monotonic()
                if remaining <= 0:
                    break
                try:
                    item = self.queue.get(timeout=remaining)
                except Empty:
                    break
                if item is None:
                    closing = True
                else:
                    pending.append(item)

            # The student and paired retries share this lock. Include rows
            # that arrived during contention, but never wait while holding it.
            with self.device:
                while not closing and len(pending) < 2 * self.size:
                    try:
                        item = self.queue.get_nowait()
                    except Empty:
                        break
                    if item is None:
                        closing = True
                    else:
                        pending.append(item)
                group = select_group(pending, self.size, monotonic(), self.wait)
                try:
                    results = self.decode([row[2] for row, _ in group])
                    if len(results) != len(group):
                        raise ValueError("mismatched model result count")
                except Exception as error:
                    for _, future in group:
                        future.set_exception(error)
                else:
                    for (_, future), result in zip(group, results, strict=True):
                        future.set_result(result)
            last = monotonic()
