"""Offline readers for Edith diagnostics and venue worker observations."""

import re
from collections import Counter

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
DIAG = re.compile(
    r"\bdiag up (?P<uptime_s>\d+)s display (?P<display>on|off) wakes "
    r"button (?P<button>\d+) lift (?P<lift>\d+) serial (?P<serial>\d+) "
    r"imu (?P<imu>ok|missing) reads (?P<reads>\d+) errors (?P<errors>\d+) "
    r"accel (?P<x>-?\d+) (?P<y>-?\d+) (?P<z>-?\d+) mg heap (?P<heap_bytes>\d+)\s*$"
)


def diagnostics(lines):
    latest = None
    samples = resets = malformed = 0
    minimum_heap = None
    for line in lines:
        line = ANSI.sub("", line)
        match = DIAG.search(line)
        if match is None:
            malformed += "diag up " in line
            continue
        row = {
            key: value if key in {"display", "imu"} else int(value)
            for key, value in match.groupdict().items()
        }
        if latest:
            resets += row["uptime_s"] < latest["uptime_s"] or any(
                row[key] < latest[key] for key in ("button", "lift", "serial", "reads", "errors")
            )
        samples += 1
        latest = row
        minimum_heap = min(minimum_heap, row["heap_bytes"]) if samples > 1 else row["heap_bytes"]
    return {"samples": samples, "possible_resets": resets, "malformed": malformed,
            "minimum_heap_bytes": minimum_heap, "latest": latest}


def integer(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer")
    return value


def identifier(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


class Venue:
    heartbeat_seconds = 5
    offline_seconds = 15

    def __init__(self, event):
        self.event = identifier(event, "event")
        self.workers = {}
        self.at = 0
        self.session = {"cursor": 0, "session": None}

    def apply(self, row):
        if row["event"] != self.event:
            raise ValueError("signal belongs to another event")
        at = integer(row["at"], "at")
        if at < self.at:
            raise ValueError("signals must be ordered by venue time")
        kind = row["kind"]
        if kind == "session":
            cursor = integer(row["cursor"], "cursor")
            if cursor <= self.session["cursor"]:
                raise ValueError("session cursor must advance")
            session = row["session"]
            if session is not None:
                identifier(session, "session")
            self.session = {"cursor": cursor, "session": session}
        else:
            worker = identifier(row["worker"], "worker")
            current = self.workers.get(worker)
            if kind == "connect":
                cursor = integer(row["cursor"], "cursor")
                if cursor > self.session["cursor"]:
                    raise ValueError("worker cursor is ahead of the venue")
                self.workers[worker] = {"seen": at, "wake_at": None}
                self.at = at
                return {"worker": worker, "at": at, "previous_cursor": cursor, **self.session}
            if current is None:
                raise ValueError("worker must connect first")
            if self.status(current, at) == "offline":
                raise ValueError("offline worker must reconnect with a cursor")
            if kind == "heartbeat":
                if current["wake_at"] is not None:
                    raise ValueError("sleeping worker must reconnect with a cursor")
                current["seen"] = at
            elif kind == "sleep":
                wake_at = integer(row["wake_at"], "wake_at")
                if current["wake_at"] is not None or wake_at <= at:
                    raise ValueError("sleep needs an active worker and a future wake time")
                current["wake_at"] = wake_at
            else:
                raise ValueError(f"unknown signal kind: {kind}")
        self.at = at
        return None

    def status(self, worker, at):
        wake_at = worker["wake_at"]
        if wake_at is not None and at < wake_at:
            return "sleeping"
        reference = wake_at if wake_at is not None else worker["seen"]
        age = at - reference
        if age >= self.offline_seconds:
            return "offline"
        if wake_at is not None:
            return "awaiting_wake"
        return "heartbeat_due" if age >= self.heartbeat_seconds else "online"

    def snapshot(self, at):
        if integer(at, "as-of") < self.at:
            raise ValueError("as-of precedes the latest signal")
        states = {worker: self.status(row, at) for worker, row in self.workers.items()}
        return {"event": self.event, "at": at, "session": self.session,
                "counts": dict(Counter(states.values())), "workers": states}
