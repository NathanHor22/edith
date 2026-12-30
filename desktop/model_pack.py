"""Prepare a local Faster-Whisper model pack or select an already verified copy."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile


FILES = ("model.bin", "config.json", "preprocessor_config.json", "tokenizer.json", "vocabulary.json")
REQUIRED = {"model.bin", "config.json", "tokenizer.json"}


def hashes(path):
    result = {}
    for name in FILES:
        if (path / name).is_file():
            with (path / name).open("rb") as stream:
                result[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    if not REQUIRED.issubset(result):
        raise ValueError("An offline model needs weights, config and tokenizer.")
    return result


def prepare(source, destination):
    manifest = hashes(source)
    destination.mkdir(parents=True, exist_ok=False)
    for name in manifest:
        shutil.copyfile(source / name, destination / name)
    (destination / "pack.json").write_text(json.dumps({"format": 1, "files": manifest}, indent=2), encoding="utf-8")


def configure(path, device, cuda_bin, known, home):
    if json.loads((path / "pack.json").read_text(encoding="utf-8")) != {"format": 1, "files": hashes(path)}:
        raise ValueError("Model pack does not match its manifest.")
    if device == "cuda" and cuda_bin and not all((cuda_bin / name).is_file()
            for name in ("cublas64_12.dll", "cublasLt64_12.dll")):
        raise ValueError("Missing CUDA libraries.")
    if known:
        unit, name = known
        if not re.fullmatch("ed33-[0-9a-f]{24}", unit) or not name.isprintable() or not 1 <= len(name.strip()) <= 48:
            raise ValueError("Invalid saved badge.")
    settings = {"model": str(path.resolve()), "device": device, "known_badge": known,
                "cuda_bin": str(cuda_bin.resolve()) if cuda_bin else None}
    home.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=home, delete=False, encoding="utf-8") as file:
        json.dump(settings, file)
    os.replace(file.name, home / "desktop.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument("--copy-from", type=Path, help="Copy a local model into a new pack first")
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--cuda-bin", type=Path)
    parser.add_argument("--known-badge", nargs=2, metavar=("UNIT", "NAME"))
    args = parser.parse_args()
    if args.copy_from:
        prepare(args.copy_from, args.pack)
    configure(args.pack, args.device, args.cuda_bin, args.known_badge, Path(os.environ["LOCALAPPDATA"]) / "EDITH")
    print("Verified local speech model and saved the desktop settings.")
