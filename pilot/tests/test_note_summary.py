import pytest

from pilot.note_summary import highlights


def test_next_steps_are_verbatim_and_scoped_to_their_clause():
    assert highlights("Met Derek. He needs a PCB supplier. I promised a quote on Tuesday. "
                      "Call him tomorrow morning.") == [
        dict(kind="opportunity", words="He needs a PCB supplier."),
        dict(kind="promise", words="I promised a quote on Tuesday.", when="Tuesday"),
        dict(kind="follow_up", words="Call him tomorrow morning.", when="tomorrow morning"),
    ]


@pytest.mark.parametrize("text", [
    "Don't send a demo.", "Maybe call tomorrow.", "She will send the files.",
    "Can I call him?", "Jangan hantar esok.", "不用发给他。", "We met on Tuesday.",
])
def test_does_not_assign_unspoken_work(text):
    assert highlights(text) == []


def test_mixed_context_and_multiple_days():
    assert highlights("Saya janji hantar quotation esok. 他需要传感器。我会明天联系。") == [
        dict(kind="promise", words="Saya janji hantar quotation esok.", when="esok"),
        dict(kind="opportunity", words="他需要传感器。"),
        dict(kind="promise", words="我会明天联系。", when="明天"),
    ]
    assert "when" not in highlights("Call Friday or Monday.")[0]
