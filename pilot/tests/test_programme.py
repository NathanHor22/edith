from base64 import b64encode
from datetime import datetime
import io

import httpx
import pytest

from pilot import programme_import as source
from pilot.programme import Programme, label
from test_pilot import checked, new_event, rig
from test_stage_service import configured

DAY = "2026-12-31"
START = int(datetime.fromisoformat(DAY+"T09:00+08:00").timestamp())
SAMPLE = """Malaysia AI Conference
9am - 9.30am Nathan Hor - Wearables
9.30am Q&A
9.45am Coffee break
10am Daniel Lim - Robotics
11am-12pm Lunch"""
NAMES = {"12ABCDEF": "Nathan Hor", "34567890": "Daniel Lim"}


def test_wearable_labels_preserve_words():
    assert label("Battery Life for Wearable Devices", 20) == "Battery Life"
    assert label("AI   &   Robotics", 20) == "AI & Robotics"
    assert label("A" * 25, 20) == "A" * 20
    assert label("Room 1 - Hall B", 13) == "Room 1 - Hall"


def test_parse_and_recover_delay(tmp_path):
    draft = source.preview(SAMPLE, NAMES)
    assert draft["omitted"] == 1 and not draft["estimated"]
    rows = draft["rows"]
    assert rows[0]["code"] == "12ABCDEF" and rows[0]["title"] == "Wearables"
    assert [r["kind"] for r in rows] == ["talk", "qa", "break", "talk", "fixed"]
    plan = Programme(tmp_path/"agenda.db", "field")
    plan.replace(DAY, 480, rows, NAMES)
    assert plan.cue(START, "Nathan Hor") == "UP 1 0"
    with pytest.raises(ValueError):
        plan.act("begin", 1, START, "Daniel Lim")
    plan.act("begin", 1, START + 12*60, "Nathan Hor")
    assert plan.cue(START + 12*60, "Nathan Hor") == "TIMER 2 1800"
    assert plan.cue(START + 12*60, "Other") == "CLEAR"
    view = plan.snapshot(START+12*60)
    assert "owner" not in str(view)
    # Use 10 minutes from Q&A and two from coffee.
    assert [r["startLive"]-START for r in view["items"]] == [720,2520,2820,3600,7200]
    plan = Programme(tmp_path/"agenda.db", "field")
    assert plan.running
    with pytest.raises(ValueError):
        plan.act("finish", 1, START + 41*60)
    plan.act("finish", 2, START + 52*60)
    projection = plan.snapshot(START+52*60)["items"]
    assert projection[4]["conflict"]
    assert projection[2]["endLive"] - projection[2]["startLive"] == 600
    assert len(plan.packets(START+52*60)) == 4


def test_extract_word_excel_and_csv():
    from docx import Document
    from openpyxl import Workbook
    word = Document()
    word.add_paragraph("09:00 Start")
    file = io.BytesIO()
    word.save(file)
    assert source.extract("test.docx", b64encode(file.getvalue())) == "09:00 Start"
    x = Workbook()
    x.active.append(["09:00", "Opening", "Nathan Hor", "Hall 2"])
    file = io.BytesIO()
    x.save(file)
    text = source.extract("test.xlsx", b64encode(file.getvalue()))
    draft = source.preview(text, NAMES)
    assert draft["estimated"] and draft["rows"][0]["room"] == "Hall 2"
    text = source.extract("test.csv", b64encode(b"start,minutes,title,room\n2026-12-31T10:30+08:00,15,Q&A,Main"))
    assert source.preview(text, {})["rows"][0]["end"] == 645


def test_luma_and_error_cases(monkeypatch):
    def page(req):
        assert req.url.host == "luma.com" and "x-luma-api-key" not in req.headers
        return httpx.Response(200, text="<p>9am Opening</p><p>10am Talk</p>")
    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **k: client(transport=httpx.MockTransport(page), **k))
    assert len(source.preview(source.luma("https://luma.com/abc"), {})["rows"]) == 2
    with pytest.raises(ValueError):
        source.luma("https://luma.com.example.org/abc")
    for bad in ("10:00-11:00 Demo\n10:30 Lunch", "No times", "25:00 Talk", "10am Demo | | | BAD"):
        with pytest.raises(ValueError):
            source.preview(bad, NAMES)
    assert not source.preview("10am Nathan Hor - Hi", {**NAMES, "456": "Nathan Hor"})["rows"][0]["code"]


def test_api_500_agendas_one_push_per_revision(configured, rig):
    client, admin, _ = rig
    auth, badge = new_event(client, admin, "field", "unit")
    url = "/venue/v1/events/field/stage"
    body = {"action": "preview", "text": "9am Synthetic Guest - Demo\n10am Break"}
    draft = checked(client.post(url, headers=auth, json=body))
    assert draft["rows"][0]["code"] == badge["assignment_id"][:8].upper()
    body.update(action="programme", offset=480, day="1970-01-01", version=draft["version"])
    data = checked(client.post(url, headers=auth, json=body))
    assert data["programme"]["version"] == 1
    assert client.post(url, headers=auth, json=body).status_code == 409
    s = configured[0]
    logs = [[] for _ in range(500)]
    for i, log in enumerate(logs):
        s.room.attach(i, log.append)
    s.distribute(1001)
    s.distribute(1002)
    assert all(len([m for m in log if m.startswith("PLAN ")]) == 2 for log in logs)
    s.speaker("wrong", "begin", 1)
    assert not s.programme.running
    s.speaker(badge["assignment_id"], "begin", 1)
    assert s.programme.running
    s.distribute(1003)
    assert all(log.count("BEGAN") == 1 for log in logs)


def test_luma_hours_are_a_draft_only(monkeypatch, configured, rig):
    import json
    client, admin, _ = rig
    auth, _ = new_event(client, admin, "field", "unit")
    url = "/venue/v1/events/field/stage"
    event = {"@type": "Event", "name": "Practice | Room",
             "startDate": "2024-02-01T15:30:00.000+08:00",
             "endDate": "2024-02-01T16:30:00.000+08:00",
             "description": "March 2030. Guests to be announced."}

    def page(req):
        assert req.url.host == "luma.com" and "x-luma-api-key" not in req.headers
        return httpx.Response(200, text=(
            '<style>\n8am not a talk\n</style><script type="application/ld+json">'
            + json.dumps(event) + '</script><p>Welcome</p>'))

    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(page), **kw))
    body = dict(action="preview", text="https://luma.com/fixture")
    def fetch():
        return client.post(url, headers=auth, json=body)
    result = checked(fetch())
    assert result["luma"] == dict(day="2024-02-01", offset=480, hours="15:30–16:30", single=True)
    assert result["rows"] == [dict(start=930, end=990, title="Practice Room", speaker="",
                                   code="", room="Main", kind="talk")]
    assert not configured[0].programme.state["items"]
    event["description"] = "\u200b3:30\u00a0pm Opening\n\u200b4pm Q&A"
    schedule = checked(fetch())
    assert not schedule["luma"]["single"]
    assert [r["kind"] for r in schedule["rows"]] == ["talk", "qa"]
    event["description"] = "3:30pm-4:20pm Opening\n4pm Q&A"
    assert fetch().status_code == 422  # Never hide a broken agenda behind a single row.
    event["description"] = "Welcome"
    event["endDate"] = "2024-02-02T16:30:00+08:00"
    assert fetch().status_code == 422
    assert not configured[0].programme.state["items"]
