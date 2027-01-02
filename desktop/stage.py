"""Prepare the offline Windows service in a fresh staging directory."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent


def stage(folder):
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12):
        raise SystemExit("Use the Windows x64 Python 3.12 pilot environment")
    folder.mkdir(parents=True, exist_ok=False)
    runtime = folder / "runtime"
    runtime.mkdir()
    base = Path(sys.base_prefix)
    for path in [base / "python.exe", base / "LICENSE.txt", *base.glob("*.dll")]:
        shutil.copy2(path, runtime)
    for name in ("Lib", "DLLs"):
        shutil.copytree(base / name, runtime / name, ignore=shutil.ignore_patterns(
            "__pycache__", "site-packages", "idlelib", "test", "tests", "tkinter", "ensurepip"))
    requirements = folder / "desk.txt"
    subprocess.run(["uv", "--directory", "pilot", "export", "--locked", "--no-dev", "--extra", "trial",
                    "--no-emit-project", "--no-emit-package", "edith-venue", "--no-emit-package", "edith-voice",
                    "--prune", "playwright", "--prune", "sherpa-onnx", "-o", str(requirements)],
                   cwd=ROOT, stdout=subprocess.DEVNULL, check=True)
    site = runtime / "Lib/site-packages"
    subprocess.run(["uv", "pip", "install", "--python", sys.executable, "--require-hashes", "--no-deps",
                    "--only-binary", ":all:", "--target", str(site), "-r", str(requirements)], check=True)
    # uv generates CLI shims with an absolute path to the build machine's
    # interpreter. EDITH launches modules using the bundled python.exe.
    for shim in (site / "bin").glob("*.exe"):
        shim.unlink()
    # Allowlist tracked application modules. No test fixtures, badges, local
    # configuration, learned weights, bench recordings or developer profiles.
    sources = subprocess.check_output(["git", "ls-files", "-z", "--", "pilot/*.py",
                                       "venue/src/edith_venue", "voice/edith_voice",
                                       "firmware/edith/question/bench.py"], cwd=ROOT).decode().split("\0")
    for source in sources:
        path = Path(source)
        if path.suffix != ".py" or (path.parts[0] == "pilot" and len(path.parts) != 2):
            continue
        relative = source.removeprefix("venue/src/").removeprefix("voice/")
        target = site / relative
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy2(ROOT / path, target)
    for script in ("model_pack.py", "venue.py"):
        shutil.copy2(ROOT / "desktop" / script, runtime / script)
    # Verify imports without consulting PYTHONPATH, the checkout or a user venv.
    subprocess.run([str(runtime / "python.exe"), "-I", "-B", "-c",
                    "import pilot.sidecar, pilot.usb_desk, pilot.sample_desk, serial, faster_whisper, av, pypdf, docx, openpyxl"],
                   cwd=folder, check=True)
    print("Verified service", runtime)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    stage(parser.parse_args().folder.resolve())
