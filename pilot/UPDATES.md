# Signed updates at the return desk

Batch 040 covers the Waveshare ESP32-S3-LCD-1.54. Staff choose the physical
badges and the order. Keep each badge on trusted USB for authorization and
post-boot checks. The application travels over local Wi-Fi. Run this between
events, after reconciling the meeting queue and returning each badge.
After a final USB identity check, allow its ten-second challenge to expire.
During that window the badge can report empty while refusing boot inspection.
[Bench results](../docs/FIELD.md) cover two devices.

## One-time setup

1. [Enroll each badge](README.md#enroll-once-per-unit) and register its
   [cordoned Kube32 worker](README.md#kube32-health-monitor). Preserve the
   controller and its scoped worker tokens. The maintenance desk needs no
   administrator token. Stop the normal pollers and close serial monitors.
2. On a private signing machine, supply `EDITH_SIGNING_PASSWORD` from a
   secret store. Use a unique high-entropy password of at least 20 bytes.
   Run the command below **once** in the repository root with a new private
   folder outside the checkout. Keep an independent recovery copy of the
   encrypted `release.p8` and protect the password separately. Never copy
   that private key to the badges or to a deployment-only machine.

```powershell
uv --project pilot run --locked --extra card python -m pilot.release --keys KEYS init
```

3. Copy only `edith_verifier.h` to a trusted build include directory.
   Set `EDITH_UPDATE_DIR` to that directory and `EDITH_UNIT_DIR` to the
   individual unit's enrollment folder. Use a [fresh build](../firmware/edith/README.md#build)
   for each device. Inspect the generated SDK configuration for
   `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y`. An old cached configuration
   can retain the previous setting.
4. **Check the installed bootloader separately.** Compiling a new application
   does not update an old bootloader. For an unconverted board, stop here
   for supervised USB migration. Read and verify a full private flash backup,
   the current app and selector state, and the partition table. The tested
   layout has two `0x3f0000` app slots at `0x20000` and `0x410000`. Establish
   and verify a bootable, enrolled baseline including the verifier, then
   install and read back the matching rollback loader on that board.
   Preserve the partition table, OTA selectors and eFuses during migration.
   A bootloader write interrupted by power loss may need USB recovery.
   Confirm a known-good boot and recovery on the first badge before proceeding.
   The rollout command never writes a bootloader.

## Prepare a release

Increase `PROJECT_VER` in `firmware/edith/CMakeLists.txt`. Use three decimal
components, each 0–999 with no leading zeros. Build from the same reviewed
source and verifier for every selected unit. Copy each unit's application
`firmware.bin` into its own private folder. Use the application alone.
The complete encrypted packet must fit within 2 MiB.

On the signing machine, supply the signing password to the signing process.
Use each image's matching enrollment directory. This command creates an
adjacent `.sig` file and refuses to overwrite it.

```powershell
uv --project pilot run --locked --extra card python -m pilot.release --keys KEYS sign --unit UNIT_A --image APP_A.bin
```

The P-256 signature covers the release format, board, device, version,
byte count and ESP image digest. The signer checks the embedded identity,
unit key and release verifier. Protect binaries, build directories, signing
materials and recovery copies. Each application contains a unit secret in
plaintext. These development badges use application-level signature checks.
Physical USB access and flash contents must remain under staff control.
Hardware Secure Boot and eFuse anti-rollback are outside this pilot.

## Preflight and install

Replace the uppercase paths and ports. Supply `EDITH_VENUE_SECRET` to the
desk, and `EDITH_WIFI_SSID` and `EDITH_WIFI_PASSPHRASE` only to setup.
Use the [private wireless network](README.md#wireless-health). The desk
initiates UDP 39338 for health and TCP 39340 for the update. Keep the
local TLS controller running. `STATE` is its private worker credential
directory and `CA_PEM` pins the trusted controller. Add `--api-port` if
the API uses a port other than 6443.

```powershell
uv --project pilot run --locked --extra card python -m pilot.wireless --state STATE setup --port PORT_A --ttl 600
uv --project pilot run --locked --extra card python -m pilot.rollout --state STATE --ca CA_PEM --verifier VERIFY/edith_verifier.h --target PORT_A APP_A.bin
```

The default preflight checks each signed image, enrollment, empty badge,
active profile, running version and worker identity. Check the printed order
and digests against the release record. For the first deployment use one
target. To stage several, repeat `--port` at setup and `--target PORT_B APP_B.bin`
on both rollout commands. Every target needs a distinct worker and address,
a common release version and over 50 seconds of session time remaining when
armed. Leave radio rest disabled. Keep groups small.

```powershell
uv --project pilot run --locked --extra card python -m pilot.rollout --state STATE --ca CA_PEM --verifier VERIFY/edith_verifier.h --target PORT_A APP_A.bin --execute
```

- The desk rechecks the worker, USB proof and Wi-Fi response before granting
  one transfer. The receiver waits up to 35 seconds. It checks the AES-GCM
  envelope, image digest, newer version and release signature in PSRAM before
  writing the inactive slot. It verifies the written image before selecting it.
- The trial boot drops Wi-Fi. The desk verifies the new slot, version and
  digest over USB, publishes health and renews the worker Lease. The same
  cordoned Node must report Ready over at least 30 seconds with no gap over
  10 seconds. A fresh authenticated USB confirmation makes the slot valid.
  The next transfer waits for that result. The controller stores health,
  while the desk retains the binary and controls the sequence.
- A failure halts promotion. A reset before acceptance triggers
  [ESP-IDF rollback](https://docs.espressif.com/projects/esp-idf/en/v5.5.3/esp32s3/api-reference/system/ota.html).
  The running trial requests rollback on failed local checks or after
  90 seconds without confirmation. A hang may require a supervised reset.
  Once accepted, a release needs a newer signed fix or supervised USB recovery.

## Verify after restart or interruption

Keep the badge powered. Allow an unconfirmed trial to settle. With the venue
secret, verifier, signed binary and USB alone, check the actual version,
slot, state and digest. This command never sends an install or confirmation.

```powershell
uv --project pilot run --locked --extra card python -m pilot.rollout --verify-installed --verifier VERIFY/edith_verifier.h --target PORT_A APP_A.bin
```

If the confirmation reply times out, the desk requests a fresh signed
boot proof without repeating the grant. Only a matching, valid image
passes. If that proof is unavailable, reconcile
the result with the expected release or the saved baseline before retrying.
Stop on a mismatch or missing proof. A repeat attempt requires fresh wireless
setup. Clear leftover profiles on any skipped or interrupted badges once idle.

```powershell
uv --project pilot run --locked --extra card python -m pilot.wireless --state STATE off --port PORT_A
```
