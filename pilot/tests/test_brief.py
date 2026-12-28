import json

import pytest

from pilot.note_summary import highlights
from test_notes import notebook, rig


def test_group_by_revalidated_guest_and_prioritise_promises(notebook):
    book, _, _ = notebook
    profile = json.dumps({"offers": "PCB testing, firmware", "needs": "sensors",
                          "event_goal": "PRIVATE GOAL"})
    book.conn.execute("UPDATE registrants SET profile_json=? WHERE registrant_id='guest'", (profile,))
    for i, text in enumerate([
        "Met Daniel Tan. He can supply sensors.",
        "Met Daniel Lim. He needs PCB testing. Send a sample tomorrow.",
        "Met Daniel from ABC Electronics. I promised drawings on Monday. Send a sample tomorrow.",
        "Met Daniel. Call on Friday.",
        "Met Daniel. Hantar esok.",
    ]):
        book.save(str(i), "hash", text)
    report = book.brief()
    first, second = report["people"]
    assert first["name"] == "Daniel Lim" and first["notes"] == 2
    assert first["actions"] == [
        dict(kind="promise", words="I promised drawings on Monday.", when="Monday"),
        dict(kind="follow_up", words="Send a sample tomorrow.", when="tomorrow")]
    assert first["related_topics"] == ["PCB testing"] and "suggestion" not in first
    assert second["name"] == "Daniel Tan" and second["related_topics"] == ["sensors"]
    assert second["context"][0]["kind"] == "offer" and not second["actions"]
    assert second["suggestion"].startswith("Ask for an example")
    assert report["unlinked"] == ["Met Daniel. Call on Friday.", "Met Daniel. Hantar esok."]
    assert all(value not in str(report) for value in ("@example.test", "PRIVATE GOAL", book.assignment))
    assert not book.conn.execute("SELECT * FROM test_inbox").fetchall()
    book.conn.execute("UPDATE registrants SET networking_opt_in=0 WHERE registrant_id='guest'")
    assert not book.brief()["people"] and len(book.brief()["unlinked"]) == 5


def test_missing_facts_and_mixed_languages(notebook):
    book, _, _ = notebook
    book.save("one", "hash", "Jumpa Daniel Tan. Dia perlukan sensor. Saya janji hantar demo esok.")
    book.save("two", "hash", "I met Daniel Lim. 他需要传感器。")
    book.save("three", "hash", "Met Daniel Lim. Maybe call him.")
    first, second = book.brief()["people"]
    assert first["actions"][0]["when"] == "esok"
    assert second["context"] == [{"kind": "opportunity", "words": "他需要传感器。"}]
    assert second["other_notes"] == ["Met Daniel Lim. Maybe call him."]
    assert second["suggestion"].startswith("Ask what") and not second["actions"]


@pytest.mark.parametrize("text", [
    "She said I will call him.", "I will send it unless cancelled.", "我不会联系。",
    "I might introduce them.", "Jangan hantar demo.", "He can help?", "I will not send it.",
])
def test_uncertainty_does_not_turn_into_a_promise(text):
    assert not highlights(text)


def test_brief_obeys_active_assignment(notebook):
    book, _, clock = notebook
    book.save("one", "hash", "I met Daniel Lim. Call tomorrow.")
    clock[0] += 100
    with pytest.raises(ValueError):
        book.brief()
