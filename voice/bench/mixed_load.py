"""Create 500 private trials with either 100 or 500 short questions from staged audio."""
import argparse
from pathlib import Path
from shutil import copyfile

from score import student_references


def mixed(switch, short, out):
    long_refs = (switch / "refs.txt").read_text(encoding="utf8").splitlines() if switch else []
    short_refs = student_references(short)
    if len(short_refs) != 48 or (switch and len(long_refs) != 24):
        raise ValueError("expected 48 short questions and, for mixed tests, 24 FLEURS pairs")
    out.mkdir(parents=True, exist_ok=False)
    refs = []
    # The saved references retain the phrase targets for short questions only.
    for i in range(500):
        group, slot = divmod(i, 5)
        if not switch or slot == 4:
            folder, labels, index = short, short_refs, (group if switch else i) % 48
        else:
            folder, labels, index = switch, long_refs, (group * 4 + slot) % 24
        copyfile(folder / f"{index}.wav", out / f"{i}.wav")
        refs.append(labels[index])
    (out / "refs.txt").write_text("\n".join(refs) + "\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--switch", type=Path, help="include 400 long clips from this FLEURS switch folder")
    parser.add_argument("--short", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    mixed(args.switch, args.short, args.out)
