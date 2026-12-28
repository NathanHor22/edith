import unittest

from fleet.board_trial import compare


def example():
    good = dict(seconds=43200, reserve_pct=20, unintended_recordings=0, lost_questions=0,
                wrong_connections=0, reconnect=True, offline_sync=True, undo=True,
                mic_clear=True, charging_access=True, wake_sleep=True, read=[19, 20], submit=[20, 20])
    return {"source": "synthetic", "pairs": [
        dict(id=str(i), first=first, matched_conditions=True, compact=good.copy(), touch=good.copy())
        for i, first in enumerate(("compact", "touch", "compact"))]}


class Comparison(unittest.TestCase):
    def test_simulations_cannot_select_hardware(self):
        trial = example()
        self.assertFalse(compare(trial)["eligible_for_wearer_review"])
        trial["source"] = "measured"
        self.assertEqual(compare(trial)["eligible_for_wearer_review"], ["compact", "touch"])
        trial["pairs"][1]["first"] = "compact"
        self.assertFalse(compare(trial)["eligible_for_wearer_review"])

    def test_any_lost_receipt_and_low_readability(self):
        trial = example()
        trial["source"] = "measured"
        trial["pairs"][0]["touch"]["read"] = [18, 20]
        trial["pairs"][1]["compact"]["lost_questions"] = 1
        trial["pairs"][2]["touch"]["reserve_pct"] = 19
        report = compare(trial)
        self.assertEqual(report["issues"], {"compact": ["lost_questions"], "touch": ["read", "runtime"]})
        self.assertFalse(report["eligible_for_wearer_review"])
        trial["pairs"][0]["touch"]["read"] = [21, 20]
        with self.assertRaises(ValueError):
            compare(trial)
