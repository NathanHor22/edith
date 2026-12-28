"""Offline P-256 signing for enrolled, per-device Edith applications."""
import argparse
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re

from cryptography.hazmat.primitives import hashes, serialization as pem
from cryptography.hazmat.primitives.asymmetric import ec

from pilot.kube32 import BOARD

MAX_PACKET = 2 * 1024 * 1024


def private_path(path):
    path = path.resolve()
    if path.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Keep private files outside the checkout")
    return path


def exclusive(path, data):
    with os.fdopen(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "wb") as file:
        file.write(data)


def verifier(key):
    return key.public_bytes(pem.Encoding.DER, pem.PublicFormat.SubjectPublicKeyInfo)


def initialize(folder, password):
    if len(password) < 20:
        raise ValueError("Use a strong signing password")
    folder = private_path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    der = verifier(key.public_key())
    header = "static const unsigned char edith_verifier[] = {" + ",".join(map(str, der)) + "};\n"
    if (folder / "edith_verifier.h").exists():
        raise FileExistsError("Existing verification key")
    exclusive(folder / "release.p8", key.private_bytes(
        pem.Encoding.PEM, pem.PrivateFormat.PKCS8, pem.BestAvailableEncryption(password)))
    exclusive(folder / "edith_verifier.h", header.encode())


def version(value):
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,2})(?:\.(?:0|[1-9][0-9]{0,2})){2}", value):
        raise ValueError("Use an increasing three-part release version")
    return tuple(map(int, value.split(".")))


@dataclass(frozen=True, repr=False)
class Image:
    device: str
    version: str
    digest: str
    data: bytes

    @property
    def manifest(self):
        return (f"edith-release-v1\n{BOARD}\n{self.device}\n{self.version}\n"
                f"{len(self.data)}\n{self.digest}").encode("ascii")

    @classmethod
    def parse(cls, data, device, unit_key, public):
        if (not isinstance(public, ec.EllipticCurvePublicKey) or not isinstance(public.curve, ec.SECP256R1)
                or not re.fullmatch("ed33-[0-9a-f]{24}", device) or len(unit_key) != 32
                or not 1024 <= len(data) <= MAX_PACKET - 101 or data[0] != 0xe9
                or data[12:14] != b"\x09\x00" or data[23] != 1 or data[32:36] != b"\x32\x54\xcd\xab"
                or data[80:86] != b"edith\x00" or b"\0" not in data[48:80]
                or data[-32:] != hashlib.sha256(data[:-32]).digest()
                or device.encode() not in data or unit_key not in data or verifier(public) not in data):
            raise ValueError("Mismatched application, enrollment or release key")
        text = data[48:80].split(b"\0", 1)[0].decode("ascii")
        version(text)
        return cls(device, text, data[-32:].hex(), data)


def sign(folder, unit, binary, password):
    folder, unit, binary = map(private_path, (folder, unit, binary))
    key = pem.load_pem_private_key((folder / "release.p8").read_bytes(), password)
    header = (unit / "edith_unit.h").read_text("ascii")
    match = re.search(r'#define EDITH_UNIT_ID "(ed33-[0-9a-f]{24})"', header)
    if not match:
        raise ValueError("Unknown unit")
    secret = bytes(map(int, header.split("{")[1].split("}")[0].split(",")))
    image = Image.parse(binary.read_bytes(), match[1], secret, key.public_key())
    signature = key.sign(image.manifest, ec.ECDSA(hashes.SHA256()))
    exclusive(binary.with_suffix(".sig"), signature)
    return image


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--keys", type=Path, required=True)
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("init")
    s = sub.add_parser("sign")
    s.add_argument("--unit", type=Path, required=True)
    s.add_argument("--image", type=Path, required=True)
    args = p.parse_args()
    try:
        password = os.environ.pop("EDITH_SIGNING_PASSWORD").encode()
        if args.action == "init":
            initialize(args.keys, password)
        else:
            image = sign(args.keys, args.unit, args.image, password)
            print("Signed", image.version, image.digest)
    except (KeyError, ValueError, TypeError, IndexError, OSError):
        p.exit(1, "Check private paths, enrollment, image version and signing credentials.\n")


if __name__ == "__main__":
    main()
