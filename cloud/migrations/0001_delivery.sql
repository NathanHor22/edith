CREATE TABLE finalisations (
  event_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  digest TEXT NOT NULL,
  mode TEXT NOT NULL,
  recipient_count INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  ingest TEXT,
  PRIMARY KEY (event_id, version)
);

CREATE TABLE delivery_jobs (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  assignment_id TEXT NOT NULL,
  payload TEXT,
  state TEXT NOT NULL DEFAULT 'pending',
  first_attempt_at INTEGER,
  lease_until INTEGER,
  lease_token TEXT,
  provider_id TEXT,
  UNIQUE (event_id, version, assignment_id),
  FOREIGN KEY (event_id, version) REFERENCES finalisations(event_id, version)
);

CREATE INDEX delivery_jobs_state ON delivery_jobs (state, lease_until);

-- Insert the ledger and its jobs atomically, then erase the temporary input.
CREATE TRIGGER finalisation_jobs AFTER INSERT ON finalisations BEGIN
  INSERT INTO delivery_jobs (id, event_id, version, assignment_id, payload)
    SELECT lower(hex(randomblob(16))), NEW.event_id, NEW.version,
           json_extract(value, '$.assignment_id'), value
    FROM json_each(NEW.ingest);
  UPDATE finalisations SET ingest = NULL
    WHERE event_id = NEW.event_id AND version = NEW.version;
END;
