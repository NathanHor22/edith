"""Run with python -m matches from the Edith repository root."""

import argparse
import json
from pathlib import Path
import sys
from time import perf_counter

from .adapter import openai_transport
from .compiler import InputError, compile_event
from .jsonio import strict_json
from .rehearsal import rehearsal_event

MAX_INPUT_BYTES = 2 * 1024 * 1024


def read_event(path):
    try:
        with path.open("rb") as source:
            raw = source.read(MAX_INPUT_BYTES + 1)
    except OSError:
        raise InputError("Could not read event JSON") from None
    if len(raw) > MAX_INPUT_BYTES:
        raise InputError("Input file exceeds size limit")
    try:
        return strict_json(raw.decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        raise InputError("Could not read event JSON") from None


def main():
    parser = argparse.ArgumentParser(description="Compile an Edith event offline")
    commands = parser.add_subparsers(dest="command", required=True)
    compile_command = commands.add_parser("compile", help="write packages and aggregate stats to stdout")
    compile_command.add_argument("input", type=Path)
    compile_command.add_argument("--openai-model", help="enable SDK profile adaptation for opted-in rows")
    commands.add_parser("rehearse", help="time a synthetic 500-person event")
    args = parser.parse_args()
    try:
        if args.command == "compile":
            event = read_event(args.input)
            transport = None
            if args.openai_model is not None:
                if not args.openai_model.strip():
                    raise InputError("An OpenAI model name is required")
                try:
                    transport = openai_transport(args.openai_model)
                except ImportError:
                    print("OpenAI SDK unavailable. Using local profiles.", file=sys.stderr)
            result = compile_event(event, profile_transport=transport)
        else:
            event = rehearsal_event()
            count = len(event["attendees"])
            start = perf_counter()
            result = {
                "synthetic_attendees": count,
                "possible_pairs": count * (count - 1) // 2,
                **compile_event(event)["stats"],
                "compile_seconds": round(perf_counter() - start, 3),
            }
    except InputError as error:
        print(error, file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
