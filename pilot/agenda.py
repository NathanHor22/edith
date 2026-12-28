"""Prepare one badge's next day of sessions before it leaves the desk."""
import csv
from datetime import datetime
import re
import secrets
import time


def schedule(source, now, batch):
    rows = []
    for item in csv.DictReader(source):
        start = datetime.fromisoformat(item["start"])
        if start.utcoffset() is None or start.second or start.microsecond:
            raise ValueError("Use local ISO times with an explicit offset and whole minutes")
        seconds = int(item["minutes"]) * 60
        if not 60 <= seconds <= 86400:
            raise ValueError("Invalid session duration")
        title = item["title"].strip()
        room = item["room"].strip()
        if not (re.fullmatch("[A-Za-z0-9 &/-]{1,20}", title)
                and re.fullmatch("[A-Za-z0-9 &/-]{1,13}", room)):
            raise ValueError("Use short display labels")
        offset = int(start.timestamp()) - now
        if offset + seconds <= 0:
            continue
        if offset > 86400 or (rows and offset < rows[-1][0] + rows[-1][1]):
            raise ValueError("Provide a single ordered track within 24 hours")
        rows.append((offset, seconds, start.strftime("%H%M"), title, room))
    if not 1 <= len(rows) <= 24:
        raise ValueError("Provide 1 to 24 live or upcoming sessions")
    return [f"PLAN {batch} {i:02}{len(rows):02}{offset + 86400:06}{duration:05}{label}|{title}|{room}"
            for i, (offset, duration, label, title, room) in enumerate(rows)]


async def provision(book, radio, path):
    if book.assignment != radio.assignment:
        raise ValueError("Wrong agenda owner")
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = schedule(source, int(time.time()), secrets.token_hex(6))
    for row in rows:
        book.active()
        if await radio.request(row) != b"OK":
            raise ValueError("Incomplete schedule")
    return len(rows)
