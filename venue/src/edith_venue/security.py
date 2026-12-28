"""Tokens, key derivation, receipt MACs and package signatures.

Device keys are derived from the master secret, so the database never stores a key that can
sign receipts. Bearer tokens are stored only as SHA-256 hashes.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from typing import Any, Iterable

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

RECEIPT_DOMAIN = "edith-receipt-v1"
WIPE_DOMAIN = "edith-wipe-v1"
SHARE_FIELDS = ("email", "phone", "linkedin")


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode()
    return hashlib.sha256(data).hexdigest()


def hash_token(token: str) -> str:
    return sha256_hex("edith-token\n" + token)


def new_operator_token() -> str:
    return "eop_" + secrets.token_urlsafe(32)


def _derive(master: bytes, label: str, *parts: str) -> bytes:
    return hmac.new(master, "\n".join((label, *parts)).encode(), hashlib.sha256).digest()


def receipt_key(master: bytes, event_id: str, assignment_id: str, device_id: str) -> bytes:
    """Per-assignment, per-device HMAC key the badge uses to sign receipts."""
    return _derive(master, "edith-device-receipt-key-v1", event_id, assignment_id, device_id)


def unit_id(factory_mac: bytes) -> str:
    if len(factory_mac) != 6:
        raise ValueError("Expected a six-byte factory ID")
    return "ed33-" + sha256_hex(factory_mac)[:24]


def unit_key(master: bytes, device_id: str) -> bytes:
    """Per-board factory credential. Never include it in an operator response."""
    return _derive(master, "edith-unit-v1", device_id)


def compact_receipt_key(unit: bytes, event_id: str, assignment_id: str) -> bytes:
    """Reconstruct the enrolled board's approval key without transmitting a signing key."""
    return _derive(unit, "edith-compact-receipt-v1", event_id, assignment_id)


def device_token(master: bytes, event_id: str, assignment_id: str) -> str:
    """Deterministic so a provisioning retry can re-issue the same package."""
    return "edt_" + _derive(master, "edith-device-token-v1", event_id, assignment_id).hex()


def receipt_message(
    *,
    receipt_id: str,
    event_id: str,
    encounter_id: str,
    assignment_id: str,
    peer_assignment_id: str,
    kind: str,
    consent_version: int,
    share: Iterable[str],
) -> bytes:
    """Line-oriented so badge firmware can build it without a JSON encoder."""
    lines = [
        RECEIPT_DOMAIN,
        receipt_id,
        event_id,
        encounter_id,
        assignment_id,
        peer_assignment_id,
        kind,
        str(consent_version),
        ",".join(sorted(share)),
    ]
    return "\n".join(lines).encode()


def wipe_message(event_id: str, assignment_id: str, device_id: str, operation_id: str) -> bytes:
    return "\n".join((WIPE_DOMAIN, event_id, assignment_id, device_id, operation_id)).encode()


def mac_hex(key: bytes, message: bytes) -> str:
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def verify_mac(key: bytes, message: bytes, mac: str) -> bool:
    return hmac.compare_digest(mac_hex(key, message), mac)


class PackageSigner:
    """Ed25519 key derived from the master secret; badges pin the public key at provisioning."""

    def __init__(self, master: bytes) -> None:
        seed = _derive(master, "edith-package-signing-v1")
        self._key = Ed25519PrivateKey.from_private_bytes(seed)
        raw = self._key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        self.public_key_hex = raw.hex()
        self.key_id = sha256_hex(raw)[:16]

    def sign(self, payload: dict[str, Any]) -> str:
        return self._key.sign(canonical_json(payload)).hex()
