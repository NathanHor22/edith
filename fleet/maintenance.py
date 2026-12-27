"""Review a single Kube32 canary using saved API evidence."""

import re

from .observe import identifier, integer


def digest(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("expected a full lowercase SHA-256")
    return value


def review(data):
    def result(decision, reason, rollback_verified=False):
        return {"decision": decision, "reason": reason, "rollback_verified": rollback_verified}

    if data["live_session"] is not False or data["maintenance_window"] is not True:
        return result("stop", "maintenance window required and live sessions must be closed")
    for field in ("recipient_disclosure", "acknowledged_record_lost", "unsafe_reassignment"):
        if data["safety"].get(field) is not False:
            return result("stop", f"unsafe or missing evidence: {field}")
    if data["management_available"] is not True:
        return result("hold", "management unavailable; preserve local operation")

    board = identifier(data["board"], "board")
    chip = identifier(data["chip"], "chip")
    name = identifier(data["worker"], "worker")
    uid = identifier(data["uid"], "uid")
    ring = identifier(data["ring"], "ring")
    previous = digest(data["previous_sha256"])
    candidate = digest(data["candidate_sha256"])
    if previous == candidate:
        raise ValueError("candidate and previous image must differ")
    rollout = data["rollout"]
    expected_selector = {"kube32.io/chip": chip, "kube32.io/board": board,
                         "ring": ring, "node-role.kubernetes.io/worker": ""}
    if (rollout["spec"].get("nodeSelector") != expected_selector or
            rollout["spec"].get("sha256") != candidate):
        return result("stop", "rollout does not match board, canary ring and candidate")
    if data["paused_selection_verified"] is not True:
        return result("stop", "missing evidence that paused selection was verified")
    status = rollout["status"]
    if status.get("targets") != [{"name": name, "uid": uid}]:
        return result("stop", "expected exactly the pinned canary name and UID")

    node = data["node"]
    metadata = node["metadata"]
    labels = metadata.get("labels", {})
    if (metadata.get("name") != name or metadata.get("uid") != uid or
            any(labels.get(key) != value for key, value in expected_selector.items()) or
            "node-role.kubernetes.io/control-plane" in labels):
        return result("stop", "canary identity, role or label mismatch")
    annotations = metadata.get("annotations", {})
    if annotations.get("kube32.io/firmware-chip") != chip:
        return result("stop", "reported firmware target mismatch")
    slot_bytes = annotations.get("kube32.io/firmware-slot-bytes", "0")
    if not isinstance(slot_bytes, str) or not re.fullmatch(r"[0-9]+", slot_bytes):
        raise ValueError("invalid update slot size")
    image_bytes = integer(data["image_bytes"], "image_bytes")
    if not 0 < image_bytes <= int(slot_bytes):
        return result("stop", "candidate does not fit a reported update slot")
    if data["signed_board_image_verified"] is not True:
        return result("stop", "missing signed board image verification")

    conditions = {item["type"]: item for item in node["status"]["conditions"]}
    update = conditions.get("FirmwareUpdate", {}).get("reason")
    ready = conditions.get("Ready", {}).get("status") == "True"
    running = annotations.get("kube32.io/firmware-sha256")
    confirmed = annotations.get("kube32.io/firmware-state") == "Confirmed"
    phase = status.get("phase")
    failed_image = annotations.get("kube32.io/firmware-failed")
    if phase == "Failed" or update in {"RolledBack", "UpdateFailed"} or failed_image == candidate:
        verified = (phase == "Failed" and update == "RolledBack" and ready and confirmed
                    and running == previous and failed_image == candidate)
        reason = "canary reverted to the confirmed baseline" if verified else "canary failed; rollback unverified"
        return result("stop", reason, verified)
    if phase == "Complete":
        if not (ready and confirmed and running == candidate):
            return result("stop", "completion disagrees with canary evidence")
        if data["expected_fault"] is not False:
            return result("stop", "fault-injection candidate did not roll back")
        return result("canary_pass", "review a separate rollout before expanding")
    if phase in {"Paused", "Blocked", "Progressing"}:
        return result("hold", f"canary {phase.lower()}")
    return result("stop", "unknown rollout phase")
