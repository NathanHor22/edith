import io
import wave


def _normalized_wav(audio):
    if not audio.startswith(b"OggS"):
        return audio
    import av

    output = io.BytesIO()
    resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
    with av.open(io.BytesIO(audio), format="ogg") as source, wave.open(output, "wb") as target:
        target.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        for frame in source.decode(audio=0):
            for pcm in resampler.resample(frame):
                target.writeframesraw(bytes(pcm.planes[0])[:pcm.samples * 2])
        for pcm in resampler.resample(None):
            target.writeframesraw(bytes(pcm.planes[0])[:pcm.samples * 2])
    return output.getvalue()


class HostedTranscriber:
    def __init__(self, *, opted_in_events, model="whisper-1", client=None):
        if isinstance(opted_in_events, str):
            raise TypeError("provide a collection of event IDs")
        self.opted_in_events = frozenset(opted_in_events)
        if not self.opted_in_events:
            raise ValueError("explicit hosted transcription event opt-in required")
        if client is None:
            from openai import OpenAI
            client = OpenAI(base_url="https://api.openai.com/v1", timeout=45, max_retries=0)
        self.client = client
        self.model = model

    def allows(self, event):
        return event in self.opted_in_events

    def __call__(self, event, audio):
        if not self.allows(event):
            raise PermissionError("event has not enabled hosted transcription")
        from .api import validate_wav
        from .opus import validate_opus

        if audio.startswith(b"OggS"):
            validate_opus(audio)
        wav = _normalized_wav(audio)
        validate_wav(wav)
        result = self.client.audio.transcriptions.create(
            model=self.model, file=("question.wav", wav, "audio/wav"),
        )
        return result.text
