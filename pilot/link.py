"""One-badge pilot sockets. Expose only the two authenticated upload calls over TLS."""
from __future__ import annotations

import ipaddress
import re
import secrets
import socket
import ssl
import tempfile
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Thread

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from starlette.responses import Response

LOCAL = "127.0.0.1"
PRIVATE = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
ROUTES = {
    "POST": re.compile(rb"/voice/v1/sessions/[a-zA-Z0-9_-]{1,90}/permits"),
    "PUT": re.compile(rb"/voice/v1/questions/[a-zA-Z0-9_-]{1,90}/audio"),
}


def check_address(host):
    address = ipaddress.IPv4Address(host)
    if str(address) != LOCAL and not any(address in network for network in PRIVATE):
        raise ValueError("select localhost or a specific private IPv4 address on the laptop")
    return address


def upload_only(app):
    async def gate(scope, receive, send):
        if scope["type"] != "http":
            raise RuntimeError("badge listener accepts HTTP requests only")
        route = ROUTES.get(scope["method"])
        if (scope["scheme"] != "https" or not route or scope["query_string"] or
                not route.fullmatch(scope["raw_path"]) or
                scope["raw_path"] != scope["path"].encode("ascii")):
            return await Response(status_code=404)(scope, receive, send)
        await app(scope, receive, send)
    return gate


@dataclass(frozen=True)
class Link:
    desk: str
    host: str
    port: int
    ca: bytes

    @property
    def badge(self):
        return f"https://{self.host}:{self.port}"

    def client_context(self):
        # Match the ESP-IDF build: only this CA, IPv4 SAN and TLS 1.2.
        context = ssl.create_default_context(cadata=self.ca.decode("ascii"))
        context.maximum_version = ssl.TLSVersion.TLSv1_2
        return context


def tls_config(app, address):
    """Fresh root and leaf per trial. Only the public CA goes to the badge."""
    now = datetime.now(timezone.utc)
    signer = ec.generate_private_key(ec.SECP256R1())
    key = ec.generate_private_key(ec.SECP256R1())
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Edith temporary pilot")])
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(address))])

    def certificate(name, public_key, root):
        builder = (x509.CertificateBuilder().subject_name(name).issuer_name(issuer)
                   .serial_number(x509.random_serial_number()).public_key(public_key)
                   .not_valid_before(now - timedelta(minutes=2))
                   .not_valid_after(now + timedelta(minutes=30))
                   .add_extension(x509.BasicConstraints(ca=root, path_length=0 if root else None), critical=True)
                   .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
                   .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()),
                                  critical=False)
                   .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                                                key_encipherment=False, data_encipherment=False,
                                                key_agreement=False, key_cert_sign=root, crl_sign=root,
                                                encipher_only=False, decipher_only=False), critical=True))
        if not root:
            builder = (builder.add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), False)
                       .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False))
        return builder.sign(signer, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)

    ca = certificate(issuer, signer.public_key(), True)
    with tempfile.TemporaryDirectory(prefix="edith-link-") as temp:
        leaf, private = Path(temp) / "leaf.pem", Path(temp) / "key.pem"
        password = secrets.token_urlsafe(32)
        leaf.write_bytes(certificate(subject, key.public_key(), False))
        private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.BestAvailableEncryption(password.encode())))
        config = uvicorn.Config(upload_only(app), lifespan="off", access_log=False, proxy_headers=False,
                                ws="none", log_level="error", ssl_certfile=str(leaf),
                                ssl_keyfile=str(private), ssl_keyfile_password=password,
                                timeout_graceful_shutdown=5)
        config.load()
        config.ssl_keyfile_password = None
    return config, ca


@contextmanager
def listener(config, address, port):
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as sock:
        sock.bind((address, port))
        assigned = sock.getsockname()[1]
        server = uvicorn.Server(config)
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            until = time.monotonic() + 15
            while not server.started:
                if not thread.is_alive() or time.monotonic() > until:
                    raise RuntimeError("could not start pilot listener")
                time.sleep(0.02)
            yield assigned
        finally:
            server.should_exit = True
            thread.join(10)
            if thread.is_alive():
                raise RuntimeError("pilot listener failed to stop")


@contextmanager
def serve(app, host=LOCAL, *, badge_port=0):
    address = check_address(host)
    tls, ca = tls_config(app, address)
    # The console owns app startup and shutdown. Stop uploads before closing
    # the attached assignment and receipt stores.
    private = uvicorn.Config(app, proxy_headers=False, access_log=False, log_level="error",
                             timeout_graceful_shutdown=5)
    with listener(private, LOCAL, 0) as desk, listener(tls, str(address), badge_port) as port:
        yield Link(f"http://{LOCAL}:{desk}", str(address), port, ca)
