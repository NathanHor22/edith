"""The sample uses the venue controls but owns no hardware or persistent event."""
import time

from fastapi.testclient import TestClient

from pilot.sample_desk import GUESTS, QUESTIONS, sample_app


def test_disposable_event(tmp_path):
    base = "/venue/v1/events/sample"
    with TestClient(sample_app(tmp_path, "test-only")) as client:
        assert client.get(base + "/fleet").status_code == 403
        assert client.post(base + "/stage", json={"action": "status"}).status_code == 403
        client.headers["Authorization"] = "Bearer test-only"
        assert client.get("/venue/v1/events/other/fleet").status_code == 403
        frame = client.get(base + "/fleet").raise_for_status().json()
        assert frame["stage"] and not frame["wired"]
        assert len(frame["badges"]) == len(GUESTS)
        for badge in frame["badges"]:
            url = base + "/fleet/" + badge["control"]
            client.put(url, json={"included": False}).raise_for_status()
        assert client.post(base + "/stage", json={"action": "open"}).status_code == 409
        client.put(url, json={"included": True}).raise_for_status()

        def stage(action, **params):
            return client.post(base + "/stage", json=dict(action=action, **params)).raise_for_status().json()

        agenda = "9am Maya Chen - Demo\n10am Closing"
        preview = stage("preview", text=agenda)
        assert len(preview["rows"]) == 2
        stage("programme", version=preview["version"], text=agenda, day="2030-01-02")
        room = stage("status")
        assert room["connected"] == 1 and not room["anonymous"]
        assert stage("open", revision=room["revision"])["open"]
        deadline = time.monotonic() + 5
        while not (cards := stage("status")["cards"]) and time.monotonic() < deadline:
            time.sleep(.1)
        assert cards[0] == {"text": QUESTIONS[0], "count": 1}
        assert not stage("close")["cards"]
        assert not stage("status")["open"]
