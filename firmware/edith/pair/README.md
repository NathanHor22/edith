# Edith pairing engine (B05–B09)

The two-badge "meet" protocol in portable C99: `edith_pair.h` and `edith_pair.c`. It has no radio
code, clock, heap, threads or crypto. The host owns BLE, time and storage, and calls in.

```
.\test.ps1          # MSVC /W4 /WX
.\test.ps1 -Clang   # clang -std=c99 -pedantic -Werror + AddressSanitizer
```

`test/test_pair.c` is a host simulation of trusted badges. Each one has its own clock offset, and
every link is ordered with its own latency in each direction. You can drop packets of a given type
or take the link down.

## Protocol

1. **Advertise** `edp_advert()`: 10 bytes, `ED | ver<<4|intent | 8 random bytes`, with a new id
   every 15 min. It holds no event, assignment, name or contact field. Use a resolvable private
   BLE address as well.
2. **Connect.** A badge that has intent connects to peers that advertise intent. Then run
   LE Secure Connections pairing and check the event-issued device credential. Pass the
   assignment it proves into `edp_link_open(..., auth_peer)`. If `auth_peer` is NULL, the engine
   needs `cfg.authenticate`. With neither, the link is refused. Nothing is trusted by default.
3. **HELLO** (both sides): event, assignment, a fresh 16-byte nonce, consent version, intent
   flags and a 16-byte name. Encounter id = `nonceA XOR nonceB`, so both sides contribute.
   Code shown to wearers = `edp_code(enc)` (4 digits). The badge aborts on any of these:
   - a different event
   - an assignment that doesn't match the authenticated one
   - a nonce it has seen before, or its own nonce reflected back (replay)
   - a consent mismatch
   - **intent missing on either side** (an impact or the Meet button). Proximity or an
     isolated impact alone ends the session silently.

   If two links join the same pair of badges, both sides keep the one with the lower encounter id.
4. **Approval** (`EDP_METHOD_DINK` or `EDP_METHOD_MANUAL`). Both sides must use the same method.
   - **Dink** applies only when both sides have a fresh impact and `auto_dink` set. A
     PROBE/PROBE_REPLY round trip gives the RTT and the peer's *impact age*. The peer's impact
     time on our clock is `now − rtt/2 − age`, so raw clocks never cross the link. After
     `dink_settle_ms` (400 ms), and once every pending probe has finished, the badge approves
     automatically only if exactly one peer matches this impact within `dink_window_ms` (250 ms).
     - More than one match, or an RTT over `max_rtt_ms`, sends ABSTAIN(AMBIGUOUS). Both sides
       then drop to manual and see the name and code.
     - A timing mismatch sends ABSTAIN(NO_MATCH) and ends the session silently.
     - A match that turns up later revokes any automatic approval that hasn't been saved yet.
       After one automatic save, every other candidate for the same impact goes to manual.
   - **Manual**: `EDP_EV_CONFIRM` shows the name and code. The wearer calls `edp_approve(link)`.
5. **Commit.** With both approvals in hand, the badge calls `cfg.save(PENDING record)`, and sends
   COMMIT only if that call returns true. When the peer's COMMIT arrives, it saves `CONFIRMED`
   and emits `EDP_EV_SAVED`. If the link drops, the commit times out, the peer aborts or a write
   fails, the result is `EDP_EV_PENDING` (receipt stored) or `EDP_EV_FAILED` (nothing stored).
   Neither is ever shown as success. With no storage, nothing is ever saved.
6. **Undo** `edp_undo(peer)` works within 30 s. The badge persists `REVOKED` *before* it reports
   the undo, then sends UNDO if the link is still up. Without the link, the revocation reaches the
   peer through backend sync. A peer's UNDO is persisted and reported as `EDP_EV_PEER_UNDID`.
   `edp_restore()` keeps REVOKED over any earlier record for the same encounter that turns up later.

Packets are fixed length per type. The largest is HELLO at 69 bytes, so negotiate ATT MTU ≥ 72.
Use one write-without-response characteristic for each direction, or one indicate characteristic.
GATT must deliver packets in order on a link.

## Hooking it to the badge

```c
static edp_engine_t pair;                 // ~8 KB with defaults; tune EDP_MAX_RECORDS
edp_config_t c; edp_config_defaults(&c);
memcpy(c.event_id, prov.event, 16); memcpy(c.assignment_id, prov.assignment, 16);
strcpy(c.name, prov.short_name); c.consent_version = prov.consent;
c.send = gatt_send;        // queue on NimBLE conn handle == link
c.random = esp_rand;       // esp_fill_random
c.save = journal_append;   // return true only after the journal write is durable
c.notify = ui_pair_event;  c.close_link = ble_disconnect;  c.ctx = NULL;
edp_init(&pair, &c);
for (each journal receipt, oldest first) edp_restore(&pair, &rec);
```

| Badge event | Call |
| --- | --- |
| QMI8658 impact (debounced in the engine at 400 ms) | `edp_impact(&pair, now_ms)` |
| Meet button / no sensor | `edp_meet_button(&pair, now_ms)` |
| Advertising refresh | `edp_advert(&pair, now_ms, adv)`, then set it as manufacturer data |
| Encrypted and authenticated link up | `edp_link_open(&pair, now_ms, conn_handle, proven_assignment)` |
| GATT write received | `edp_link_rx(&pair, now_ms, conn_handle, data, len)` |
| Disconnect | `edp_link_closed(&pair, now_ms, conn_handle)` |
| Every 20–50 ms while `edp_busy()` or within 30 s of a save | `edp_tick(&pair, now_ms)` |
| Wearer confirms or declines the prompt | `edp_approve` / `edp_reject` |
| Undo button | `edp_undo(&pair, now_ms, ev.peer)` |

- Call the engine from one task only: the NimBLE host task, or a queue that feeds it.
- `save` runs inline. Keep the journal append short, or make the engine task the journal writer.
- `now_ms` is any monotonic ms counter, such as `esp_timer_get_time()/1000`. Wraparound is handled.
- UI: on `EDP_EV_FAILED` with `shown == false`, show nothing. Show `PENDING` as "connection
  pending", never as saved.
- Persist all `edp_record_t` fields. The backend pairs the two receipts by `encounter` plus both
  assignments, and the last status wins (REVOKED > CONFIRMED > PENDING).

Not here yet: retrying a pending exchange on reconnect (sync sends the pending receipt instead),
suggested-meeting discovery from preloaded ids, and the real NimBLE/GATT glue.
