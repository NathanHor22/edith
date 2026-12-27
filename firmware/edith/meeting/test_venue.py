"""Drive real C peers and verify their signed receipts through FastAPI in-process."""

import ctypes as C
import hashlib
import hmac
import json
import secrets
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient
from edith_venue import Settings, create_app

CAP = 512
HERE = Path(__file__).resolve().parent
SIGN = C.CFUNCTYPE(C.c_bool, C.c_void_p, C.c_void_p, C.c_size_t, C.c_void_p)


def main():
    dll = C.CDLL(str(HERE / "build" / "meeting_fixture.dll"))
    dll.fixture_key_slot.argtypes = [C.c_uint]
    dll.fixture_key_slot.restype = C.c_void_p
    dll.run_meeting.argtypes = [C.c_char_p, C.c_char_p, C.c_char_p, C.c_uint16, SIGN, C.c_void_p]
    dll.run_meeting.restype = C.c_int
    dll.fixture_ack.argtypes = [C.c_char_p, SIGN]
    dll.fixture_ack.restype = C.c_bool

    with tempfile.TemporaryDirectory() as temp:
        config = Settings(database_path=str(Path(temp) / "venue.sqlite3"),
                          master_secret=secrets.token_bytes(32), admin_token=secrets.token_urlsafe(32))
        with TestClient(create_app(config)) as client:
            event = secrets.token_hex(16)
            url = f"/v1/events/{event}"
            admin = {"Authorization": "Bearer " + config.admin_token}
            response = client.post("/v1/events", headers=admin, json={"event_id": event, "name": "Fixture"})
            assert response.status_code == 201, response.json()
            operator = {"Authorization": "Bearer " + response.json()["operator_token"]}
            csv = "external_id,name,delivery_email\na,Fixture A,a@example.test\nb,Fixture B,b@example.test\n"
            response = client.post(url + "/roster/import", headers=operator,
                                   json={"operation_id": "fixture-roster", "csv": csv})
            assert response.status_code == 200, response.json()
            packages = []
            for suffix in "ab":
                response = client.post(url + "/assignments", headers=operator, json={
                    "operation_id": "fixture-assign-" + suffix,
                    "registrant_id": suffix, "device_id": "badge-fixture-" + suffix,
                })
                assert response.status_code == 201, response.json()
                packages.append(response.json()["package"])
            keys = {
                dll.fixture_key_slot(i): bytes.fromhex(p["credentials"]["receipt_key"])
                for i, p in enumerate(packages)
            }

            @SIGN
            def sign(ctx, message, length, out):
                if ctx not in keys:
                    return False
                value = hmac.digest(keys[ctx], C.string_at(message, length), hashlib.sha256)
                C.memmove(out, value, len(value))
                return True

            data = C.create_string_buffer(CAP * 4)
            result = dll.run_meeting(event.encode(), *(p["assignment_id"].encode() for p in packages),
                                     packages[0]["consent_version"], sign, data)
            assert result == 0, f"C fixture failed at line {result}"
            approvals_and_revokes = [
                json.loads(C.string_at(C.addressof(data) + i * CAP)) for i in range(4)
            ]
            a, b, revoke_a, revoke_b = approvals_and_revokes
            assert a["share"] == ["email", "linkedin", "phone"]
            assert b["share"] == revoke_a["share"] == revoke_b["share"] == []
            assert len({item["receipt_id"] for item in approvals_and_revokes}) == 4
            assert len({item["encounter_id"] for item in approvals_and_revokes}) == 1
            assert "Fixture only" not in str(approvals_and_revokes)

            def sync(item, index):
                token = packages[index]["credentials"]["device_token"]
                answer = client.post(url + "/receipts", headers={"Authorization": "Bearer " + token},
                                     json={"receipts": [item]})
                assert answer.status_code == 200, answer.json()
                return answer.json()["results"][0]

            assert sync(a, 0)["encounter_state"] == "pending"
            assert sync(b, 1)["encounter_state"] == "saved"
            assert sync(a, 0)["status"] == "duplicate"
            assert dll.fixture_ack(a["receipt_id"].encode(), sign)
            damaged = {**revoke_a, "mac": ("0" if revoke_a["mac"][0] != "0" else "1") + revoke_a["mac"][1:]}
            assert sync(damaged, 0)["reason"] == "bad_signature"
            assert sync(revoke_a, 0)["encounter_state"] == "revoked"
            assert sync(revoke_b, 1)["encounter_state"] == "revoked"
            assert sync(b, 1)["encounter_state"] == "revoked"
    print("Two C peers saved, restored and revoked a venue-verified encounter.")

if __name__ == "__main__":
    main()
