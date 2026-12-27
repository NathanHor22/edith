-- Each person has an event-scoped identity. Reissuing tokens invalidates an old badge.
CREATE TABLE attendees (
  id TEXT PRIMARY KEY,
  event TEXT NOT NULL,
  external_id TEXT NOT NULL,
  name TEXT NOT NULL,
  email TEXT NOT NULL,
  phone TEXT NOT NULL,
  linkedin TEXT NOT NULL,
  active INTEGER NOT NULL CHECK(active IN (0,1)),
  share INTEGER NOT NULL CHECK(share BETWEEN 0 AND 7),
  accept_incoming INTEGER NOT NULL CHECK(accept_incoming IN (0,1)),
  assignment TEXT UNIQUE,
  badge_hash TEXT UNIQUE,
  owner_hash TEXT UNIQUE,
  UNIQUE(event, external_id)
);

-- Relative to the ordered pair, -1 = permanently undone, 0 = pending,
-- 1 = acknowledged an incoming tap under prior opt-in, 2 = explicit tap.
CREATE TABLE exchanges (
  event TEXT NOT NULL,
  encounter TEXT NOT NULL,
  a TEXT NOT NULL REFERENCES attendees(id),
  b TEXT NOT NULL REFERENCES attendees(id),
  a_assignment TEXT NOT NULL,
  b_assignment TEXT NOT NULL,
  a_action INTEGER NOT NULL DEFAULT 0 CHECK(a_action BETWEEN -1 AND 2),
  b_action INTEGER NOT NULL DEFAULT 0 CHECK(b_action BETWEEN -1 AND 2),
  created_at INTEGER NOT NULL DEFAULT (unixepoch()),
  connected INTEGER GENERATED ALWAYS AS
    (a_action > 0 AND b_action > 0 AND (a_action = 2 OR b_action = 2)) STORED,
  PRIMARY KEY(event, encounter),
  CHECK(a < b)
);
CREATE INDEX by_a ON exchanges(a,connected);
CREATE INDEX by_b ON exchanges(b,connected);
