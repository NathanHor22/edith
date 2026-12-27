import dataclasses
import secrets

import pytest

from conftest import ROSTER
from edith_venue import delivery
from edith_venue.delivery import DeliveryError


def meet(venue, e, x, y, share_x=None, share_y=None):
    enc = secrets.token_hex(16)
    venue.sync(e, x, x.receipt(enc, y, share=share_x), y.receipt(enc, x, share=share_y))
    return enc


@pytest.fixture
def people(venue, event):
    e, op = event
    return e, op, {x: venue.assign(e, op, f"syn-{x}", f"badge-{x}000") for x in "abcde"}


def assert_export_shape(data):
    assert set(data) == {"event_id", "version", "recipients"}
    assert isinstance(data["event_id"], str) and isinstance(data["version"], int) and data["version"] >= 1
    for r in data["recipients"]:
        assert set(r) == {"assignment_id", "delivery_email", "contacts"}
        for c in r["contacts"]:
            assert "name" in c and set(c) <= {"name", "company", "email", "phone", "linkedin"}
            assert all(isinstance(v, str) and v for v in c.values())


def test_consent_filtering(venue, people):
    e, op, p = people
    meet(venue, e, p["a"], p["e"])  # Echo opted out of networking: nothing either way
    meet(venue, e, p["b"], p["d"], share_y=["email"])  # Delta approved only email here
    meet(venue, e, p["a"], p["c"], share_x=["email", "phone", "linkedin"], share_y=["linkedin", "email"])
    preview = venue.client.get(f"/v1/events/{e}/preview", headers=op).json()["export"]
    by = {r["assignment_id"]: r["contacts"] for r in preview["recipients"]}

    assert p["e"].assignment_id not in by
    assert {c["name"] for c in by[p["a"].assignment_id]} == {"Guest Charlie"}
    # Charlie approved email in the receipt but does not permit it in their profile.
    assert by[p["a"].assignment_id] == [{"name": "Guest Charlie", "linkedin": "https://www.linkedin.com/in/synthetic-guest-charlie"}]
    assert by[p["b"].assignment_id] == [{"name": "Guest Delta", "company": "=Delta Co", "email": "delta@example.test"}]
    assert by[p["d"].assignment_id] == [{"name": "Guest Bravo", "company": "Bravo Ventures", "email": "bravo@example.test"}]

    # Later withdrawal of a permission removes it, even though the receipt approved it.
    withdrawn = ROSTER.replace("https://www.linkedin.com/in/synthetic-guest-charlie,false,false,true",
                               "https://www.linkedin.com/in/synthetic-guest-charlie,false,false,false")
    venue.import_csv(e, op, withdrawn)
    preview = venue.client.get(f"/v1/events/{e}/preview", headers=op).json()["export"]
    by = {r["assignment_id"]: r["contacts"] for r in preview["recipients"]}
    assert by[p["a"].assignment_id] == [{"name": "Guest Charlie"}]


def test_finalise_guards_versions_and_operator_export(venue, people):
    e, op, p = people
    enc_ab = meet(venue, e, p["a"], p["b"])
    r = venue.finalise(e, op)
    assert r.status_code == 409 and r.json()["error"]["details"]["unreturned_devices"] == 5
    assert venue.client.get(f"/v1/events/{e}/exports/latest", headers=op).status_code == 404

    opid = venue.op()
    body = {"operation_id": opid, "allow_unreturned": True}
    first = venue.client.post(f"/v1/events/{e}/finalise", json=body, headers=op).json()
    assert first["version"] == 1 and first["recipients"] == 2 and first["warnings"]["unreturned_devices"] == 5
    assert venue.client.post(f"/v1/events/{e}/finalise", json=body, headers=op).json() == first

    exported = venue.client.get(f"/v1/events/{e}/exports/1", headers=op).json()
    assert_export_shape(exported)
    assert exported == venue.client.get(f"/v1/events/{e}/exports/latest", headers=op).json()
    # Devices and other events' operators cannot read it.
    other = venue.create_event("other-evt")
    assert venue.client.get(f"/v1/events/{e}/exports/1", headers=other).status_code == 403
    dev = {"Authorization": f"Bearer {p['a'].token}"}
    assert venue.client.get(f"/v1/events/{e}/exports/1", headers=dev).status_code == 403

    # A late undo produces a new version that no longer includes the pair.
    venue.sync(e, op, p["a"].receipt(enc_ab, p["b"], kind="revoke", share=[]))
    second = venue.finalise(e, op, allow_unreturned=True).json()
    assert second["version"] == 2 and second["recipients"] == 0
    jobs = venue.client.get(f"/v1/events/{e}/deliveries", headers=op).json()["jobs"]
    assert {(j["version"], j["status"]) for j in jobs} == {(1, "pending")}


