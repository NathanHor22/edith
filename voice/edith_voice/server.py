import os
from contextlib import asynccontextmanager
from threading import Event, Thread

from . import VoiceStore, create_app
from .api import opus_pool
from .dispatch import redis_client, relay


def app():
    store = VoiceStore(os.environ["EDITH_VOICE_DB"])
    codecs = opus_pool()

    @asynccontextmanager
    async def lifespan(_):
        stop = Event()
        publisher = client = None
        try:
            if os.environ.get("EDITH_REDIS_URL"):
                client = redis_client()
                publisher = Thread(target=relay, args=(store, client, stop), daemon=True)
                publisher.start()
            yield
        finally:
            stop.set()
            if publisher:
                publisher.join(6)
            if client:
                client.close()
            codecs.shutdown()
            store.close()

    return create_app(store, staff_token=os.environ["EDITH_VOICE_STAFF_TOKEN"], lifespan=lifespan,
                      codecs=codecs, screen_token=os.environ.get("EDITH_VOICE_SCREEN_TOKEN"))
