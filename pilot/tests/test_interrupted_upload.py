"""Simulate interruption at the card, radio and venue boundaries without USB."""
import asyncio
import hashlib
import secrets
from types import SimpleNamespace

import httpx
import pytest

from pilot import questions as q
from test_pilot import clip, new_event, provision, rig, session


@pytest.mark.parametrize("fault", ["slow_card", "lost_before_commit", "lost_after_commit", "revoked"])
def test_interrupted_question_stays_with_original_assignment(rig, monkeypatch, fault):
    client, admin, clock = rig
    operator, badge = new_event(client, admin, "conference", "test-badge")
    auth = provision(client, operator, badge)
    sid = session(client, "conference", operator)
    data, qid = clip(), secrets.token_hex(16)
    digest = hashlib.sha256(data).hexdigest()
    meta = f"{sid} {qid} {digest} {len(data)} 60000"
    window = dict(id=sid, opens=clock[0], deadline=clock[0]+60, finish=clock[0]+80)
    monkeypatch.setattr(q, "time", SimpleNamespace(time=lambda: clock[0]))
    store = client.app.state.voice_store
    actions = []

    class Badge:
        async def request(self, command, length=None):
            actions.append(command.split()[0])
            if command == f"GET {sid} {qid}":
                if fault == "slow_card" and len(actions) == 1:
                    clock[0] += 30
                if fault == "revoked":
                    store.revoke_device("conference", auth["X-Device"])
                return data
            assert command == f"ACK {sid} {qid} {digest}"
            return b"SAVED"

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app), base_url="http://pilot") as http:
            put = http.put
            puts = []

            async def interrupt(*args, **kwargs):
                puts.append(1)
                if len(puts) == 1 and fault == "lost_before_commit":
                    raise httpx.ReadTimeout("connection dropped")
                response = await put(*args, **kwargs)
                if len(puts) == 1 and fault == "lost_after_commit":
                    response.raise_for_status()
                    raise httpx.ReadTimeout("confirmation lost")
                return response

            monkeypatch.setattr(http, "put", interrupt)
            radio = Badge()
            slots = asyncio.Semaphore(1)

            async def upload():
                return await q.collect(http, radio, auth, window, q.CLIP.fullmatch("CLIP " + meta), slots)

            if fault == "slow_card":
                assert await upload() == "queued" and not puts
            else:
                with pytest.raises(httpx.HTTPStatusError if fault == "revoked" else httpx.ReadTimeout):
                    await upload()
            assert not slots.locked() and actions == ["GET"]
            if fault == "lost_after_commit":
                clock[0] += 81  # upload grace ended, assignment still valid
                assert await q.recover(http, radio, auth, "main", None,
                                       q.PENDING.fullmatch("PENDING " + meta)) == "saved"
                assert len(puts) == 1 and actions == ["GET", "ACK"]
                clock[0] = badge["expires_at"] + 1
                with pytest.raises(httpx.HTTPStatusError) as expired:
                    await q.recover(http, radio, auth, "main", None,
                                    q.PENDING.fullmatch("PENDING " + meta))
                assert expired.value.response.status_code == 401
                assert actions == ["GET", "ACK"]
            elif fault != "revoked":
                assert await upload() == "saved"
                assert actions == ["GET", "GET", "ACK"]
        with store.transaction() as db:
            rows = [tuple(row) for row in db.execute("SELECT session,id,digest FROM questions")]
            assert rows == ([] if fault == "revoked" else [(sid, qid, digest)])

    asyncio.run(run())