class Flaky:
    def __init__(self, inner, failures, permanent=False):
        self.inner, self.failures, self.permanent, self.calls = inner, failures, permanent, 0

    def send(self, message):
        self.calls += 1
        if self.calls <= self.failures:
            raise DeliveryError("smtp_unavailable", permanent=self.permanent)
        self.inner.send(message)


def _finalised(venue, people):
    e, op, p = people
    meet(venue, e, p["a"], p["b"])
    meet(venue, e, p["b"], p["d"])
    assert venue.finalise(e, op, allow_unreturned=True).status_code == 200
    return e, op, p


def test_delivery_retries_with_backoff_and_never_duplicates(make_venue, settings, clock, tmp_path):
    from edith_venue.db import connect
    from edith_venue.delivery import TestInboxTransport

    flaky = Flaky(TestInboxTransport(lambda: connect(settings.database_path), clock), failures=3)
    venue = make_venue(transport=flaky)
    op = venue.create_event("deliver-evt")
    venue.import_csv("deliver-evt", op)
    p = {x: venue.assign("deliver-evt", op, f"syn-{x}", f"badge-{x}000") for x in "abd"}
    e, op, p = _finalised(venue, ("deliver-evt", op, p))

    run = lambda: venue.client.post(f"/v1/events/{e}/deliveries/run", headers=op).json()
    assert run() == {"sent": 0, "retrying": 3, "failed": 0}
    assert run() == {"sent": 0, "retrying": 0, "failed": 0}  # not due yet
    clock.advance(settings.retry_base_seconds)
    assert run() == {"sent": 3, "retrying": 0, "failed": 0}
    clock.advance(10_000)
    assert run() == {"sent": 0, "retrying": 0, "failed": 0}

    inbox = venue.client.get(f"/v1/events/{e}/test-inbox", headers=op).json()["messages"]
    assert len(inbox) == 3
    to_bravo = next(m for m in inbox if m["to_address"] == "bravo.inbox@example.test")
    assert "Guest Alpha" in to_bravo["body"] and "Guest Delta" in to_bravo["body"]
    # Spreadsheet formula prefixes are neutralised in the CSV attachment.
    assert "'=Delta Co" in to_bravo["csv"] and "'+44 20 7946 0004" in to_bravo["csv"]
    summary = venue.client.get(f"/v1/events/{e}/deliveries", headers=op).json()
    assert summary["counts"] == {"sent": 3}
    assert "example.test" not in str(summary)  # job listings never expose addresses


def test_permanent_failure_and_operator_retry(make_venue, settings, clock):
    from edith_venue.db import connect
    from edith_venue.delivery import TestInboxTransport

    flaky = Flaky(TestInboxTransport(lambda: connect(settings.database_path), clock), failures=1, permanent=True)
    venue = make_venue(transport=flaky)
    op = venue.create_event("perm-evt")
    venue.import_csv("perm-evt", op)
    a, b = (venue.assign("perm-evt", op, f"syn-{x}", f"badge-{x}000") for x in "ab")
    meet(venue, "perm-evt", a, b)
    venue.finalise("perm-evt", op, allow_unreturned=True)
    assert venue.client.post("/v1/events/perm-evt/deliveries/run", headers=op).json() == {"sent": 1, "retrying": 0, "failed": 1}
    jobs = venue.client.get("/v1/events/perm-evt/deliveries", headers=op).json()["jobs"]
    assert [j["last_error"] for j in jobs if j["status"] == "failed"] == ["smtp_unavailable"]
    assert venue.client.post("/v1/events/perm-evt/deliveries/retry-failed", headers=op).json() == {"requeued": 1}
    assert venue.client.post("/v1/events/perm-evt/deliveries/run", headers=op).json()["sent"] == 1


class Crash(BaseException):
    pass


def test_crash_after_send_is_retried_once(venue, people, clock, settings):
    e, op, p = _finalised(venue, people)
    ctx = venue.client.app.state.ctx
    real = ctx.transport

    class SendThenCrash:
        def send(self, message):
            real.send(message)
            raise Crash()  # process dies before the job is marked sent

    conn = ctx.connect()
    try:
        with pytest.raises(Crash):
            delivery.run_deliveries(conn, dataclasses.replace(ctx, transport=SendThenCrash()), e, 1)
    finally:
        conn.close()
    states = [j["status"] for j in venue.client.get(f"/v1/events/{e}/deliveries", headers=op).json()["jobs"]]
    assert states.count("sending") == 1
    clock.advance(settings.send_lease_seconds + 1)
    assert venue.client.post(f"/v1/events/{e}/deliveries/run", headers=op).json()["sent"] == 3
    assert len(venue.client.get(f"/v1/events/{e}/test-inbox", headers=op).json()["messages"]) == 3


def test_cloud_export_disabled_by_default(venue, people):
    e, op, p = _finalised(venue, people)
    r = venue.client.post(f"/v1/events/{e}/cloud-export/run", headers=op)
    assert r.status_code == 409 and r.json()["error"]["code"] == "cloud_export_disabled"
