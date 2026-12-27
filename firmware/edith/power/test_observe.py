import unittest
from datetime import datetime, timedelta, timezone

from observe import Charge, read
from summary import summarize


def sample(t, charging, since=0, **overrides):
    return dict({"ms": t * 1000, "charging": charging, "since_ms": since * 1000, "host": 1,
                 "host_since_ms": 0, "mv": 4170, "boot": "boot", "reads": 19}, **overrides)


class ObserveTests(unittest.TestCase):
    def test_only_observed_intervals_count_across_separate_logs(self):
        def point(t, boot):
            return sample(t, 1, boot=boot, utc=datetime(2026, 1, 1, tzinfo=timezone.utc)
                          + timedelta(seconds=t))
        report = summarize([point(0, "a"), point(2, "a"), point(4, "b"),
                            point(24, "b"), point(26, "b")])
        self.assertEqual(report["charging_s"], 4)
        self.assertEqual(report["gap_s"], 22)
        self.assertIsNone(report["possible_end"])

    def test_parser_skips_unrelated_lines(self):
        class Port:
            data = iter([b"unrelated\n", b"I (2345) power: run 004abcef ms 2000 mv 3675 "
                         b"low 19/19 state 1 since 1000 host 1 since 111\r\n"])

            def write(self, query):
                assert query == b"p\n"

            def read_until(self, *args):
                return next(self.data)

        row = read(Port())
        self.assertEqual((row["boot"], row["mv"], row["low"]), ("004abcef", 3675, 19))

    def test_elapsed_excludes_high_confirmation_time_and_unknown_start(self):
        c = Charge()
        for t in range(10, 100, 2):
            self.assertIsNone(c.update(sample(t, 1, 2)))
        self.assertIsNone(c.update(sample(100, -1, 100)))
        for t in range(102, 162, 2):
            self.assertIsNone(c.update(sample(t, 0, 102)))
        self.assertEqual(c.update(sample(162, 0, 102)), 92)

    def test_no_false_end_after_gap_reboot_bad_voltage_or_usb_loss(self):
        for change in ({"boot": "new"}, {"host": 0}, {"host_since_ms": 95000},
                       {"mv": 3500}, {"mv": -1}, {"reads": 1}, {"ms": 130000}):
            c = Charge()
            for t in range(0, 100, 2):
                c.update(sample(t, 1))
            self.assertIsNone(c.update(sample(100, 0, 100, **change)))
            for t in range(102, 220, 2):
                self.assertIsNone(c.update(sample(t, 0, 100)))

    def test_high_alone_or_pulsing_is_not_completion(self):
        for state in (0, -1):
            c = Charge()
            for t in range(0, 300, 2):
                self.assertIsNone(c.update(sample(t, state)))


if __name__ == "__main__":
    unittest.main()
