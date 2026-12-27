import unittest

from provision import MAX_LINE, check_link, exchange, frames


class MockSerial:
    def __init__(self, fragments):
        self.fragments = iter(fragments)
        self.command = b""

    def write(self, command):
        self.command = command
        return len(command)

    def read_until(self, separator, size):
        return next(self.fragments, b"")


class ProvisionTests(unittest.TestCase):
    def test_chunks_round_trip_without_plaintext_field_arguments(self):
        fields = ("sid", "device", "venue.local", "Synthetic WiFi", "dummy-passphrase",
                  "synthetic-device-token", "fake cert\n" * 100)
        encoded = list(frames(fields, 443, 1760000000, 120, "00000001"))
        self.assertEqual(encoded[0][0], "BEGIN")
        self.assertEqual(encoded[-1], ("COMMIT", "V COMMIT 00000001"))
        result = bytearray()
        for stage, frame in encoded[1:-1]:
            self.assertEqual(stage, "DATA")
            self.assertLessEqual(len(frame), MAX_LINE)
            prefix, kind, tx, offset, chunk = frame.split()
            self.assertEqual((prefix, kind, tx), ("V", "DATA", "00000001"))
            self.assertEqual(int(offset), len(result))
            result.extend(bytes.fromhex(chunk))
        self.assertEqual(result, b"\0".join(item.encode("ascii") for item in fields) + b"\0")

    def test_fragmented_ack_and_overlong_console_noise(self):
        serial = MockSerial([b"x" * MAX_LINE, b"spill\n", b"V O", b"K COMMIT\r\n"])
        exchange(serial, "COMMIT", "V COMMIT 00000001")
        self.assertEqual(serial.command, b"V COMMIT 00000001\n")

    def test_rejected_frame_fails_without_echoing_it(self):
        serial = MockSerial([b"V ERR\n"])
        with self.assertRaisesRegex(ValueError, "^badge rejected the configuration frame$"):
            exchange(serial, "DATA", "V DATA 00000001 0 012345")

    def test_optional_live_mode_requires_the_requested_session(self):
        serial = MockSerial([b"Q LIVE wrong\n", b"Q LI", b"VE demo\r\n"])
        exchange(serial, "LIVE", "Q LIVE demo")
        self.assertEqual(serial.command, b"Q LIVE demo\n")
        with self.assertRaisesRegex(ValueError, "rejected"):
            exchange(MockSerial([b"Q ERROR state demo\n"]), "LIVE", "Q LIVE demo")

    def test_link_check_rejects_echo_and_wrong_session(self):
        serial = MockSerial([b"Q CHECK demo\n", b"Q CHECKED other\n", b"Q CHECKED demo\n"])
        exchange(serial, "CHECK", "Q CHECK demo")
        self.assertEqual(serial.command, b"Q CHECK demo\n")
        self.assertEqual(list(serial.fragments), [])
        with self.assertRaisesRegex(ValueError, "association"):
            exchange(MockSerial([b"Q ERROR check-4 demo\n"]), "CHECK", "Q CHECK demo")

    def test_check_failure_preserves_diagnosis_if_clear_also_fails(self):
        serial = MockSerial([b"Q ERROR state demo\n", b"V ERR\n"])
        with self.assertRaisesRegex(ValueError, "not idle.*Clearing unconfirmed"):
            check_link(serial, "demo")
        self.assertEqual(serial.command, b"V CLEAR\n")

    def test_distinguishes_tcp_timeout_from_tls_without_echoing_console(self):
        for line, expected in [(b"esp-tls: [sock=4] select() timeout", "TCP connection"),
                               (b"esp-tls-mbedtls: mbedtls_ssl_handshake failed", "TLS handshake")]:
            serial = MockSerial([line + b" private\n", b"Q ERROR check-1 demo\n", b"V OK CLEAR\n"])
            with self.assertRaisesRegex(ValueError, expected) as failure:
                check_link(serial, "demo")
            self.assertNotIn("private", str(failure.exception))
            self.assertEqual(serial.command, b"V CLEAR\n")


if __name__ == "__main__":
    unittest.main()
