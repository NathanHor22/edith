import os

from . import VoiceStore, create_app


def app():
    return create_app(VoiceStore(os.environ["EDITH_VOICE_DB"]),
                      staff_token=os.environ["EDITH_VOICE_STAFF_TOKEN"])
