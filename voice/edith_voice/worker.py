import io
import os
import secrets
from collections import Counter
from pathlib import Path


class LocalWhisper:
    def __init__(self, model_directory, *, device="cpu", compute_type="int8"):
        from faster_whisper import WhisperModel

        model_directory = Path(model_directory)
        if not (model_directory / "model.bin").is_file():
            raise ValueError("provide a locally installed Faster-Whisper model directory")
        self.model = WhisperModel(str(model_directory), device=device, compute_type=compute_type,
                                  local_files_only=True)
        # Decode a short silent clip to initialize the local model before serving.
        import wave
        sample = io.BytesIO()
        with wave.open(sample, "wb") as clip:
            clip.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            clip.writeframes(bytes(32000))
        self(sample.getvalue())

    def __call__(self, audio):
        segments, _ = self.model.transcribe(io.BytesIO(audio), vad_filter=True)
        return " ".join(segment.text.strip() for segment in segments).strip()


def work_one(store, transcribe, shard, *, hosted=None, work_timeout=180, max_attempts=3):
    if shard not in range(5):
        raise ValueError("shard must be between 0 and 4")
    with store.transaction(write=True) as db:
        now = store.clock()
        db.execute("""UPDATE questions SET state='failed',work_token=NULL,work_until=NULL
                      WHERE shard=? AND state='working' AND work_until<=? AND attempts>=?""",
                   (shard, now, max_attempts))
        item = db.execute("""
            SELECT q.session,q.device,q.id,q.audio,q.attempts,s.event
            FROM questions q JOIN sessions s ON s.id=q.session
            WHERE q.shard=? AND q.audio IS NOT NULL
              AND (q.state='queued' OR (q.state='working' AND q.work_until<=?))
            ORDER BY q.received,q.session,q.device,q.id LIMIT 1
            """, (shard, now)).fetchone()
        if item is None:
            return False
        key = (item["session"], item["device"], item["id"])
        token = secrets.token_urlsafe(18)
        db.execute("""UPDATE questions SET state='working',work_token=?,work_until=?,
                      attempts=attempts+1 WHERE session=? AND device=? AND id=?""",
                   (token, now + work_timeout, *key))
    try:
        event = item["event"]
        if hosted is not None and hosted.allows(event):
            text = hosted(event, item["audio"])
        else:
            text = transcribe(item["audio"])
        transcript = text.strip()[:4000]
        state = "review"
    except Exception:
        transcript = None
        state = "failed" if item["attempts"] + 1 >= max_attempts else "queued"
    with store.transaction(write=True) as db:
        db.execute("""UPDATE questions SET state=?,transcript=?,work_token=NULL,work_until=NULL
                      WHERE session=? AND device=? AND id=? AND work_token=?""",
                   (state, transcript, *key, token))
    return True


def mirror_pending(store, redis_client, prefix="edith-voice"):
    """Rebuild the optional Redis notification streams from current SQLite work references."""
    with store.transaction() as db:
        rows = db.execute("""
            SELECT session,device,id,shard FROM questions
            WHERE state IN ('queued','working')
            ORDER BY shard,received,session,device,id
            """).fetchall()
    counts = Counter()
    for row in rows:
        key = f"{prefix}:{row['shard']}"
        reference = f"{row['session']}/{row['device']}/{row['id']}"
        # Atomic seen key plus notification. SQLite remains authoritative after Redis loss.
        with redis_client.pipeline() as pipeline:
            for _ in range(3):
                try:
                    seen = f"{key}:seen:{reference}"
                    pipeline.watch(seen)
                    if pipeline.exists(seen):
                        break
                    pipeline.multi()
                    pipeline.set(seen, "1", ex=86400)
                    pipeline.xadd(key, {"reference": reference}, maxlen=10000)
                    pipeline.execute()
                    counts[row["shard"]] += 1
                    break
                except Exception as exc:
                    from redis.exceptions import WatchError
                    if not isinstance(exc, WatchError):
                        raise
    return dict(counts)


def run_worker():
    import argparse
    import time

    from .store import VoiceStore

    parser = argparse.ArgumentParser(description="Run one local voice transcription worker")
    parser.add_argument("--model", required=True)
    parser.add_argument("--shard", type=int, choices=range(5), required=True)
    online = parser.add_mutually_exclusive_group()
    online.add_argument("--hosted-event", action="append", default=[])
    online.add_argument("--agora-event", action="append", default=[],
                        help="use Agora with local fallback for this event ID")
    parser.add_argument("--hosted-model", default="whisper-1")
    args = parser.parse_args()
    hosted = None
    if args.hosted_event:
        from .hosted import HostedTranscriber
        hosted = HostedTranscriber(opted_in_events=args.hosted_event, model=args.hosted_model)
    store = VoiceStore(os.environ["EDITH_VOICE_DB"])
    local = LocalWhisper(args.model)
    if args.agora_event:
        from .agora import AgoraError, AgoraTranscriber
        try:
            hosted = AgoraTranscriber(args.agora_event, local)
        except AgoraError as error:
            parser.error(str(error))
    while True:
        if not work_one(store, local, args.shard, hosted=hosted):
            time.sleep(0.5)


if __name__ == "__main__":
    run_worker()
