import asyncio
from pathlib import Path

import pytest

from pilot.stage_service import StageService
from test_pilot import checked, new_event, rig
from test_stage import Output


@pytest.fixture
def configured(monkeypatch, tmp_path):
    services = []

    def factory(settings, store):
        s = StageService(settings, store, "field", tmp_path, Output())
        s.room.attach("test", lambda _: None)
        s.room.reader = lambda _: "A question"
        services.append(s)
        return s

    monkeypatch.setattr(StageService, "configured", staticmethod(factory))
    return services


def test_scoped_stage_controls(configured, rig):
    client, admin, clock = rig
    op, _ = new_event(client, admin, "field", "test-radio")
    other, _ = new_event(client, admin, "second", "second-radio")
    base = "/venue/v1/events/field"
    status = {"action": "status"}
    assert checked(client.get(base + "/fleet", headers=op))["stage"]
    assert client.post(base + "/stage", json=status).status_code in (401, 403)
    assert client.post(base + "/stage", json=status, headers=other).status_code == 403
    assert client.post("/venue/v1/events/second/stage", json=status, headers=other).status_code == 404
    service = configured[0]
    assert service.candidates() == {}
    service.eligible = True
    def command(action, revision=0, code=200):
        return checked(client.post(base + "/stage", json=dict(action=action, revision=revision), headers=op), code)
    assert command("open")["open"]
    command("open", code=409)
    muted = command("mute")
    assert muted["state"] == "Answering"
    command("next", code=409)
    assert command("next", muted["revision"])["state"] == "Ready"
    assert not command("close")["open"]


def test_fleet_uses_active_socket_and_expires_stale_stage_snapshot(configured, rig):
    import time
    client, admin, clock = rig
    op, badge = new_event(client, admin, "field", "test-radio")
    def report():
        return checked(client.get("/venue/v1/events/field/fleet", headers=op))
    s = configured[0]
    users = frozenset({badge["assignment_id"]})
    s.store.stage_presence = time.monotonic(), True, users, users
    assert report()["badges"][0]["voice"] == "online"
    assert report()["open_rooms"] == 1
    s.store.stage_presence = time.monotonic(), False, frozenset(), users
    assert report()["badges"][0]["voice"] == "reconnecting"
    s.store.stage_presence = time.monotonic()-10, True, users, users
    assert report()["badges"][0]["voice"] == "offline"
    assert report()["open_rooms"] == 0


def test_operator_loss_stops_playback():
    async def scenario():
        s = StageService(None, None, "field", Path("."), Output())
        s.room.control("open", 0)
        task = asyncio.create_task(s.monitor())
        await asyncio.sleep(.01)
        assert not s.room.open
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    asyncio.run(scenario())


def test_auto_connect_only_resolves_the_authorised_stage(configured, rig):
    client, admin, _ = rig
    op, badge = new_event(client, admin, "field", "badge-a")
    foreign, _ = new_event(client, admin, "another", "badge-b")
    path = "/venue/v1/stage/connection"
    device = {"Authorization": "Bearer " + badge["credentials"]["device_token"]}
    for auth in ({}, admin, foreign, device, {"Authorization": "Bearer invalid"}):
        denied = client.get(path, headers=auth)
        assert denied.status_code in (401, 403) and "field" not in denied.text
    response = client.get(path, headers=op)
    assert checked(response) == {"event": "field"}
    assert response.headers["cache-control"] == "no-store"


def test_finish_racing_the_last_unseen_card_pauses_before_clearing(configured, rig):
    client, admin, _ = rig
    op, badge = new_event(client, admin, "field", "badge-a")
    service = configured[0]
    room = service.room
    service.eligible = True
    user = badge["assignment_id"]
    room.detach("test")
    room.attach(user, lambda _: None)

    def command(action, **body):
        return checked(client.post("/venue/v1/events/field/stage", headers=op, json=dict(action=action, **body)))

    opened = command("open_board")
    assert room.post_card(user, "How much?", "how much")
    held = command("end_board", after=opened["cursor"], revision=opened["revision"])
    assert held["open"] and held["held"] and held["cards"][0]["text"] == "How much?"
    assert not command("end_board", after=held["cursor"], revision=held["revision"])["open"]
