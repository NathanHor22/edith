"""One wearer's local notes. Never write meeting receipts or contact exports."""
from dataclasses import dataclass
import hmac
import json
import re
import secrets
import time
import unicodedata

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from edith_venue import db
from edith_venue.deps import require_operator
from edith_venue.receipts import all_encounters
from edith_venue.security import canonical_json
from pilot.note_summary import highlights


@dataclass(frozen=True, repr=False)
class Person:
    key: str
    name: str
    company: str
    eligible: bool
    met: bool


def words(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.findall(r"[^\W_]+", text))


def company(text):
    # Whisper can render ABC as A.B.C. or A B C.
    text = re.sub(r"\b(?:sdn bhd|sendirian berhad)\b", " ", text)
    return re.sub(r"\b[a-z](?: [a-z]\b)+", lambda m: m[0].replace(" ", ""), " ".join(text.split()))


def spoken_name(text):
    text = re.sub(r"^(?:mr|mrs|ms|dr|encik|puan|cik|dato sri|dato|datuk|tan sri|prof|doctor)\s+", "", text)
    return re.sub(r"^(?:mohd|muhd|muhammad|mohamad|mohammad)\b", "muhammad", text)


def mandarin(line):
    # Keep the written name. Never infer a romanisation or translate a company.
    line = re.sub(r"^(?:我)?(?:刚才|刚刚|刚)?(?:认识了?|见到|遇到|碰到|见了)\s*", "met ", line)
    line = re.sub(r"^(?:我)?(?:刚才|刚刚|刚)?(?:跟|和)\s*(.+?)\s*聊(?:了|过)?.*$", r"met \1", line)
    line = re.sub(r"^met 来自(.+?)的(\S+)", r"met \2 from \1", line)
    return re.sub(r"(?<=[\u3400-\u9fff])(?:先生|女士)(?= |$)", "", line)


def resolve(text, people):
    """Match the person introduced in the note, never a best-effort nearest name."""
    line = mandarin(words(text))
    cue = re.compile(r"\b(?:spoke (?:to|with)|talked (?:to|with)|met(?: with)?|"
                     r"jumpa(?: dengan)?|(?:sembang|berbual|borak|bercakap) dengan|"
                     r"berkenalan dengan|kenal|bertemu(?: dengan)?)\b")
    mentions = cue.split(line)
    if len(mentions) > 2 or re.search(r"\b(?:not|never|bukan|tak|tidak)\b|不是|或者", line):
        return None
    subject = spoken_name(mentions[-1].strip())
    first, _, rest = subject.partition(" ")
    if not first:
        return None
    names = [(p, spoken_name(words(p.name))) for p in people]
    others = re.findall(r"\b(?:and|or|dan|atau) (\w+)", subject)
    if others and any(name.split(" ", 1)[0] in others for _, name in names):
        return None
    # Keep namesakes in the ambiguity check, even if one opted out.
    people = [p for p, name in names if name.split(" ", 1)[0] == first]
    full = [(p, name) for p, name in names if (" " in name or re.search(r"[\u3400-\u9fff]", name))
            and (subject + " ").startswith(name + " ")]
    if full:
        people = [p for p, name in full]
        rest = subject[len(full[0][1]):].strip()
    if not people:
        return None
    workplace = re.match(r"^(?:from|at|dari|daripada|dekat|di|来自) (.+)", rest)
    if workplace:
        spoken = company(workplace[1]) + " "
        people = [p for p in people if company(words(p.company))
                  and spoken.startswith(company(words(p.company)) + " ")]
    elif not full:
        # A stray first name in a reminder or a contradictory surname is weak evidence.
        if rest and not re.match(r"^(?:send|follow|remind|about|he|she|they|i|we|hantar|dia|saya|tadi|nak|tolong)\b", rest):
            return None
        if len(mentions) == 1:
            people = [p for p in people if p.met]
    if len(people) > 1:
        people = [p for p in people if p.met]
    return people[0] if len(people) == 1 and people[0].eligible else None


