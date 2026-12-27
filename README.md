# Edith

*Even in denial I'm the hero.*

Edith is a wearable for a single event. The goal is to meet someone, bring the badges together to
connect, ask a speaker a question with one press, and receive approved contacts by email. Attendees
should be able to use their existing ticket without installing an app.

**Current build · Batch 002 · v0.2.0** runs an offline demo identity card. Lift the badge from rest
to a reading angle or use the wake key. The screen goes dark after six seconds. Pairing, registration,
voice capture and email are planned. This build collects no attendee data.

## Start here

The first target is the **Waveshare ESP32-S3-LCD-1.54**, the compact version without touch.
The device must be usable through a venue outage. Pairing and voice are separate actions.
The microphone stays off during networking.

| Path | Purpose |
| --- | --- |
| [Firmware](firmware/edith/) | Batch 002. Standalone ESP-IDF badge, local demo identity, display wake and sleep |
| [Motion experiment](firmware/b01/) | Batch 001. RAM-only sensor and display diagnostic |
| [System design and release plan](docs/EDITH.md) | Product rules, interfaces, failure handling and field tests |

## Development order

1. Prove the wearable works alone, including sleep, recovery and storage.
2. Prove two people can choose each other offline, then test a crowded room.
3. Run a small event from check-in through private contact delivery with test data.
4. Add recommendations, voice Q&A and live registration integrations.
5. Rehearse outages and rollouts with progressively larger physical fleets.

Quipus and Persephone inform the design. Edith has its own firmware, data model and release cycle.
Keep real identities, motion traces, audio, credentials and flash backups out of Git.
