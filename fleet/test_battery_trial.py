import io
import unittest

from fleet.battery_trial import charge, retention


def meter(events):
    return io.StringIO("time_s,into_pack_ma,status\n" + events)


class BatteryTests(unittest.TestCase):
    def test_brackets_after_a_transient_indication(self):
        trace = "0,720,charging\n10,0,complete\n20,720,charging\n30,0,complete\n90,0,complete\n"
        self.assertIsNone(charge(meter(trace), 60)["charge_time_bounds_s"])
        result = charge(meter(trace), 60, known_start=True)
        self.assertEqual(result["charge_time_bounds_s"], (20, 30))
        self.assertAlmostEqual(result["observed_input_mah"], 3)
        self.assertFalse(charge(meter(trace.split("90,")[0]), 60)["complete"])

    def test_rejects_bad_meter_data(self):
        for end in ("20,0,complete", "1,0,disconnected", "1,nan,charging", "1,-2,charging"):
            with self.assertRaises(ValueError):
                charge(meter("0,500,charging\n" + end), 5)
        with self.assertRaises(ValueError):
            charge(meter("1,500,charging"), 5, known_start=True)

    def test_voltage_change_is_not_an_estimate_of_capacity(self):
        header = "time_s,resting_mv\n"
        self.assertEqual(retention(io.StringIO(header + "0,4140\n86400,4120")),
                         dict(seconds=86400, start_mv=4140, end_mv=4120, change_mv=-20))
        for trace in ("", "0,4140", "1,4140\n1,4120", "1,4140\n2,0"):
            with self.assertRaises(ValueError):
                retention(io.StringIO(header + trace))
