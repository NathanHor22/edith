import csv
import io
import json
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from luma import AdapterError, GET, LIST, http_reader, stage


def guest(guest_id, status="approved", ticket="tkt-synthetic", **changes):
    suffix = guest_id.split("-", 1)[1]
    return {
        "id": guest_id,
        "approval_status": status,
        "user_name": f"Synthetic {suffix}",
        "user_email": f"{suffix}@example.test",
        "event_tickets": [{"id": ticket}] if ticket else [],
        "phone_number": "+60312345678",
        "registration_answers": [{"value": "private answer"}],
        **changes,
    }


class FakeLuma:
    def __init__(self, pages, refunds=None, details=None):
        self.pages = pages
        self.refunds = refunds or {}
        self.details = details or {}
        self.calls = []
        self.guests = {item["id"]: item for page in pages.values() for item in page["entries"]}

    def __call__(self, path, query):
        self.calls.append((path, query))
        if query["event_id"] != "evt-test":
            raise AssertionError("Unexpected Luma event")
        if path == LIST:
            return self.pages[query.get("pagination_cursor")]
        if path == GET:
            guest_id = query["id"]
            return self.details.get(guest_id, {
                **self.guests[guest_id],
                "is_ticket_key_invalidated": False,
                "event_ticket_orders": [{"amount_refunded": self.refunds.get(guest_id, 0)}],
            })
        raise AssertionError("Unexpected Luma path")


def page(entries, next_cursor=None):
    result = {"entries": entries, "has_more": next_cursor is not None}
    if next_cursor is not None:
        result["next_cursor"] = next_cursor
    return result


def rows(bundle):
    payload = bundle["import_request"]
    return list(csv.DictReader(io.StringIO(payload["csv"]))) if payload else []


class StagingTests(unittest.TestCase):
    def stage(self, pages, previous=None, **kwargs):
        api = FakeLuma(pages, **kwargs)
        return stage(api, "evt-test", "venue-test", previous)

    def test_real_pagination_and_stable_operation_with_minimal_csv(self):
        ada = guest("gst-ada", user_name='Ada, "test"')
        bob = guest("gst-bob")
        invited = guest("gst-ive", "invited")
        pages = {None: page([bob, ada], "cursor+/!"), "cursor+/!": page([ada, invited])}
        api = FakeLuma(pages)
        first = stage(api, "evt-test", "venue-test")
        self.assertEqual(first, self.stage({None: page([invited, ada, bob])}))
        self.assertEqual(api.calls[1][1]["pagination_cursor"], "cursor+/!")
        self.assertFalse(any("approval_status" in query for _, query in api.calls))
        self.assertEqual([call[1]["id"] for call in api.calls if call[0] == GET], ["gst-ada", "gst-bob"])
        ada_row, bob_row = rows(first)
        self.assertEqual(ada_row["external_id"], "luma-gst-ada")
        self.assertEqual(ada_row["name"], 'Ada, "test"')
        self.assertEqual(bob_row["delivery_email"], "bob@example.test")
        self.assertTrue(all(ada_row[key] == "0" for key in (
            "share_email", "share_phone", "share_linkedin", "networking_opt_in",
        )))
        self.assertNotIn("phone_number", str(first))
        self.assertNotIn("private answer", str(first))
        self.assertIsNone(self.stage(pages, first)["import_request"])

    def test_decline_partial_refund_and_ticket_removal_produce_cancellations(self):
        baseline = self.stage({None: page([guest("gst-ada"), guest("gst-bob"), guest("gst-joe")])})
        changed = {None: page([guest("gst-ada", "declined"), guest("gst-bob"), guest("gst-joe", ticket=None)])}
        bundle = self.stage(changed, baseline, refunds={"gst-bob": 10})
        self.assertFalse(bundle["blocked"])
        self.assertEqual([row["status"] for row in rows(bundle)], ["cancelled"] * 3)
        self.assertEqual({item["reason"] for item in bundle["review"]},
                         {"declined", "refund_or_invalidated_ticket", "no_current_ticket"})
        self.assertEqual(bundle, self.stage(changed, baseline, refunds={"gst-bob": 10}))
        self.assertIsNone(self.stage(changed, bundle, refunds={"gst-bob": 10})["import_request"])
        restored = self.stage({None: page([guest("gst-ada")])}, bundle)
        self.assertTrue(restored["blocked"])
        self.assertEqual(restored["review"][0]["reason"], "reinstatement_requires_review")

    def test_missing_active_guest_and_swapped_ticket_hold_the_batch(self):
        initial = self.stage({None: page([guest("gst-ada"), guest("gst-bob")])})
        changed = self.stage({None: page([guest("gst-bob", ticket="different")])}, initial)
        self.assertTrue(changed["blocked"])
        self.assertIsNone(changed["import_request"])
        self.assertEqual(changed["manifest"], initial["manifest"])
        self.assertEqual({flag["reason"] for flag in changed["review"]},
                         {"previously_active_guest_missing", "ticket_replaced_requires_review"})

    def test_conflicting_duplicate_page_and_concurrent_updates_fail(self):
        record = guest("gst-ada")
        with self.assertRaisesRegex(AdapterError, "Conflicting duplicate"):
            self.stage({None: page([record], "next"),
                        "next": page([guest("gst-ada", "declined")])})
        with self.assertRaisesRegex(AdapterError, "cursor is missing or repeated"):
            self.stage({None: page([record], "next"), "next": page([record], "next")})
        with self.assertRaisesRegex(AdapterError, "changed while reading"):
            self.stage({None: page([record])},
                       details={"gst-ada": guest("gst-ada", "declined")})
        with self.assertRaisesRegex(AdapterError, "missing ticket order"):
            self.stage({None: page([record])}, details={"gst-ada": record})

    def test_invalid_identity_and_multiple_tickets_are_held(self):
        data = {None: page([
            guest("gst-ada", user_email="invalid"),
            guest("gst-bob", event_tickets=[{"id": "first"}, {"id": "second"}]),
        ])}
        bundle = self.stage(data)
        self.assertTrue(bundle["blocked"])
        self.assertEqual({item["reason"] for item in bundle["review"]},
                         {"invalid_identity_for_venue", "multiple_tickets"})
        self.assertNotIn("invalid@example", str(bundle))
        with self.assertRaisesRegex(AdapterError, "Previous bundle is blocked"):
            self.stage(data, bundle)


    def test_http_reader_honors_retry_after_with_read_only_request(self):
        opener = Mock()
        url = "https://public-api.luma.com/v1/events/guests/list?event_id=evt-test"
        expected = page([])
        opener.open.side_effect = [
            HTTPError(url, 429, "rate limited", {"Retry-After": "17"}, None),
            io.BytesIO(json.dumps(expected).encode()),
        ]
        with patch("luma.build_opener", return_value=opener), patch("luma.time") as clock:
            clock.monotonic.return_value = 10
            self.assertEqual(http_reader("synthetic-test-key")(LIST, {"event_id": "evt-test"}), expected)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.full_url, url)
        self.assertEqual(request.get_header("X-luma-api-key"), "synthetic-test-key")
        self.assertEqual(opener.open.call_count, 2)
        clock.sleep.assert_called_with(17)


if __name__ == "__main__":
    unittest.main()
