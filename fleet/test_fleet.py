import io
import unittest

from fleet.maintenance import review
from fleet.observe import Venue, diagnostics
from fleet.power import budget, integrate
from fleet.rehearsal import rehearse


class ObserveTest(unittest.TestCase):
    def test_serial(self):
        line = ("\x1b[0;32mI (30000) edith: diag up 30s display off wakes button 2 lift 1 "
                "serial 0 imu ok reads 630 errors 0 accel -18 1 999 mg heap 120000\x1b[0m")
        report = diagnostics([line, "unrelated", "edith: diag up ?", line.replace("up 30", "up 1")])
        self.assertEqual((report["samples"], report["malformed"], report["possible_resets"]), (2, 1, 1))
        self.assertEqual(report["latest"]["x"], -18)
        self.assertEqual(report["minimum_heap_bytes"], 120000)

    def test_worker_lifecycle(self):
        venue = Venue("e")

        def emit(at, kind, **fields):
            return venue.apply(dict(event="e", at=at, kind=kind, **fields))

        def state(at):
            return venue.snapshot(at)["workers"]["badge"]

        emit(0, "connect", worker="badge", cursor=0)
        self.assertEqual(state(4), "online")
        self.assertEqual(state(5), "heartbeat_due")
        self.assertEqual(state(14), "heartbeat_due")
        self.assertEqual(state(15), "offline")
        with self.assertRaisesRegex(ValueError, "reconnect"):
            emit(15, "heartbeat", worker="badge")
        emit(15, "connect", worker="badge", cursor=0)
        emit(16, "sleep", worker="badge", wake_at=60)
        emit(40, "session", cursor=1, session="qa-a")
        self.assertEqual(state(59), "sleeping")
        self.assertEqual(state(60), "awaiting_wake")
        self.assertEqual(state(74), "awaiting_wake")
        self.assertEqual(state(75), "offline")
        with self.assertRaisesRegex(ValueError, "ahead"):
            emit(75, "connect", worker="badge", cursor=2)
        self.assertEqual(emit(75, "connect", worker="badge", cursor=0)["session"], "qa-a")
        self.assertEqual(state(75), "online")
        with self.assertRaisesRegex(ValueError, "another event"):
            venue.apply(dict(event="other", at=76, kind="heartbeat", worker="badge"))
        with self.assertRaisesRegex(ValueError, "ordered"):
            emit(74, "heartbeat", worker="badge")


def evidence():
    labels = {"kube32.io/chip": "esp32s3", "kube32.io/board": "badge-s3",
              "ring": "single", "node-role.kubernetes.io/worker": ""}
    return {
        "maintenance_window": True, "live_session": False, "management_available": True,
        "safety": {"recipient_disclosure": False, "acknowledged_record_lost": False,
                   "unsafe_reassignment": False},
        "board": "badge-s3", "chip": "esp32s3", "worker": "badge-1", "uid": "uid1",
        "ring": "single", "image_bytes": 1000, "previous_sha256": "a" * 64,
        "candidate_sha256": "b" * 64, "paused_selection_verified": True,
        "signed_board_image_verified": True, "expected_fault": False,
        "rollout": {"spec": {"nodeSelector": labels.copy(), "sha256": "b" * 64},
                    "status": {"phase": "Complete", "targets": [{"name": "badge-1", "uid": "uid1"}]}},
        "node": {"metadata": {"name": "badge-1", "uid": "uid1", "labels": labels,
                              "annotations": {"kube32.io/firmware-chip": "esp32s3",
                                              "kube32.io/firmware-slot-bytes": "2000",
                                              "kube32.io/firmware-sha256": "b" * 64,
                                              "kube32.io/firmware-state": "Confirmed"}},
                 "status": {"conditions": [{"type": "Ready", "status": "True"},
                                           {"type": "FirmwareUpdate", "reason": "UpToDate"}]}},
    }


class MaintenanceTest(unittest.TestCase):
    def test_pass_hold_and_stop(self):
        self.assertEqual(review(evidence())["decision"], "canary_pass")
        self.assertEqual(review(dict(evidence(), management_available=False))["decision"], "hold")
        self.assertEqual(review(dict(evidence(), live_session=True))["decision"], "stop")
        self.assertEqual(review(dict(evidence(), expected_fault=True))["decision"], "stop")
        self.assertEqual(review(dict(evidence(), image_bytes=2001))["decision"], "stop")
        self.assertEqual(review(dict(evidence(), uid="replacement"))["decision"], "stop")

    def test_bad_update_and_rollback(self):
        data = evidence()
        data["rollout"]["status"]["phase"] = "Failed"
        self.assertFalse(review(data)["rollback_verified"])
        data["node"]["status"]["conditions"][1]["reason"] = "RolledBack"
        notes = data["node"]["metadata"]["annotations"]
        notes["kube32.io/firmware-sha256"] = "a" * 64
        notes["kube32.io/firmware-failed"] = "b" * 64
        self.assertEqual(review(data)["decision"], "stop")
        self.assertTrue(review(data)["rollback_verified"])
        del notes["kube32.io/firmware-failed"]
        self.assertFalse(review(data)["rollback_verified"])


class PowerTest(unittest.TestCase):
    def test_first_pack_budget(self):
        result = budget(80)
        self.assertEqual(result["capacity_mah"], 1000)
        self.assertEqual(result["usable_mah"], 800)
        self.assertEqual(result["projected_hours"], 10)
        self.assertEqual(result["nominal_hours_to_empty"], 12.5)
        self.assertAlmostEqual(result["max_average_ma_12h"], 800 / 12)
        self.assertEqual(result["max_average_ma_16h"], 50)
        self.assertIsNone(budget(0)["projected_hours"])
        for args in [(-1,), (float("nan"),), (90, 0), (90, 1000, 1)]:
            with self.assertRaises(ValueError):
                budget(*args)

    def test_integral_and_state_accounting(self):
        trace = io.StringIO("time_s,current_ma,state\n0,100,idle\n3600,300,view\n7200,100,idle\n")
        result = integrate(trace, max_gap_s=3600)
        self.assertEqual(result["mah"], 400)
        self.assertEqual(result["states"]["idle"]["mah"], 200)
        self.assertEqual(result["states"]["view"]["mah"], 200)
        self.assertEqual(result["projected_hours"], 4)
        self.assertFalse(result["measured_16h_with_reserve"])

    def test_measurement_checkpoints_and_gap(self):
        trace = "time_s,current_ma,state\n0,200,idle\n61200,200,idle\n"
        self.assertFalse(integrate(io.StringIO(trace), max_gap_s=61200)["measured_12h_with_reserve"])
        self.assertTrue(integrate(io.StringIO(trace), capacity_mah=4000,
                                  max_gap_s=61200)["measured_16h_with_reserve"])
        with self.assertRaisesRegex(ValueError, "sample gap"):
            integrate(io.StringIO(trace), max_gap_s=1)


class RehearsalTest(unittest.TestCase):
    def test_all_scales(self):
        for size in (25, 100, 500):
            with self.subTest(size=size):
                result = rehearse(size)
                self.assertTrue(result["passed"])
                self.assertEqual(result["outage_states"], {"offline": size * 4 // 5,
                                                           "sleeping": size // 5})
                self.assertEqual(result["returns_reconciled"], size)
                self.assertEqual(result["acknowledgements_retried"], min(25, size * 4 // 5))