class Notebook:
    """A sealed transcript per clip, scoped to an event and badge assignment."""

    def __init__(self, conn, path, master, operator, event, assignment, *, clock=time.time):
        if len(master) < 32:
            raise ValueError("Missing venue secret")
        self.conn, self.event, self.assignment = conn, event, assignment
        self.clock, self.operator = clock, operator
        require_operator(self.event, "Bearer " + self.operator, self.conn)
        context = canonical_json(["edith-private-note-v1", event, assignment])
        self.box = AESGCM(hmac.digest(master, context, "sha256"))
        conn.execute("ATTACH DATABASE ? AS notebook", (str(path),))
        conn.execute("PRAGMA notebook.synchronous = FULL")
        conn.execute("PRAGMA notebook.secure_delete = ON")
        conn.execute("""CREATE TABLE IF NOT EXISTS notebook.notes(
            event TEXT NOT NULL, owner TEXT NOT NULL, clip TEXT NOT NULL, sealed BLOB NOT NULL,
            PRIMARY KEY(event,owner,clip))""")

    def active(self):
        require_operator(self.event, "Bearer " + self.operator, self.conn)
        row = self.conn.execute("""
            SELECT a.device_id, a.registrant_id, a.credential_expires_at, r.networking_opt_in
            FROM assignments a JOIN events e USING(event_id)
            JOIN registrants r USING(event_id,registrant_id)
            JOIN devices d ON d.device_id=a.device_id AND d.current_assignment_id=a.assignment_id
            WHERE a.event_id=? AND a.assignment_id=? AND a.status='active'
              AND a.return_operation IS NULL AND a.credential_expires_at>?
              AND e.status='open' AND r.status='active'
        """, (self.event, self.assignment, self.clock())).fetchone()
        if row is None:
            raise ValueError("No current note owner")
        return row

    def directory(self, owner):
        if not owner["networking_opt_in"]:
            return []
        met = set()
        for meeting in all_encounters(self.conn, self.event):
            if meeting.state == "saved" and self.assignment in meeting.parties:
                met.update(meeting.parties)
        peers = {a["registrant_id"] for a in self.conn.execute(
            "SELECT assignment_id,registrant_id FROM assignments WHERE event_id=? AND status!='revoked'",
            (self.event,)) if a["assignment_id"] in met}
        rows = self.conn.execute("""
            SELECT registrant_id,name,company,status,networking_opt_in FROM registrants
            WHERE event_id=? AND registrant_id!=?
        """, (self.event, owner["registrant_id"]))
        return [Person(r["registrant_id"], r["name"], r["company"],
                       r["status"] == "active" and bool(r["networking_opt_in"]),
                       r["registrant_id"] in peers) for r in rows]

    def _open(self, clip, sealed):
        return json.loads(self.box.decrypt(sealed[:12], sealed[12:], clip.encode()))

    def received(self, clip, digest):
        row = self.conn.execute(
            "SELECT sealed FROM notebook.notes WHERE event=? AND owner=? AND clip=?",
            (self.event, self.assignment, clip)).fetchone()
        if row and self._open(clip, row["sealed"])["digest"] != digest:
            raise ValueError("Conflicting clip")
        return row is not None

    def save(self, clip, digest, text):
        if not text.strip():
            raise ValueError("Empty transcript")
        with db.transaction(self.conn):
            owner = self.active()
            if self.received(clip, digest):
                return
            person = resolve(text, self.directory(owner))
            note = canonical_json(dict(text=text.strip(), digest=digest,
                                       peer=person.key if person else None))
            nonce = secrets.token_bytes(12)
            sealed = nonce + self.box.encrypt(nonce, note, clip.encode())
            self.conn.execute("INSERT INTO notebook.notes VALUES(?,?,?,?)",
                              (self.event, self.assignment, clip, sealed))

    def preview(self):
        # Recheck current eligibility. A changed directory cannot silently
        # attach somebody else or turn an unresolved note into a contact.
        with db.transaction(self.conn):
            people = self.directory(self.active())
            result = []
            for row in self.conn.execute(
                    "SELECT clip,sealed FROM notebook.notes WHERE event=? AND owner=? ORDER BY rowid",
                    (self.event, self.assignment)):
                note = self._open(row["clip"], row["sealed"])
                person = resolve(note["text"], people)
                item = {"text": note["text"]}
                details = highlights(note["text"])
                if details:
                    item["highlights"] = details
                if person and person.key == note["peer"]:
                    item.update(name=person.name, company=person.company)
                result.append(item)
            return result

    def clear(self):
        with db.transaction(self.conn):
            require_operator(self.event, "Bearer " + self.operator, self.conn)
            self.conn.execute("DELETE FROM notebook.notes WHERE event=? AND owner=?",
                              (self.event, self.assignment))
