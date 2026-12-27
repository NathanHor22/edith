"""Deterministic synthetic outage and reconciliation exercise."""

import sqlite3
from contextlib import closing

from .observe import Venue


def rehearse(size):
    event = "field-rehearsal"
    venue = Venue(event)
    workers = [f"badge-{index:03}" for index in range(size)]
    sleeping = set(workers[::5])

    def signal(at, kind, **fields):
        return venue.apply(dict(event=event, at=at, kind=kind, **fields))

    signal(0, "session", cursor=1, session="qa-a")
    for worker in workers:
        signal(0, "connect", worker=worker, cursor=0)
    for worker in workers:
        signal(5, "heartbeat", worker=worker)
    for worker in sorted(sleeping):
        signal(6, "sleep", worker=worker, wake_at=60)
    # Venue loss after 6 s. Pending receipts remain on the badges.
    outage = venue.snapshot(20)["counts"]
    pending = [(event, f"receipt-{worker}", worker, 10) for worker in workers]
    active_pending = [row for row in pending if row[2] not in sleeping]
    sleep_pending = [row for row in pending if row[2] in sleeping]
    resumed_at = {}
    # Recover durable receipts, then rebuild the volatile transcription queue.
    with closing(sqlite3.connect(":memory:")) as journal:
        journal.execute("CREATE TABLE receipts (event TEXT, id TEXT, worker TEXT, created INT,"
                        " PRIMARY KEY (event, id))")
        batch = active_pending[:25]
        with journal:
            journal.executemany("INSERT INTO receipts VALUES (?, ?, ?, ?)", batch)
        # The first acknowledgements were lost. Restore from a journal snapshot and retry.
        with closing(sqlite3.connect(":memory:")) as recovered:
            journal.backup(recovered)
            # Model admission of up to 25 receipts per 5-second tick after reconnect.
            upload_queue = active_pending.copy()
            for at in range(40, 65 + size * 5, 5):
                if at == 60:
                    upload_queue.extend(sleep_pending)
                ready, upload_queue = upload_queue[:25], upload_queue[25:]
                with recovered:
                    recovered.executemany("INSERT OR IGNORE INTO receipts VALUES (?, ?, ?, ?)",
                                          ready)
                resumed_at.update((receipt, at) for _, receipt, _, _ in ready)
                if at >= 60 and not upload_queue:
                    break
            receipts = recovered.execute(
                "SELECT id, worker, created FROM receipts WHERE event = ?", (event,)
            ).fetchall()

    signal(40, "session", cursor=2, session=None)
    rejoined = []
    for worker in workers:
        if worker not in sleeping:
            rejoined.append(signal(40, "connect", worker=worker, cursor=1))
    for at in (45, 50, 55, 60):
        for worker in workers:
            if worker not in sleeping:
                signal(at, "heartbeat", worker=worker)
    for worker in sorted(sleeping):
        rejoined.append(signal(60, "connect", worker=worker, cursor=1))

    by_worker = {worker: receipt for receipt, worker, _ in receipts}
    reconciled = sum(by_worker.get(worker) == receipt for _, receipt, worker, _ in pending)
    online = venue.snapshot(60)["counts"].get("online", 0)
    restored_sessions = sum(item["cursor"] == 2 and item["session"] is None for item in rejoined)
    max_queue_age = max(resumed_at[receipt] - created for receipt, _, created in receipts)
    passed = (outage == {"sleeping": len(sleeping), "offline": size - len(sleeping)}
              and len(receipts) == reconciled == restored_sessions == online == size)
    return {"simulated": True, "fleet_size": size, "passed": passed,
            "outage_states": outage, "online_at_recovery": online,
            "session_states_restored": restored_sessions,
            "receipts_deduplicated": len(receipts), "returns_reconciled": reconciled,
            "acknowledgements_retried": len(batch), "modeled_max_queue_age_s": max_queue_age,
            "field_measurements_pending": ["radio association", "discovery time", "wrong-peer rate",
                                           "battery reserve", "transcript latency", "verified wipes"]}
