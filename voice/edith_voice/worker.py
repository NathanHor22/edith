import io
import os
import secrets
import sqlite3
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from threading import Event

from .store import SHARDS, VoiceStore
from .cooling import add_cooling_argument, cooling_from_args
from .grouping import wording_group
from .speech import SilentClip
from .rojak import Drafts, RojakWhisper
from .dispatch import mirror_pending as mirror_pending  # keep the original operator import


class LocalWhisper:
    def __init__(self, model_directory, *, device="cpu", compute_type=None, workers=1, device_index=0):
        from faster_whisper import WhisperModel

        model_directory = Path(model_directory)
        if not (model_directory / "model.bin").is_file():
            raise ValueError("provide a locally installed Faster-Whisper model directory")
        precision = compute_type or ("float16" if device == "cuda" else "int8")
        self.model = WhisperModel(str(model_directory), device=device, compute_type=precision,
                                  num_workers=workers, local_files_only=True, device_index=device_index)
        self.multilingual = self.model.model.is_multilingual
        self.hotwords = os.getenv("EDITH_VOICE_HOTWORDS", "").strip() or None
        # Decode a short silent clip to initialize the local model before serving.
        import wave
        sample = io.BytesIO()
        with wave.open(sample, "wb") as clip:
            clip.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            clip.writeframes(bytes(32000))
        self(sample.getvalue())

    def __call__(self, audio):
        return self.transcribe_samples(io.BytesIO(audio))

    def transcribe_pcm(self, pcm):
        from .speech import badge_samples
        return self.transcribe_samples(badge_samples(pcm))

    def transcribe_samples(self, audio):
        segments, _ = self.model.transcribe(audio, vad_filter=True, hotwords=self.hotwords)
        return " ".join(segment.text.strip() for segment in segments).strip()


def local_model(path, *, device, workers, batch_size, rojak_path=None, device_index=0,
                transducer_path=None, cpu_slots=3, progressive=False):
    if progressive and (not transducer_path or batch_size == 1):
        raise ValueError("progressive transcription needs batched Whisper and a local transducer")
    if device_index < 0 or (device != "cuda" and device_index):
        raise ValueError("choose a nonnegative CUDA device index")
    if transducer_path:
        if rojak_path:
            raise ValueError("choose one second reader")
        from .malaysian import MalaysianTransducer
        alternate = MalaysianTransducer(transducer_path, cpu_slots)
        primary = local_model(path, device=device, workers=workers, batch_size=batch_size,
                              device_index=device_index)
        if not primary.multilingual:
            if hasattr(primary, "close"):
                primary.close()
            raise ValueError("use a multilingual Whisper model with the Malaysian transducer")
        return RojakWhisper(primary, alternate, parallel_slots=cpu_slots, progressive=progressive)
    if rojak_path:
        if Path(path).resolve() == Path(rojak_path).resolve():
            raise ValueError("use two distinct multilingual models for rojak")
        loaded = []
        try:
            for directory in (path, rojak_path):
                model = local_model(directory, device=device, workers=workers, batch_size=batch_size,
                                    device_index=device_index)
                loaded.append(model)
                if not model.multilingual:
                    raise ValueError("rojak requires two multilingual models")
            return RojakWhisper(*loaded)
        except Exception:
            for model in loaded:
                if hasattr(model, "close"):
                    model.close()
            raise
    if batch_size == 1:
        if not 1 <= workers <= 8:
            raise ValueError("use one to eight independent model workers")
        return LocalWhisper(path, device=device, workers=workers, device_index=device_index)
    if device != "cuda" or workers < batch_size:
        raise ValueError("GPU batching requires CUDA and at least one worker per batch slot")
    from .batching import BatchedWhisper
    return BatchedWhisper(LocalWhisper(path, device=device, device_index=device_index), batch_size)


def work_one(store, transcribe, shard=None, *, hosted=None, work_timeout=180, max_attempts=3):
    """Claim from one shard or use the oldest eligible job across all shards."""
    job = _claim(store, shard, work_timeout=work_timeout, max_attempts=max_attempts)
    if job is None:
        return False
    _finish(store, job, transcribe, hosted)
    return True


