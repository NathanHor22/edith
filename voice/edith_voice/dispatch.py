"""Optional Redis/Upstash wakeups. Work leases, audio and receipts stay on site."""
import hashlib
import logging
import os
import re
from collections import defaultdict
from urllib.parse import urlsplit

from .store import SHARDS

log = logging.getLogger(__name__)
TTL = 3600
BATCH = 125

# Both keys share a Redis hash slot. Rebuild automatically if the stream goes
# missing. Always append before marking seen. These are hints, never receipts.
PUBLISH = """
if redis.call('EXISTS', KEYS[1]) == 0 then
  redis.call('DEL', KEYS[2])
end
local n = 0
for i=2,#ARGV do
  if redis.call('HEXISTS', KEYS[2], ARGV[i]) == 0 then
    redis.call('XADD', KEYS[1], 'MAXLEN', 2000, '*', 'ref', ARGV[i])
    redis.call('HSET', KEYS[2], ARGV[i], 1)
    n = n + 1
  end
end
redis.call('EXPIRE', KEYS[1], ARGV[1])
redis.call('EXPIRE', KEYS[2], ARGV[1])
return n
"""


def redis_client():
    from redis import Redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    url = os.environ.get("EDITH_REDIS_URL", "")
    parsed = urlsplit(url)
    loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if (not parsed.hostname or parsed.query or parsed.fragment or
            not (parsed.scheme == "rediss" or (parsed.scheme == "redis" and loopback))):
        raise ValueError("use a TLS Redis URL without query parameters, or loopback Redis")
    return Redis.from_url(url, decode_responses=True, socket_connect_timeout=2,
                          socket_timeout=3, retry=Retry(NoBackoff(), 0), max_connections=4)


def keys(prefix, shard):
    prefix = prefix or os.environ.get("EDITH_REDIS_PREFIX", "edith-voice")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", prefix):
        raise ValueError("invalid Redis namespace")
    base = f"{prefix}:{{{shard}}}"
    return base + ":ready", base + ":seen"


def pending(store):
    with store.transaction() as db:
        rows = db.execute("""SELECT session,device,id,shard FROM questions
                             WHERE state IN ('queued','working') AND audio IS NOT NULL
                             ORDER BY shard,received,session,device,id""").fetchall()
    shards = defaultdict(list)
    for row in rows:
        # The session is a random venue ID. No raw identifiers leave the venue.
        value = f"{row['session']}/{row['device']}/{row['id']}"
        shards[row["shard"]].append(hashlib.sha256(value.encode()).hexdigest())
    return shards


def publish(client, shards, prefix=None):
    order = []
    with client.pipeline(transaction=False) as pipe:
        for shard, refs in shards.items():
            for offset in range(0, len(refs), BATCH):
                pipe.eval(PUBLISH, 2, *keys(prefix, shard), TTL, *refs[offset:offset + BATCH])
                order.append(shard)
        results = pipe.execute()
    counts = defaultdict(int)
    for shard, count in zip(order, results, strict=True):
        if count:
            counts[shard] += count
    return dict(counts)


def mirror_pending(store, redis_client, prefix=None):
    return publish(redis_client, pending(store), prefix)


def relay(store, client, stop, prefix=None):
    """One background publisher per venue. Never hold a DB lock during I/O."""
    from redis.exceptions import RedisError
    known = set()
    ticks = 0
    delay = 1
    while not stop.is_set():
        current = pending(store)
        if ticks % 120 == 0:
            known.clear()
        delta = {s: [r for r in refs if r not in known] for s, refs in current.items()}
        try:
            if any(delta.values()):
                publish(client, delta, prefix)
        except RedisError:
            log.warning("Redis relay unavailable. Local processing continues.")
            known.clear()
            stop.wait(delay)
            delay = min(delay * 2, 30)
            continue
        known = {r for refs in current.values() for r in refs}
        delay = 1
        ticks += 1
        stop.wait(0.5)


def listen(client, wake, stop, shard=None, prefix=None):
    """One nonblocking stream reader per pool. Never trust a hint to claim a job."""
    from redis.exceptions import RedisError
    shards = range(SHARDS) if shard is None else [shard]
    offsets = {keys(prefix, i)[0]: "0-0" for i in shards}
    delay = 0.25
    while not stop.is_set():
        try:
            updates = client.xread(offsets, count=128)
            for key, items in updates:
                if items:
                    offsets[key] = items[-1][0]
                    wake.set()
            delay = 0.25 if updates else min(delay * 2, 3)
        except RedisError:
            log.warning("Redis listener unavailable. Local processing continues.")
            delay = min(max(1, delay * 2), 30)
        stop.wait(delay)
