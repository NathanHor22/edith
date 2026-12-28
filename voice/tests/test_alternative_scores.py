from pathlib import Path

from edith_voice.rojak import Drafts


def test_alternative_does_not_raise_primary_score(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "bench"))
    from score import evaluate

    scores = evaluate(["Harga RM50\tRM50", "没有票\t没有", "boleh tak\ttak"],
                      [Drafts("Harga RM15", "RM50"), Drafts("有票", "有票"), Drafts("boleh tak", None)])
    assert scores["missed_clips"] == [0, 1]
    assert scores["alternative_only"] == [0]
    assert scores["exact"] == 1
