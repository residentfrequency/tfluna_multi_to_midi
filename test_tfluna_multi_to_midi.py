import unittest
from types import SimpleNamespace
from unittest.mock import patch

import tfluna_multi_to_midi as app


class FakeSerial:
    def __init__(self, data: bytes):
        self.data = bytearray(data)

    def read(self, size: int = 1) -> bytes:
        result = bytes(self.data[:size])
        del self.data[:size]
        return result


def frame(distance: int, valid_checksum: bool = True) -> bytes:
    data = bytearray([0x59, 0x59, distance & 0xFF, distance >> 8, 0, 0, 0, 0, 0])
    data[8] = sum(data[:8]) & 0xFF
    if not valid_checksum:
        data[8] ^= 0xFF
    return bytes(data)


class TfLunaTests(unittest.TestCase):
    def test_reads_valid_frame_after_noise(self):
        self.assertEqual(app.read_tfluna(FakeSerial(b"noise" + frame(237))), 237)

    def test_rejects_invalid_checksum(self):
        self.assertIsNone(app.read_tfluna(FakeSerial(frame(237, False))))

    def test_scales_and_clamps_distance(self):
        self.assertEqual(app.scale_to_midi(-1, 0, 100), 0)
        self.assertEqual(app.scale_to_midi(50, 0, 100), 64)
        self.assertEqual(app.scale_to_midi(101, 0, 100), 127)
        self.assertEqual(app.scale_to_midi(25, 0, 100, reverse=True), 95)

    def test_parses_cross_platform_port_names(self):
        config, list_only = app.parse_config(
            ["--min-cm", "20", "--max-cm", "300", "--reverse", "COM3", "/dev/cu.usbserial-1"]
        )
        self.assertFalse(list_only)
        self.assertEqual(config.ports, ["COM3", "/dev/cu.usbserial-1"])
        self.assertEqual((config.min_cm, config.max_cm, config.reverse), (20, 300, True))

    @patch.object(app, "auto_detect_sensor_ports", return_value=["/dev/cu.usbserial-1"])
    def test_auto_detects_when_ports_are_omitted(self, _detect):
        config, _ = app.parse_config([])
        self.assertEqual(config.ports, ["/dev/cu.usbserial-1"])

    @patch.object(
        app,
        "available_serial_ports",
        return_value=[
            SimpleNamespace(device="/dev/cu.SLAB_USBtoUART", vid=0x10C4, pid=0xEA60, location="1-1", serial_number="1"),
            SimpleNamespace(device="/dev/cu.usbserial-0001", vid=0x10C4, pid=0xEA60, location="1-1", serial_number="1"),
            SimpleNamespace(device="/dev/cu.usbserial-11320", vid=0x1A86, pid=0x7523, location="1-2", serial_number=None),
        ],
    )
    def test_auto_detection_deduplicates_hardware_aliases(self, _ports):
        self.assertEqual(
            app.auto_detect_sensor_ports(),
            ["/dev/cu.SLAB_USBtoUART", "/dev/cu.usbserial-11320"],
        )

    def test_rejects_invalid_range(self):
        with self.assertRaisesRegex(ValueError, "less than"):
            app.parse_config(["--min-cm", "100", "--max-cm", "100", "COM3"])


if __name__ == "__main__":
    unittest.main()
