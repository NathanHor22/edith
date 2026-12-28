from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .deps import EVENT_ID_PATTERN

Hex32 = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Hex64 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
OperationId = Annotated[str, Field(pattern=r"^[A-Za-z0-9._:-]{8,128}$")]
RegistrantId = Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,64}$")]
DeviceId = Annotated[str, Field(pattern=r"^[A-Za-z0-9:_-]{4,64}$")]
ShareField = Literal["email", "phone", "linkedin"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateEventIn(Strict):
    event_id: Annotated[str, Field(pattern=EVENT_ID_PATTERN)]
    name: Annotated[str, Field(min_length=1, max_length=200)]


class ImportRosterIn(Strict):
    operation_id: OperationId
    csv: str


class AssignIn(Strict):
    operation_id: OperationId
    registrant_id: RegistrantId
    device_id: DeviceId


class RevokeIn(Strict):
    operation_id: OperationId
    reason: Annotated[str, Field(min_length=1, max_length=200)]


class ReceiptIn(Strict):
    """A badge-signed approval or revocation for one encounter. See README for the MAC format."""

    receipt_id: Hex32
    event_id: Annotated[str, Field(pattern=EVENT_ID_PATTERN)]
    encounter_id: Hex32
    assignment_id: Hex32
    peer_assignment_id: Hex32
    kind: Literal["approve", "revoke"]
    consent_version: Annotated[int, Field(ge=1)]
    share: Annotated[list[ShareField], Field(max_length=3)] = []
    mac: Hex64

    @field_validator("share")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("share fields must be unique")
        return sorted(value)


class ReceiptBatchIn(Strict):
    # Records are validated one by one so a bad record never blocks the rest of the batch.
    receipts: Annotated[list[dict[str, Any]], Field(min_length=1)]


class ReturnIn(Strict):
    operation_id: OperationId
    receipts: list[dict[str, Any]] = []
    journal_receipt_ids: list[Hex32] = []
    wipe_proof: Hex64 | None = None
    force_reason: Annotated[str, Field(min_length=1, max_length=200)] | None = None


class BadgeProof(Strict):
    challenge: Hex32
    nonce: Hex32
    state: Literal["empty", "bound", "expired"]
    proof: Hex64


class BadgeChallenge(BadgeProof):
    action: Literal["show", "wipe", "inspect", "read"]
    pixels_sha256: Hex64 | None = None
    index: Annotated[int, Field(ge=0, le=21)] | None = None
    inventory: Annotated[list[Hex32], Field(max_length=21)] = []


class LinkPeer(BadgeProof):
    assignment_id: Hex32


class LinkTrial(Strict):
    central: LinkPeer
    peripheral: LinkPeer
    meeting: bool = False
    save: bool = False


class ResolveIn(Strict):
    operation_id: OperationId
    decision: Literal["release", "reject"]


class FinaliseIn(Strict):
    operation_id: OperationId
    allow_unreturned: bool = False


class RunJobsIn(Strict):
    limit: Annotated[int, Field(ge=1, le=500)] = 50
