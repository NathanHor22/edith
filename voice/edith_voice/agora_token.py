"""Persephone's Agora AccessToken2 RTC builder, scoped to voice and captions.

Adapted from NathanHor22/persephone-codebase, worker/persephone_worker/providers/agora_token.py.
Upstream AgoraIO/Tools, DynamicKey/AgoraDynamicKey/python3. See AGORA-LICENSE.txt.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
import zlib
from collections import OrderedDict

VERSION = "007"


# --- primitive packers (little-endian, matching the official implementation) --
def _pack_uint16(x: int) -> bytes:
    return struct.pack("<H", int(x))


def _pack_uint32(x: int) -> bytes:
    return struct.pack("<I", int(x))


def _pack_string(value: bytes) -> bytes:
    return _pack_uint16(len(value)) + value


def _pack_map_uint32(m: dict[int, int]) -> bytes:
    ordered = OrderedDict(sorted(m.items(), key=lambda kv: int(kv[0])))
    out = _pack_uint16(len(ordered))
    for k, v in ordered.items():
        out += _pack_uint16(k) + _pack_uint32(v)
    return out


class _Service:
    def __init__(self, service_type: int) -> None:
        self._type = service_type
        self._privileges: dict[int, int] = {}

    def add_privilege(self, privilege: int, expire: int) -> None:
        self._privileges[privilege] = expire

    def service_type(self) -> int:
        return self._type

    def pack(self) -> bytes:
        return _pack_uint16(self._type) + _pack_map_uint32(self._privileges)


class ServiceRtc(_Service):
    kServiceType = 1
    kPrivilegeJoinChannel = 1
    kPrivilegePublishAudioStream = 2
    kPrivilegePublishVideoStream = 3
    kPrivilegePublishDataStream = 4

    def __init__(self, channel_name: str = "", uid: int | str = 0) -> None:
        super().__init__(ServiceRtc.kServiceType)
        self._channel_name = channel_name.encode("utf-8")
        self._uid = b"" if uid == 0 else str(uid).encode("utf-8")

    def pack(self) -> bytes:
        return super().pack() + _pack_string(self._channel_name) + _pack_string(self._uid)


# --- token --------------------------------------------------------------------
class AccessToken:
    def __init__(
        self,
        app_id: str = "",
        app_certificate: str = "",
        issue_ts: int = 0,
        expire: int = 900,
        *,
        salt: int | None = None,
    ) -> None:
        self.app_id = app_id
        self.app_certificate = app_certificate
        self.issue_ts = issue_ts or int(time.time())
        self.expire = expire
        # Official uses random.randint(1, 99999999); secrets is a safer source.
        self.salt = salt if salt is not None else secrets.randbelow(99999999) + 1
        self.services: dict[int, _Service] = {}

    def add_service(self, service: _Service) -> None:
        self.services[service.service_type()] = service

    def _signing(self) -> bytes:
        signing = hmac.new(
            _pack_uint32(self.issue_ts), self.app_certificate.encode("utf-8"), hashlib.sha256
        ).digest()
        return hmac.new(_pack_uint32(self.salt), signing, hashlib.sha256).digest()

    def _signing_info(self) -> bytes:
        info = (
            _pack_string(self.app_id.encode("utf-8"))
            + _pack_uint32(self.issue_ts)
            + _pack_uint32(self.expire)
            + _pack_uint32(self.salt)
            + _pack_uint16(len(self.services))
        )
        for service_type in sorted(self.services):
            info += self.services[service_type].pack()
        return info

    def build(self) -> str:
        signing_info = self._signing_info()
        signature = hmac.new(self._signing(), signing_info, hashlib.sha256).digest()
        content = _pack_string(signature) + signing_info
        return VERSION + base64.b64encode(zlib.compress(content)).decode("utf-8")


def build_rtc_publisher_token(app_id: str, app_certificate: str, channel_name: str,
                              uid: int, ttl_seconds: int) -> str:
    token = AccessToken(app_id, app_certificate, expire=ttl_seconds)
    service = ServiceRtc(channel_name, uid)
    for privilege in (ServiceRtc.kPrivilegeJoinChannel, ServiceRtc.kPrivilegePublishAudioStream,
                      ServiceRtc.kPrivilegePublishDataStream):
        service.add_privilege(privilege, ttl_seconds)
    token.add_service(service)
    return token.build()