def _claim(store, shard, before_claim=None, *, work_timeout=180, max_attempts=3):
    if shard is not None and shard not in range(SHARDS):
        raise ValueError("shard must be between 0 and 4")
    # Never take the venue's single SQLite writer lock just to poll an
    # empty queue. This is a hint, the transaction below still owns the claim.
    with store.transaction() as db:
        ready = db.execute("""SELECT 1 FROM questions WHERE (? IS NULL OR shard=?)
                              AND (state='queued' OR (state='working' AND work_until<=?))
                              LIMIT 1""", (shard, shard, store.clock())).fetchone()
        if ready is None:
            return None
    # A cooling pause must hold neither a database lock nor a question lease.
    # Re-select the oldest eligible job afterwards, including any intervening purge.
    if before_claim is not None and not before_claim():
        return None
    with store.transaction(write=True) as db:
        now = store.clock()
        db.execute("""UPDATE questions SET state='failed',work_token=NULL,work_until=NULL,preview=NULL
                      WHERE (? IS NULL OR shard=?) AND state='working' AND work_until<=? AND attempts>=?""",
                   (shard, shard, now, max_attempts))
        item = db.execute("""
            SELECT q.rowid AS job,q.session,q.device,q.id,q.attempts,s.event,s.instant
            FROM questions q JOIN sessions s ON s.id=q.session
            WHERE (? IS NULL OR q.shard=?) AND q.audio IS NOT NULL
              AND (q.state='queued' OR (q.state='working' AND q.work_until<=?))
            ORDER BY q.received,q.session,q.device,q.id LIMIT 1
            """, (shard, shard, now)).fetchone()
        if item is None:
            return None
        # Fetch only the winning BLOB, never sort hundreds of audio payloads.
        audio = db.execute("SELECT audio FROM questions WHERE rowid=?", (item["job"],)).fetchone()[0]
        key = (item["session"], item["device"], item["id"])
        token = secrets.token_urlsafe(18)
        db.execute("""UPDATE questions SET state='working',work_token=?,work_until=?,preview=NULL,
                      attempts=attempts+1 WHERE session=? AND device=? AND id=?""",
                   (token, now + work_timeout, *key))
    return item, audio, key, token, max_attempts


def _finish(store, job, transcribe, hosted):
    item, audio, key, token, max_attempts = job

    def preview(text):
        try:
            with store.transaction(write=True) as db:
                db.execute("""UPDATE questions SET preview=?
                              WHERE session=? AND device=? AND id=? AND state='working'
                                AND work_token=? AND work_until>? AND audio IS NOT NULL""",
                           (text[:4000], *key, token, store.clock()))
        except sqlite3.Error:
            # A transient preview failure must not cost a transcription attempt.
            pass

    alternative = None
    try:
        event = item["event"]
        if hosted is not None and hosted.allows(event):
            text = hosted(event, audio)
        elif isinstance(transcribe, RojakWhisper) and transcribe.progressive:
            text = transcribe(audio, preview=preview)
        else:
            text = transcribe(audio)
        if isinstance(text, Drafts):
            alternative = text.alternative[:4000] if text.alternative else None
            text = text.text
        if not isinstance(text, str) or not text.strip():
            raise ValueError("no words returned")
        transcript = text.strip()[:4000]
        state = "approved" if item["instant"] else "review"
    except SilentClip:
        transcript = alternative = None
        state = "failed"
    except Exception:
        transcript = alternative = None
        state = "failed" if item["attempts"] + 1 >= max_attempts else "queued"
    # One atomic write makes the final text visible, even if the browser is
    # disconnected. Never project previews, alternative readings or failed jobs.
    visible = transcript if state == "approved" else None
    group = wording_group(visible) if visible else None
    with store.transaction(write=True) as db:
        db.execute("""UPDATE questions SET state=?,transcript=?,alternative=?,approved_text=?,group_id=?,
                      work_token=NULL,work_until=NULL,preview=NULL
                      WHERE session=? AND device=? AND id=? AND work_token=?""",
                   (state, transcript, alternative, visible, group, *key, token))


