from pathlib import Path
import unittest

from matches.compiler import compile_event
from matches.handoff import badge_payload
from matches.jsonio import strict_json


class HandoffTest(unittest.TestCase):
    def test_only_reciprocal_opted_in_peers_make_compact_cards(self):
        event = strict_json(Path(__file__).with_name("example.json").read_text(encoding="utf-8-sig"))
        event["event_id"] = "synthetic-meetup"
        for index, attendee in enumerate(event["attendees"], 1):
            attendee["id"] = f"{index:032x}"
        first, second = [row["id"] for row in event["attendees"][:2]]
        compiled = compile_event(event)
        a = badge_payload(compiled, event["event_id"], first)
        b = badge_payload(compiled, event["event_id"], second)
        self.assertEqual(len(a), 39)
        self.assertEqual(len(b), 39)
        self.assertEqual(a[:32], second)
        self.assertEqual(b[:32], first)
        self.assertEqual(a[32:37], b[32:37])
        self.assertNotEqual(a[37:], b[37:])
        event["attendees"][1]["enabled"] = False
        opted_out = compile_event(event)
        for assignment in (first, second):
            self.assertEqual(badge_payload(opted_out, event["event_id"], assignment), "-")
        with self.assertRaises(ValueError):
            badge_payload(compiled, "different-meetup", first)
