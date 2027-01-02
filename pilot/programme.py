"""Deterministic, single-room running order. Store decisions, not ticking seconds."""
from datetime import datetime, timezone, timedelta
import json
import re
import sqlite3
from contextlib import closing
import unicodedata


def label(text, limit):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = " ".join(re.sub(r"[^a-zA-Z0-9 &/-]", " ", text).split()) or "Session"
    if len(text) <= limit:
        return text
    words = text[:limit + 1].rsplit(" ", 1)
    if len(words) == 1:
        return text[:limit]
    prefix = words[0].split()
    while len(prefix) > 1 and prefix[-1].lower() in {"for", "to", "of", "with", "and", "&", "the", "a", "in", "on"}:
        prefix.pop()
    return " ".join(prefix)


class Programme:
    def __init__(self, path, event):
        self.path, self.event = path, event
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS programmes(event TEXT PRIMARY KEY, state TEXT NOT NULL)")
            row = db.execute("SELECT state FROM programmes WHERE event=?", (event,)).fetchone()
        self.state = json.loads(row[0]) if row else dict(version=0, items=[], index=0, offset=0)

    def commit(self, data):
        data["version"] = self.state["version"] + 1
        with closing(sqlite3.connect(self.path, timeout=.2)) as db, db:
            db.execute("INSERT INTO programmes VALUES (?,?) ON CONFLICT(event) DO UPDATE SET state=excluded.state",
                       (self.event, json.dumps(data)))
        self.state = data

    def replace(self, day, offset, rows, owners):
        if self.running or not -720 <= offset <= 840:
            raise ValueError("Finish the active session first")
        d = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone(timedelta(minutes=offset)))
        midnight = int(d.timestamp())
        items = []
        for row in rows:
            code = row["code"]
            if code and code not in owners:
                raise ValueError("Speaker badge changed")
            items.append(dict(row, start=midnight + 60*row["start"], end=midnight + 60*row["end"],
                              owner=owners.get(code), began=None, finished=None, extra=0))
        self.commit(dict(items=items, index=0, offset=offset, date=day))

    @property
    def current(self):
        s = self.state
        return s["items"][s["index"]] if s["index"] < len(s["items"]) else None

    @property
    def running(self):
        return self.current is not None and self.current["began"] is not None

    def projection(self, now):
        cursor = 0
        for i, row in enumerate(self.state["items"]):
            a, b = row["start"], row["end"]
            actual = row["began"]
            start = actual if actual is not None else max(a, cursor)
            duration = b - a
            minimum = {"break": 600, "qa": 300}.get(row["kind"], duration)
            length = max(min(duration, minimum), b - max(start, a)) + row["extra"]
            finish = row["finished"] if row["finished"] is not None else start + length
            cursor = max(now, finish) if i == self.state["index"] and actual is not None else finish
            yield dict(row, startLive=start, endLive=finish, conflict=row["kind"] == "fixed" and start > a)

    def act(self, action, version, now, speaker=None):
        row = self.current
        if not row or version != self.state["version"]:
            raise ValueError("Schedule changed")
        if speaker is not None and (speaker != row["owner"] or action == "extend"):
            raise ValueError("Not this speaker")
        s = {**self.state, "items": [dict(x) for x in self.state["items"]]}
        item = s["items"][s["index"]]
        if action == "begin" and not self.running:
            if speaker and abs(now - list(self.projection(now))[s["index"]]["startLive"]) > 3600:
                raise ValueError("Ask the organiser to start")
            item["began"] = now
        elif action == "finish" and self.running:
            item["finished"] = max(now, item["began"]+1)
            s["index"] += 1
        elif action == "extend" and self.running:
            item["extra"] += 300
        else:
            raise ValueError("Invalid session transition")
        self.commit(s)

    def qa_handoff(self, now):
        """Combine the speaker's unused talk time with their following Q&A."""
        i = self.state["index"]
        rows = self.state["items"]
        if (not self.running or rows[i]["kind"] != "talk" or i+1 >= len(rows)
                or rows[i+1]["kind"] != "qa" or rows[i+1]["start"] != rows[i]["end"]
                or rows[i+1]["owner"] not in (None, rows[i]["owner"])):
            return False
        data = {**self.state, "items": [dict(x) for x in rows], "index": i+1}
        talk, qa = data["items"][i:i+2]
        switch = max(now, talk["began"]+1)
        talk["finished"] = qa["began"] = switch
        qa["extra"] += max(0, qa["start"] - switch)
        if not qa["owner"]:
            for k in ("owner", "speaker", "code"):
                qa[k] = talk[k]
        self.commit(data)
        return True

    def seconds_left(self, now):
        if self.running:
            return list(self.projection(now))[self.state["index"]]["endLive"] - now
        return None

    def snapshot(self, now):
        rows = [{k: v for k, v in row.items() if k != "owner"} for row in self.projection(now)]
        return dict(version=self.state["version"], date=self.state.get("date"),
                    offset=self.state["offset"], index=self.state["index"], items=rows,
                    running=self.running, now=now)

    def packets(self, now):
        """Rebase the existing atomic PLAN format to this clock on each delivery."""
        zone = timezone(timedelta(minutes=self.state["offset"]))
        entries = list(self.projection(now))[self.state["index"]:]
        version = self.state["version"]
        if not entries:
            return ["EMPTY"] if version else []
        rows = []
        for i, item in enumerate(entries):
            start = item["startLive"]
            # A late speaker has not started. Keep the estimate browsable.
            end = max(item["endLive"], start+1)
            seconds = end - start
            offset = 86400 + start - now
            if not 0 <= offset <= 172800 or seconds > 86400:
                return ["EMPTY"]
            local = datetime.fromtimestamp(start, zone)
            rows.append(f"PLAN {version:012x} {i:02}{len(entries):02}{offset:06}{seconds:05}"
                        f"{local:%H%M}|{label(item['title'],20)}|{label(item['room'],13)}")
        return rows

    def cue(self, now, user):
        if not self.current:
            return "CLEAR"
        current = self.state["index"]
        rows = list(self.projection(now))
        for i in range(current, len(rows)):
            item = rows[i]
            if item["owner"] != user:
                continue
            version = self.state["version"]
            if i == current and self.running:
                return f"TIMER {version} {item['endLive'] - now}"
            remaining = item["startLive"] - now
            if remaining > 900:
                break
            if i == current:
                return f"UP {version} {remaining}"
            return f"SOON {version} {remaining}"
        return "CLEAR"
