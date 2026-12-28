"""Compare paired board trials. A synthetic run can never select a board."""
import argparse
import json
from pathlib import Path


BOARDS = ("compact", "touch")


def count(value):
    if type(value) is not int or value < 0:
        raise ValueError("expected a nonnegative count")
    return value


def compare(data):
    if data["source"] not in {"synthetic", "measured"}:
        raise ValueError("identify the source of the observations")
    seen, orders = set(), set()
    failures = {board: set() for board in BOARDS}
    scores = {board: {task: [0, 0] for task in ("read", "submit")} for board in BOARDS}
    for pair in data["pairs"]:
        if not pair["id"] or pair["id"] in seen or pair["first"] not in BOARDS:
            raise ValueError("each paired trial needs its own ID and starting board")
        seen.add(pair["id"])
        orders.add(pair["first"])
        for board in BOARDS:
            row = pair[board]
            issues = failures[board]
            if pair["matched_conditions"] is not True:
                issues.add("conditions")
            if count(row["seconds"]) < 43200 or not 20 <= count(row["reserve_pct"]) <= 100:
                issues.add("runtime")
            for key in ("unintended_recordings", "lost_questions", "wrong_connections"):
                if count(row[key]):
                    issues.add(key)
            for key in ("reconnect", "offline_sync", "undo", "mic_clear", "charging_access", "wake_sleep"):
                if row[key] is not True:
                    issues.add(key)
            for task, totals in scores[board].items():
                passed, attempts = map(count, row[task])
                if not attempts or passed > attempts:
                    raise ValueError("invalid task counts")
                totals[0] += passed
                totals[1] += attempts
    for board in BOARDS:
        for task, (passed, attempts) in scores[board].items():
            if not attempts or passed * 100 < 95 * attempts:
                failures[board].add(task)
    sufficient = len(seen) >= 3 and len(orders) == 2 and data["source"] == "measured"
    return {"source": data["source"], "pairs": len(seen), "rotated": len(orders) == 2,
            "task_totals": scores, "issues": {b: sorted(failures[b]) for b in BOARDS},
            "eligible_for_wearer_review": [b for b in BOARDS if sufficient and not failures[b]]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    try:
        data = json.loads(parser.parse_args().file.read_text(encoding="utf-8-sig"))
        print(json.dumps(compare(data), indent=2))
    except (ValueError, KeyError, TypeError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
