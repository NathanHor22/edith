import pytest

from edith_voice.grouping import suggest_group


@pytest.mark.parametrize(("question", "published"), [
    ("Could an event ticket cost RM150?", "Could an event ticket cost RM100?"),
    ("Adakah yuran tiket enam ringgit?", "Adakah yuran tiket lima ringgit?"),
    ("票价是二十吗？", "票价是三十吗？"),
    ("Is the range -2 to 5?", "Is the range +2 to 5?"),
    ("Is the temperature negative five?", "Is the temperature positive five?"),
    ("Is the increase >5%?", "Is the increase <5%?"),
    ("Should we disable wireless sync?", "Should we enable wireless sync?"),
    ("Badge boleh sync ke?", "Badge tak boleh sync ke?"),
    ("Will it sync?", "Won’t it sync?"),
    ("会同步吗？", "不会同步吗？"),
])
def test_different_amounts_and_polarity_veto_even_identical_vectors(question, published):
    assert suggest_group(lambda _: (1, 0), question, {"group": published}, 0.88) is None


def test_model_free_suggestion_uses_topic_and_keeps_the_published_wording():
    published = "What is the cost of the event ticket?"
    result = suggest_group(None, "How much would the event ticket cost?",
                           {"unrelated": "When does wireless sync work?", "group": published}, 0.88)
    assert result == {"group": "group", "representative": published, "similarity": 1.0}
