"""Tests for the sensor acquisition timestamp."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ha_van_level_and_motion import lsm6ds3


class SampleTimestampTest(unittest.TestCase):
    def test_timestamp_is_captured_before_i2c_read(self):
        calls = []
        with patch.object(lsm6ds3.time, "time", side_effect=lambda: calls.append("time") or 1234.5):
            sensor = lsm6ds3.LSM6DS3.__new__(lsm6ds3.LSM6DS3)
            with patch.object(
                sensor, "read_block", side_effect=lambda *_: calls.append("read") or [0] * 12
            ):
                sample = sensor.read_sample()
        self.assertEqual(sample.read_started_at, 1234.5)
        self.assertEqual(calls, ["time", "read"])


if __name__ == "__main__":
    unittest.main()
