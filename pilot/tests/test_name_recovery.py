"""Only independent evidence can support a near spelling in the event directory."""
from dataclasses import replace

import pytest

from pilot.note_store import Person, resolve
from test_notes import notebook, rig


DANIEL = Person("d", "Daniel Lim", "Signal Labs Sdn Bhd", True, False)
SARAH = Person("s", "Sarah Tan", "South Robotics", True, False)


@pytest.mark.parametrize("text", [
    "I met Danial Lim from Signal Labs. Send the drawings tomorrow.",
    "Jumpa Danie Lim dari Signal Labs Sdn. Bhd.",
    "Tadi saya jumpa Encik Danile Lim dekat Signal Labs. Hantar esok.",
    "I spoke to Daniell from Signal Labs.",
])
def test_company_supports_one_misheard_spelling(text):
    assert resolve(text, [DANIEL, SARAH]) == DANIEL


def test_prior_mutual_meeting_can_support_a_full_name():
    met = replace(DANIEL, met=True)
    assert resolve("I met Danial Lim. Call tomorrow.", [met]) == met
    assert resolve("I met Danial Lim.", [DANIEL]) is None
    assert resolve("Met Danial.", [met]) is None
    assert resolve("Met Danial Lim from Unknown.", [met]) is None


@pytest.mark.parametrize("text", [
    "Danial Lim from Signal Labs", "I met Danial Lee from Signal Labs",
    "I met Danial Lim from Signal Labs East", "Met Danial from Signal",
    "I met Daniel Liu from Signal Labs", "Maybe I met Danial Lim from Signal Labs",
    "I met Danial Lim from Signal Labs and Sarah Tan", "Met Danial Lim or Sarah Tan",
    "Met Dainal Lim from Signal Labs", "Met Danial Lim from Signel Labs",
    "I did not meet Danial Lim from Signal Labs", "I met Danial Lim from Signal Labs?",
])
def test_never_repair_contradictions_or_uncertainty(text):
    assert resolve(text, [DANIEL, SARAH]) is None


def test_all_conflicting_names_count_even_when_ineligible():
    collision = replace(DANIEL, key="other", name="Danyal Lim", eligible=False)
    assert resolve("Met Danial Lim from Signal Labs", [DANIEL, collision]) is None
    exact = replace(collision, name="Danial Lim", company="Another")
    assert resolve("Met Danial Lim from Signal Labs", [DANIEL, exact]) is None
    assert resolve("Met Danial Lim from Signal Labs", [replace(DANIEL, eligible=False)]) is None
    assert resolve("Met Danial Lim from Signal Labs", [DANIEL, replace(exact, eligible=True)]) is None
    assert resolve("Met Daniel Lim from Signal Labs", [DANIEL, collision]) == DANIEL


def test_new_collision_removes_a_link_without_changing_the_transcript(notebook):
    book, _, _ = notebook
    text = "Met Danial Lim from ABC Electronics. Send drawings."
    book.save("early", "one", text)
    assert book.preview()[0]["name"] == "Daniel Lim"
    book.conn.execute("UPDATE registrants SET name='Danyal Lim', company='ABC Electronics' "
                      "WHERE registrant_id='tan'")
    book.save("later", "two", text)
    assert all(row["text"] == text and "name" not in row for row in book.preview())
    book.conn.execute("UPDATE registrants SET name='Other' WHERE registrant_id='dan'")
    assert all("name" not in row for row in book.preview())


def test_crowded_roster_requires_one_independent_match():
    roster = [replace(DANIEL, key=str(i), name=f"Daniel Guest{i}") for i in range(499)]
    roster.append(DANIEL)
    assert resolve("I met Danial from Signal Labs", roster) is None
    assert resolve("I met Danial Lim from Signal Labs", roster) == DANIEL
