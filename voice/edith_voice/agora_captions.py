"""Agora audio2text captions, adapted from Persephone's agora_captions.py.

Each collector belongs to one channel. Reject truncated messages, translations,
other speakers and unfinished captions instead of showing a partial question.
"""

import json


def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while pos < len(buf):
        b = buf[pos]
        result |= (b & 0x7F) << shift
        pos += 1
        if not b & 0x80:
            return result, pos
        shift += 7
        if shift > 63:
            break
    raise ValueError("truncated varint")


def _iter_fields(data):
    pos = 0
    while pos < len(data):
        tag, pos = _read_varint(data, pos)
        field, wire = tag >> 3, tag & 7
        if not field:
            raise ValueError("invalid field")
        if wire == 0:
            value, pos = _read_varint(data, pos)
        else:
            if wire == 2:
                size, pos = _read_varint(data, pos)
            elif wire in (1, 5):
                size = 8 if wire == 1 else 4
            else:
                raise ValueError("invalid wire type")
            if size > len(data) - pos:
                raise ValueError("truncated field")
            value = data[pos:pos + size]
            pos += size
        yield field, value


def _decode(payload):
    if payload.lstrip().startswith(b"{"):
        msg = json.loads(payload)
        if not isinstance(msg, dict):
            raise ValueError("invalid caption")
        return msg
    fields = {}
    words = []
    for number, value in _iter_fields(payload):
        if number == 10:
            word = dict(_iter_fields(value))
            words.append({"text": word[1].decode(), "is_final": word.get(4) == 1})
        else:
            fields[number] = value
    return {"seqnum": fields.get(3), "uid": fields.get(4), "words": words,
            "data_type": fields.get(13, b"transcribe").decode(),
            "sentence_id": fields.get(19)}


class CaptionCollector:
    def __init__(self, publisher):
        self.publisher = publisher
        self.finals = {}
        self.pending = False
        self.latest = -1
        self.updates = 0

    def feed(self, payload):
        if not payload or len(payload) > 65536:
            return
        try:
            msg = _decode(payload)
            if msg.get("uid") is not None and str(msg["uid"]) != str(self.publisher):
                return
            if msg.get("data_type", msg.get("dataType", "transcribe")) != "transcribe":
                return
            words = msg.get("words")
            if words is None:
                words = [{"text": msg["text"], "is_final": msg.get("is_final", msg.get("final"))}]
            text = " ".join(" ".join(w["text"] for w in words).split())
            if not text:
                return
            final = all(w.get("is_final") is True for w in words)
            seq = msg.get("seqnum")
            if seq is None:
                seq = self.latest + 1
            if type(seq) is not int or seq < 0:
                return
            sentence = msg.get("sentence_id")
            key = sentence if type(sentence) is int and sentence > 0 else seq
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            return
        if final:
            old = self.finals.get(key)
            if old and old[0] >= seq:
                return
            self.finals[key] = (seq, text)
        if seq >= self.latest:
            self.latest = seq
            self.pending = not final
        self.updates += 1

    def transcript(self):
        if self.pending:
            return ""
        return " ".join(text for _, text in sorted(self.finals.values()))
