import io
import struct


def _crc_entry(byte):
    value = byte << 24
    for _ in range(8):
        shifted = (value << 1) & 0xffffffff
        value = shifted ^ 0x04c11db7 if value & 0x80000000 else shifted
    return value


_OGG_CRC = tuple(_crc_entry(byte) for byte in range(256))


def validate_opus(data):
    try:
        import av
    except ImportError:
        raise ValueError("Ogg Opus support is disabled") from None
    if len(data) < 47 or data[:6] != b"OggS\x00\x02" or data[26:28] != b"\x01\x13":
        raise ValueError("invalid Ogg Opus beginning")
    head = data[28:47]
    if (head[:10] != b"OpusHead\x01\x01" or head[18] != 0
            or struct.unpack_from("<I", head, 12)[0] != 16000):
        raise ValueError("expected mono Opus with 16 kHz source rate")
    serial = data[14:18]
    position = 0
    page = 0
    ended = False
    while position < len(data):
        if ended or len(data) - position < 27 or data[position:position + 5] != b"OggS\x00":
            raise ValueError("invalid Ogg page")
        flags = data[position + 5]
        sequence = struct.unpack_from("<I", data, position + 18)[0]
        if (flags & ~7 or (page and flags & 2) or sequence != page
                or data[position + 14:position + 18] != serial):
            raise ValueError("invalid Ogg page sequence")
        ended = bool(flags & 4)
        lacing_size = data[position + 26]
        payload_start = position + 27 + lacing_size
        end = payload_start + sum(data[position + 27:payload_start])
        if end > len(data):
            raise ValueError("truncated Ogg page")
        checksum = struct.unpack_from("<I", data, position + 22)[0]
        crc = 0
        page_bytes = data[position:position + 22] + bytes(4) + data[position + 26:end]
        for byte in page_bytes:
            crc = ((crc << 8) & 0xffffffff) ^ _OGG_CRC[(crc >> 24) ^ byte]
        if crc != checksum:
            raise ValueError("invalid Ogg checksum")
        position = end
        page += 1
    if not ended:
        raise ValueError("missing Ogg end marker")
    try:
        with av.open(io.BytesIO(data), format="ogg") as stream:
            if len(stream.streams) != 1 or stream.streams[0].codec_context.name != "opus":
                raise ValueError("expected one Opus audio stream")
            samples = 0
            for frame in stream.decode(audio=0):
                if frame.sample_rate != 48000 or frame.layout.nb_channels != 1:
                    raise ValueError("expected mono Opus")
                samples += frame.samples
                if samples > 20 * 48000:
                    raise ValueError("Opus recording exceeds 20 seconds")
            if not samples:
                raise ValueError("empty or corrupt Opus recording")
    except av.error.FFmpegError:
        raise ValueError("invalid Opus recording") from None
