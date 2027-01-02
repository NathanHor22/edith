"""Held-out synthetic text and frame checks. No recording or model required."""
import pytest

from pilot.conversation import grounded, suggestions
from pilot.stage import FRAME
from test_conversation import fixture, light, link, a, b


@pytest.mark.parametrize("text,kind,when", [
    ("Saya akan hantar prototype esok pagi.", "promise", "esok pagi"),
    ("I'll share the demo next Friday.", "promise", "next Friday"),
    ("我会明天发送样品。", "promise", "明天"),
    ("Kami akan email the price list minggu depan.", "promise", "minggu depan"),
    ("We are looking for a PCB maker.", "opportunity", None),
    ("I can introduce a supplier.", "offer", None),
    ("Please arrange a meeting.", "follow_up", None),
])
def test_verbatim_only(text, kind, when):
    row, = suggestions(text)
    assert row["kind"] == kind and row.get("when") == when
    assert row["words"] == text and row["owner"] == "unknown"
    assert not grounded(lambda _: [dict(row, owner="them"), dict(row, words="I will send $5")], text)


@pytest.mark.parametrize("text", [
    "If there's time I will call tomorrow.", "He says I will send it.",
    "Saya belum janji akan hantar demo.", "Sekiranya boleh saya akan hantar.",
    "如果有空我会发送样品。", "小明说我会发送样品。", "I'll send it tomorrow?",
    "I will not send it.", "Could you send that?", "Maybe I can introduce my supplier.",
])
def test_abstain(text):
    assert not list(suggestions(text))


def test_repeated_words_distinct_deadlines_and_bounded_onset():
    assert len(list(suggestions("I'll email tomorrow. I'll email tomorrow! I'll email Monday."))) == 2
    room, m, log, now = fixture()
    for user in (a, b):
        m.choice(user, True)
    link(room)
    key = light(room, m, log)
    s = m.by_user[a]
    for _ in range(30):
        m.frame(s, bytes(FRAME))
    assert len(s.lead) == FRAME*8 and not s.audio
    m.frame(s, bytes([6])*FRAME)
    assert len(s.audio) == FRAME*9 and s.voiced == 1
    room.receive(b, f"DROP {key}".encode())
    assert not s.lead and not s.audio and not m.drafts
