from unittest.mock import MagicMock
import pytest
from edith_venue.config import ConfigError, Settings
from edith_venue.delivery import HttpCloudSink, escape_cell


def test_event_scoped_route():
    sink = HttpCloudSink("https://worker.example/v1/events/{event_id}/finalise", "test-only")
    sink._client = MagicMock()
    for event in ["first", "second"]:
        sink.put_export({"event_id": event}, "fixture")
        assert sink._client.open.call_args.args[0].full_url == (
            f"https://worker.example/v1/events/{event}/finalise"
        )


@pytest.mark.parametrize("url", [
    "http://localhost.example/contacts", "http://127.0.0.1@example.org/",
    "https://{event_id}.example/contacts",
])
def test_fixed_host(url):
    with pytest.raises(ConfigError):
        Settings(":memory:", b"x" * 32, "x" * 32, cloud_export_url=url)


def test_contact_cells():
    for value in ["  =1+1", "\n123", "  ＋text", "@data"]:
        assert escape_cell(value) == "'" + value
    assert escape_cell("Research") == "Research"
