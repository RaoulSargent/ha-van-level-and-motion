"""Tests for the additive levelling snapshot."""

import json
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ha_van_level_and_motion"))

from ha_van_level_and_motion.mqtt_publisher import MqttPublisher, SNAPSHOT_TOPIC
from ha_van_level_and_motion.ha_van import make_level_snapshot


class SnapshotTest(unittest.TestCase):
    def test_snapshot_uses_oldest_window_read_and_preserves_missing_values(self):
        state = {"van_pitch": 2.0, "van_roll": None, "van_level_status": "Stabilising",
                 "accel_x_ms2": 1.0, "accel_y_ms2": 2.0, "accel_z_ms2": 9.0}
        snapshot = make_level_snapshot(state, [100.0, 101.0])
        self.assertEqual(snapshot["read_started_at"], 100.0)
        self.assertEqual(snapshot["van_pitch"], 2.0)
        self.assertIsNone(snapshot["van_roll"])
        self.assertEqual(snapshot["accel_z_ms2"], 9.0)
        self.assertEqual(make_level_snapshot(state, [None, 101.0])["read_started_at"], None)
        self.assertEqual(make_level_snapshot(state, [])["read_started_at"], None)

    def test_republish_does_not_refresh_snapshot_timestamp_or_change_legacy_state(self):
        publisher = MqttPublisher.__new__(MqttPublisher)
        publisher.state_lock = threading.Lock()
        publisher.client = Mock()
        publisher.client.is_connected.return_value = True
        state = {"van_pitch": 2.0}
        snapshot = {"read_started_at": 100.0, "van_pitch": 2.0}
        publisher.update_state(state, snapshot)
        publisher.publish_latest()
        publisher.publish_latest()
        calls = publisher.client.publish.call_args_list
        self.assertEqual(json.loads(calls[0].kwargs["payload"]), state)
        self.assertEqual(calls[1].args[0], SNAPSHOT_TOPIC)
        self.assertEqual(json.loads(calls[1].kwargs["payload"]), snapshot)
        self.assertEqual(json.loads(calls[3].kwargs["payload"]), snapshot)
        self.assertTrue(calls[1].kwargs["retain"])

    def test_discovery_uses_separate_topic_and_exposes_snapshot_attributes(self):
        publisher = MqttPublisher.__new__(MqttPublisher)
        publisher.client = Mock()
        publisher._publish_discovery()
        configs = [call for call in publisher.client.publish.call_args_list
                   if call.args[0].endswith("/level_snapshot/config")]
        self.assertEqual(len(configs), 1)
        config = json.loads(configs[0].kwargs["payload"])
        self.assertEqual(config["state_topic"], SNAPSHOT_TOPIC)
        self.assertEqual(config["json_attributes_topic"], SNAPSHOT_TOPIC)
        self.assertIn("availability_topic", config)


if __name__ == "__main__":
    unittest.main()
