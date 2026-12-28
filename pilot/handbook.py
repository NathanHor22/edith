"""Private, local-only daily test mail. No SMTP, cloud outbox or inbox HTTP routes."""
from datetime import date, datetime, time, timedelta, timezone
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import default
import re
import secrets

from edith_venue import db
from edith_venue.export import compute_export

MYT = timezone(timedelta(hours=8))
KINDS = {"promise": "You promised", "follow_up": "Next step",
         "opportunity": "Need or interest", "offer": "Offer"}


def period(day):
    start = datetime.combine(day, time.min, MYT).timestamp()
    return start, start + 86400


def contacts_for_day(book, bounds):
    # Date the exchange by the first approval from each side reaching the desk.
    # Check current revocations and field permissions across the entire event.
    ids = {row[0] for row in book.conn.execute("""
        SELECT encounter_id FROM (
            SELECT encounter_id, assignment_id, MIN(received_at) AS first_seen
            FROM receipts WHERE event_id=? AND kind='approve'
              AND (assignment_id=? OR peer_assignment_id=?)
            GROUP BY encounter_id, assignment_id
        ) GROUP BY encounter_id HAVING COUNT(*)=2 AND MAX(first_seen)>=? AND MAX(first_seen)<?
    """, (book.event, book.assignment, book.assignment, *bounds))}
    if not ids:
        return []
    export = compute_export(book.conn, book.event, 1, encounter_ids=ids)
    return next((r["contacts"] for r in export["recipients"]
                 if r["assignment_id"] == book.assignment), [])


def one_line(text):
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def render(day, owner, brief, contacts):
    address = owner["delivery_email"]
    if not re.fullmatch(r"[a-zA-Z0-9._+-]+@[a-zA-Z0-9.-]+\.test", address, re.I):
        raise ValueError("Use a synthetic .test inbox")
    message = EmailMessage()
    message["From"] = "Edith <edith@example.test>"
    message["To"] = address
    message["Subject"] = f"Your event handbook · {day.isoformat()}"
    lines = [one_line(owner["event_name"]), day.strftime("%d %B %Y") + " · Malaysia time",
             "", f'Hi {one_line(owner["name"])},', "",
             "Here are your reminders and connections synced today."]

    def label(person):
        return " · ".join(one_line(person[k]) for k in ("name", "company") if person.get(k))

    if brief["people"]:
        lines.extend(["", "YOUR PRIVATE NOTES"])
    for person in brief["people"]:
        lines.extend(["", label(person)])
        for signal in person["actions"] + person["context"]:
            lines.append(f'  {KINDS[signal["kind"]]} — {one_line(signal["words"])}')
        if person["related_topics"]:
            lines.append("  Also on your profile — " + ", ".join(map(one_line, person["related_topics"])))
        if "suggestion" in person:
            lines.append("  Suggested question — " + person["suggestion"])
        lines.extend("  Note — " + one_line(s) for s in person["other_notes"])
    if brief["unlinked"]:
        lines.extend(["", "REMINDERS WITHOUT A CONFIRMED NAME"])
        lines.extend("  • " + one_line(s) for s in brief["unlinked"])
    lines.extend(["", "MUTUALLY CONFIRMED CONNECTIONS"])
    if not contacts:
        lines.append("  No new confirmed connections synced today.")
    for person in contacts:
        lines.extend(["", label(person)])
        lines.extend("  " + one_line(person[k]) for k in ("email", "phone", "linkedin") if person.get(k))
    lines.extend(["", "Only details approved for sharing appear under connections.",
                  "Your reminders stay private. No follow-ups have been sent."])
    message.set_content("\n".join(lines), charset="utf-8")
    return message


def mailbox(book, day=None, *, read=False):
    """One encrypted message per active assignment and MYT date. Recheck access before display."""
    today = datetime.fromtimestamp(book.clock(), MYT).date()
    day = date.fromisoformat(day) if day else today
    if day > today:
        raise ValueError("Cannot prepare a future handbook")
    date_key = day.isoformat()
    key = book.event, book.assignment, date_key
    aad = b"edith-test-handbook-v1\0" + date_key.encode()
    with db.transaction(book.conn):
        owner = book.active()
        bounds = period(day)
        row = book.conn.execute("SELECT sealed FROM notebook.test_mail WHERE event=? AND owner=? AND day=?",
                                key).fetchone()
        if read and not row:
            raise ValueError("No handbook in this test inbox")
        message = render(day, owner, book.daily_brief(owner, bounds), contacts_for_day(book, bounds))
        raw = message.as_bytes()
        if row:
            sealed = row["sealed"]
            previous = book.box.decrypt(sealed[:12], sealed[12:], aad)
            if previous == raw:
                return BytesParser(policy=default).parsebytes(previous) if read else "unchanged"
            if read:
                raise ValueError("Stale handbook. Rebuild with current permissions")
        nonce = secrets.token_bytes(12)
        sealed = nonce + book.box.encrypt(nonce, raw, aad)
        book.conn.execute("INSERT INTO notebook.test_mail VALUES(?,?,?,?) "
                          "ON CONFLICT(event,owner,day) DO UPDATE SET sealed=excluded.sealed",
                          (*key, sealed))
        return "updated" if row else "created"
