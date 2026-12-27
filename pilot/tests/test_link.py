"""Open real, loopback-only TLS sockets. Nothing on USB or a public interface."""
import os
import secrets
import socket
import ssl

import httpx
import pytest

from edith_venue.config import Settings
from pilot.launcher import create_app
from pilot.link import check_address, serve
from pilot.replay import replay, sample
from test_pilot import bearer, checked, clip, new_event, provision, session


@pytest.fixture
def pilot(tmp_path):
    settings = Settings(database_path=str(tmp_path / "venue.db"),
                        master_secret=secrets.token_bytes(32), admin_token=secrets.token_urlsafe(32))
    screen = secrets.token_urlsafe(32)
    app = create_app(settings, tmp_path / "voice.db", screen_token={"trial": screen})
    with (serve(app) as link, httpx.Client(base_url=link.desk, trust_env=False) as desk,
          httpx.Client(base_url=link.badge, trust_env=False, verify=link.client_context()) as badge):
        operator, assignment = new_event(desk, bearer(settings.admin_token), "trial", "unit-1")
        identity = provision(desk, operator, assignment)
        sid = session(desk, "trial", operator)
        yield link, desk, badge, operator, bearer(screen), sid, identity
    for url in (link.desk, link.badge):
        with pytest.raises(OSError):
            socket.create_connection(("127.0.0.1", httpx.URL(url).port), timeout=1)


def test_scoped_listener_and_screen_token(pilot):
    link, desk, badge, operator, projector, sid, identity = pilot
    permits = f"/voice/v1/sessions/{sid}/permits"
    assert badge.post(permits, json={"question": "q"}).status_code == 401
    response = badge.post(permits, json={"question": "q"}, headers=identity)
    assert response.status_code == 200
    assert response.extensions["network_stream"].get_extra_info("ssl_object").version() == "TLSv1.2"
    for path in ["/venue/docs", "/voice/live", f"/voice/v1/sessions/{sid}/live", "/docs", permits]:
        assert badge.get(path, headers=operator).status_code == 404
    assert badge.post("/voice/v1/events/trial/sessions", headers=operator).status_code == 404
    assert badge.post(permits + "?other=1", headers=identity).status_code == 404
    assert badge.post(permits.replace("permits", "per%6dits"), headers=identity).status_code == 404
    assert desk.get("/voice/live").status_code == 200
    for view in ("speaker", "moderator"):
        assert desk.get(f"/voice/v1/sessions/{sid}/live?view={view}", headers=projector).status_code == 401
    assert desk.get(f"/voice/v1/sessions/{sid}/live", headers=operator).status_code == 401
    with desk.stream("GET", f"/voice/v1/sessions/{sid}/live", headers=projector) as stage:
        assert stage.status_code == 200
        assert '"received"' not in next(stage.iter_lines())
    with pytest.raises(httpx.ConnectError):
        httpx.get(link.badge, trust_env=False)
    with socket.create_connection((link.host, link.port), timeout=2) as tcp:
        with pytest.raises(ssl.SSLCertVerificationError):
            link.client_context().wrap_socket(tcp, server_hostname="wrong.example.test")


def test_https_durable_receipt_and_replay(pilot):
    import hashlib

    _, desk, badge, operator, _, sid, identity = pilot
    permits = f"/voice/v1/sessions/{sid}/permits"
    args = {"json": {"question": "one"}, "headers": identity}
    lease = checked(badge.post(permits, **args))
    data = clip()
    headers = {**identity, "X-Permit": lease["token"], "X-Session": sid, "Content-Type": "audio/wav",
               "X-SHA256": hashlib.sha256(data).hexdigest()}
    receipt = checked(badge.put("/voice/v1/questions/one/audio", headers=headers, content=data))
    assert receipt == checked(badge.post(permits, **args))["receipt"]
    assert receipt["sha256"] == headers["X-SHA256"]
    assert desk.get(f"/voice/v1/sessions/{sid}/questions/{identity['X-Device']}/one/audio",
                    headers=operator).content == data


@pytest.mark.parametrize("fault, expected, delay", [
    ("receipt", ["POST", "PUT", "POST"], 1),
    ("before_commit", ["POST", "PUT", "POST", "PUT"], 1),
    ("busy", ["POST", "POST", "PUT"], 2),
])
def test_native_client_recovers_over_tls(pilot, monkeypatch, fault, expected, delay):
    library = os.environ.get("EDITH_PROTOCOL_LIBRARY")
    if not library:
        pytest.skip("Set EDITH_PROTOCOL_LIBRARY to the compiled badge protocol")
    _, desk, badge, operator, projector, sid, identity = pilot
    source = os.environ.get("EDITH_SYNTHETIC_WAV")
    data = sample(source) if source else clip()
    request = badge.request
    waits = []

    def once(method, *args, **kwargs):
        if not waits and fault == "busy":
            return httpx.Response(429, headers={"Retry-After": "1"})
        if not waits and fault == "before_commit" and method == "PUT":
            raise httpx.WriteError("synthetic disconnect")
        return request(method, *args, **kwargs)

    monkeypatch.setattr(badge, "request", once)
    assert replay(library, badge, identity, sid, data, lose_receipt=fault == "receipt",
                  sleep=waits.append) == expected
    assert waits == [delay]
    with desk.stream("GET", f"/voice/v1/sessions/{sid}/live?view=moderator", headers=operator) as panel:
        assert '"received":1' in next(panel.iter_lines())
    with desk.stream("GET", f"/voice/v1/sessions/{sid}/live", headers=projector) as stage:
        frame = next(stage.iter_lines())
        assert '"received"' not in frame and '"published":0' in frame


@pytest.mark.parametrize("address", ["0.0.0.0", "8.8.8.8", "::", "localhost", "169.254.1.1"])
def test_restrict_bind_addresses(address):
    with pytest.raises(ValueError):
        check_address(address)
    assert str(check_address("192.168.2.10")) == "192.168.2.10"
