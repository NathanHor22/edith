
"""Venue-local, event-scoped confirmed items. No recording or transcript column."""
from contextlib import closing
import csv
import hmac
import io
import json
import secrets
import sqlite3

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class FollowUps:
    def __init__(self, path, secret, event, clock):
        self.path, self.clock = path, clock
        self.scope = hmac.digest(secret, b"edith/followups/v1/" + event.encode(), "sha256")
        self.box = AESGCM(hmac.digest(self.scope, b"items", "sha256"))
        with closing(self.connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS items (
                id TEXT PRIMARY KEY, reader BLOB NOT NULL, peer BLOB NOT NULL,
                expires INTEGER NOT NULL, sealed BLOB NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS items_reader ON items(reader)")

    def connect(self):
        return sqlite3.connect(self.path, timeout=1, isolation_level=None)

    def tag(self, value):
        return hmac.digest(self.scope, b"user/" + value.encode(), "sha256")

    @staticmethod
    def aad(key, reader, peer, expires):
        return key.encode() + reader + peer + str(expires).encode()

    def save(self, user, peer, meeting, position, suggestion, owner):
        if owner not in ("me", "them", "unknown") or user == peer:
            raise ValueError("Check owner")
        reader, other = self.tag(user), self.tag(peer)
        identity = json.dumps([user, peer, meeting, position, suggestion], sort_keys=True).encode()
        key = hmac.digest(self.scope, b"record/" + identity, "sha256").hex()
        expires = int(self.clock()) + 7 * 86400
        item = dict(id=key, contact=peer, meeting=meeting, confirmed=int(self.clock()),
                    kind=suggestion["kind"], action=suggestion["words"],
                    deadline=suggestion.get("when"), owner=owner)
        nonce = secrets.token_bytes(12)
        data = nonce + self.box.encrypt(nonce, json.dumps(item).encode(),
                                        self.aad(key, reader, other, expires))
        with closing(self.connect()) as db:
            db.execute("INSERT OR IGNORE INTO items VALUES(?,?,?,?,?)",
                       (key, reader, other, expires, data))
        return key

    def read(self, user):
        reader = self.tag(user)
        with closing(self.connect()) as db:
            rows = db.execute("SELECT id, peer, expires, sealed FROM items WHERE reader=? "
                              "AND expires>? ORDER BY rowid", (reader, self.clock()))
            return [json.loads(self.box.decrypt(data[:12], data[12:],
                    self.aad(key, reader, other, expires))) for key, other, expires, data in rows]

    def delete(self, user, key):
        with closing(self.connect()) as db:
            db.execute("DELETE FROM items WHERE reader=? AND id=?", (self.tag(user), key))

    def withdraw(self, user):
        tag = self.tag(user)
        with closing(self.connect()) as db:
            db.execute("DELETE FROM items WHERE reader=? OR peer=?", (tag, tag))

    def expire(self):
        with closing(self.connect()) as db:
            db.execute("DELETE FROM items WHERE expires<=?", (self.clock(),))


def handbook(rows, names):
    people = {}
    for item in rows:
        contact = item["contact"]
        if contact not in names:
            continue
        group = people.setdefault(contact, dict(name=names[contact], actions=[]))
        group["actions"].append({k: v for k, v in item.items() if k != "contact"})
    for group in people.values():
        group["draft"] = f"Hi {group['name']}, it was good meeting you. Could we follow up on our conversation?"
    return {"schema": "edith.followups.v1", "people": list(people.values())}


def spreadsheet(book):
    def field(value):
        text = str(value or "")
        if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
            return "'" + text
        return text

    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Contact", "Type", "Owner", "Follow-up", "Deadline as stated"])
    for group in book["people"]:
        for item in group["actions"]:
            writer.writerow(list(map(field, (group["name"], item["kind"], item["owner"],
                                            item["action"], item["deadline"]))))
    return output.getvalue()