def run_pool(store, local, *, hosted=None, workers=1, shard=None, stop=None, wake=None, cooling=None):
    """One queue reader keeps a bounded set of independent decodes in flight."""
    stop = stop or Event()
    wake = wake or Event()
    pending = set()

    def can_claim():
        return cooling.ready(stop) if cooling is not None else not stop.is_set()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        try:
            while not stop.is_set():
                if pending:
                    # Do not start a lease on a job that would sit behind a full pool.
                    done, pending = wait(pending, timeout=0.25 if len(pending) == workers else 0,
                                         return_when=FIRST_COMPLETED)
                    for task in done:
                        task.result()
                    if len(pending) == workers or stop.is_set():
                        continue
                job = _claim(store, shard, can_claim)
                if job is None:
                    if stop.is_set():
                        break
                    # A single timed poll covers both quiet rooms and lost Redis notifications.
                    wake.wait(0.05)
                    wake.clear()
                    continue
                pending.add(pool.submit(_finish, store, job, local, hosted))
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            wake.set()
        for task in pending:
            task.result()


def model_arguments(parser, *, require_model=True):
    parser.add_argument("--model", required=require_model)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--device-index", type=int, default=0, help="CUDA device assigned to this pool")
    parser.add_argument("--workers", type=int, choices=range(1, 33), default=1)
    parser.add_argument("--batch-size", type=int, choices=(1, 4, 8, 12, 16, 24, 32), default=1)
    alternative = parser.add_mutually_exclusive_group()
    alternative.add_argument("--rojak-model", help="second local multilingual Whisper model")
    alternative.add_argument("--transducer", help="local Malaysian transducer directory for parallel CPU review")
    parser.add_argument("--cpu-slots", type=int, choices=range(1, 9), default=3)
    parser.add_argument("--progressive", action="store_true",
                        help="share local audio preparation and preview the first reader on the private speaker feed")


def load_model(args):
    return local_model(args.model, device=args.device, workers=args.workers, batch_size=args.batch_size,
                       rojak_path=args.rojak_model, transducer_path=args.transducer, cpu_slots=args.cpu_slots,
                       device_index=args.device_index, progressive=args.progressive)


def run_worker():
    import argparse

    parser = argparse.ArgumentParser(description="Run a venue voice worker pool")
    model_arguments(parser)
    add_cooling_argument(parser)
    parser.add_argument("--shard", type=int, choices=range(SHARDS), help="limit this pool to one shard")
    parser.add_argument("--redis", action="store_true", help="listen for work via EDITH_REDIS_URL")
    online = parser.add_mutually_exclusive_group()
    online.add_argument("--hosted-event", action="append", default=[])
    online.add_argument("--agora-event", action="append", default=[],
                        help="allow Agora fallback if Whisper fails for this event")
    parser.add_argument("--hosted-model", default="whisper-1")
    args = parser.parse_args()
    cooling = cooling_from_args(parser, args)
    if (args.rojak_model or args.transducer) and args.hosted_event:
        parser.error("hosted-first transcription bypasses the local rojak models")
    if args.progressive and args.agora_event:
        parser.error("progressive previews require local-only transcription")
    try:
        local = load_model(args)
    except ValueError as error:
        parser.error(str(error))
    hosted = None
    if args.hosted_event:
        from .hosted import HostedTranscriber
        hosted = HostedTranscriber(opted_in_events=args.hosted_event, model=args.hosted_model)
    if args.agora_event:
        from .agora import AgoraTranscriber
        hosted = AgoraTranscriber(args.agora_event, local)
    stop, wake = Event(), Event()
    if args.redis:
        from .dispatch import listen, redis_client
        from threading import Thread
        client = redis_client()
        listener = Thread(target=listen, args=(client, wake, stop, args.shard), daemon=True)
        listener.start()
    store = VoiceStore(os.environ["EDITH_VOICE_DB"])
    try:
        run_pool(store, local, hosted=hosted, workers=args.workers, shard=args.shard, stop=stop, wake=wake,
                 cooling=cooling)
    finally:
        stop.set()
        if args.redis:
            listener.join(6)
            client.close()
        if hasattr(local, "close"):
            local.close()
        store.close()


if __name__ == "__main__":
    run_worker()
