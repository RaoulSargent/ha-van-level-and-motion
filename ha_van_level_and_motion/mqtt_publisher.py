"""MQTT publishing and Home Assistant Discovery."""

from __future__ import annotations

import json
import math
import os
import ssl
import threading

import paho.mqtt.client as mqtt


DEVICE_ID = "ha_van_level_and_motion"
DEVICE_NAME = "HA Van Level and Motion"

DISCOVERY_PREFIX = os.getenv("MQTT_DISCOVERY_PREFIX", "homeassistant")

STATE_TOPIC = f"{DEVICE_ID}/state"
SNAPSHOT_TOPIC = f"{DEVICE_ID}/level_snapshot"
AVAILABILITY_TOPIC = f"{DEVICE_ID}/availability"
HA_STATUS_TOPIC = "homeassistant/status"

LEVEL_RESET_TOPIC = f"{DEVICE_ID}/level_reset/set"
ALIGNMENT_COMMAND_TOPIC = f"{DEVICE_ID}/mounting_alignment/set"
ALIGNMENT_STATE_TOPIC = f"{DEVICE_ID}/mounting_alignment/state"
PITCH_TOLERANCE_COMMAND_TOPIC = f"{DEVICE_ID}/pitch_tolerance/set"
ROLL_TOLERANCE_COMMAND_TOPIC = f"{DEVICE_ID}/roll_tolerance/set"
MOTION_SENSITIVITY_COMMAND_TOPIC = f"{DEVICE_ID}/motion_sensitivity/set"
SECURITY_ARM_COMMAND_TOPIC = f"{DEVICE_ID}/security_armed/set"
SECURITY_TOTAL_COUNT_RESET_TOPIC = f"{DEVICE_ID}/security_total_count_reset/set"
WHEELBASE_COMMAND_TOPIC = f"{DEVICE_ID}/wheelbase/set"
FRONT_TRACK_COMMAND_TOPIC = f"{DEVICE_ID}/front_track/set"
REAR_TRACK_COMMAND_TOPIC = f"{DEVICE_ID}/rear_track/set"

DEVICE_INFO = {
    "identifiers": [DEVICE_ID],
    "name": DEVICE_NAME,
    "manufacturer": "STMicroelectronics",
    "model": "LSM6DS3",
}


# key, name, unit, state class, entity category
ENTITIES = [
    ("accel_x_raw", "Van Acceleration X Raw", None, "measurement", "diagnostic"),
    ("accel_y_raw", "Van Acceleration Y Raw", None, "measurement", "diagnostic"),
    ("accel_z_raw", "Van Acceleration Z Raw", None, "measurement", "diagnostic"),
    ("gyro_x_raw", "Van Gyroscope X Raw", None, "measurement", "diagnostic"),
    ("gyro_y_raw", "Van Gyroscope Y Raw", None, "measurement", "diagnostic"),
    ("gyro_z_raw", "Van Gyroscope Z Raw", None, "measurement", "diagnostic"),
    ("accel_x_ms2", "Van Acceleration X", "m/s²", "measurement", None),
    ("accel_y_ms2", "Van Acceleration Y", "m/s²", "measurement", None),
    ("accel_z_ms2", "Van Acceleration Z", "m/s²", "measurement", None),
    ("gyro_x_dps", "Van Gyroscope X", "°/s", "measurement", None),
    ("gyro_y_dps", "Van Gyroscope Y", "°/s", "measurement", None),
    ("gyro_z_dps", "Van Gyroscope Z", "°/s", "measurement", None),
    ("van_pitch", "Van Pitch", "°", "measurement_angle", None),
    ("van_roll", "Van Roll", "°", "measurement_angle", None),
    ("level_calibration_status", "Level Calibration Status", None, None, "diagnostic"),
    ("mount_reference_axis", "Mount Reference Axis", None, None, "diagnostic"),
    ("van_level_status", "Van Level Status", None, None, None),
    ("motion_score", "Van Motion Score", "%", "measurement", "diagnostic"),
    ("motion_calibration_status", "Motion Calibration Status", None, None, "diagnostic"),
    ("motion_dynamic_accel_g", "Motion Dynamic Acceleration", "g", "measurement", "diagnostic"),
    ("motion_rotation_rate_dps", "Motion Rotation Rate", "°/s", "measurement", "diagnostic"),
    ("van_gps_state", "Van GPS State", None, None, "diagnostic"),
    ("security_status", "Van Security Status", None, None, "diagnostic"),
    ("security_total_trigger_count", "Van Security Total Triggers", "triggers", None, "diagnostic"),
    ("security_armed_trigger_count", "Van Security Triggers Since Armed", "triggers", None, "diagnostic"),
]


class MqttPublisher:
    """Publishes sensor state and Home Assistant MQTT Discovery config."""

    def __init__(
        self,
        on_level_reset,
        on_alignment_change,
        on_tolerance_change,
        on_motion_sensitivity_change,
        on_security_armed_change,
        on_security_total_count_reset,
        on_wheelbase_change,
        on_front_track_change,
        on_rear_track_change,
        initial_alignment_deg=0.0,
        initial_motion_sensitivity=5,
        initial_security_armed=False,
        initial_wheelbase_m=4.0,
        initial_front_track_m=1.70,
        initial_rear_track_m=1.70,
    ):
        host = os.getenv("MQTT_HOST", "").strip()
        port = int(os.getenv("MQTT_PORT", "1883"))

        if not host:
            raise RuntimeError("MQTT_HOST has not been supplied")

        self.host = host
        self.port = port
        self.on_level_reset = on_level_reset
        self.on_alignment_change = on_alignment_change
        self.on_tolerance_change = on_tolerance_change
        self.on_motion_sensitivity_change = on_motion_sensitivity_change
        self.on_security_armed_change = on_security_armed_change
        self.on_security_total_count_reset = on_security_total_count_reset
        self.on_wheelbase_change = on_wheelbase_change
        self.on_front_track_change = on_front_track_change
        self.on_rear_track_change = on_rear_track_change
        self.initial_alignment_deg = initial_alignment_deg
        self.initial_motion_sensitivity = int(initial_motion_sensitivity)
        self.initial_security_armed = bool(initial_security_armed)
        self.initial_wheelbase_m = float(initial_wheelbase_m)
        self.initial_front_track_m = float(initial_front_track_m)
        self.initial_rear_track_m = float(initial_rear_track_m)

        self.state_lock = threading.Lock()
        self.latest_state = None
        self.latest_snapshot = None
        # The app sets this to True only after the sensor has configured.
        self.sensor_available = False

        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=DEVICE_ID,
            protocol=mqtt.MQTTv311,
        )

        username = os.getenv("MQTT_USER", "")
        password = os.getenv("MQTT_PASSWORD", "")
        if username:
            self.client.username_pw_set(username, password)

        use_tls = os.getenv("MQTT_SSL", "false").lower() in (
            "true", "1", "yes"
        )
        if use_tls:
            self.client.tls_set(cert_reqs=ssl.CERT_REQUIRED)

        self.client.will_set(
            AVAILABILITY_TOPIC,
            payload="offline",
            qos=1,
            retain=True,
        )

        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)

    def start(self):
        print(
            f"Connecting to MQTT broker at {self.host}:{self.port}",
            flush=True,
        )
        self.client.connect_async(self.host, self.port, keepalive=60)
        self.client.loop_start()

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if getattr(reason_code, "is_failure", False):
            print(f"MQTT connection failed: {reason_code}", flush=True)
            return

        print("MQTT connected.", flush=True)
        client.subscribe([
            (HA_STATUS_TOPIC, 0),
            (LEVEL_RESET_TOPIC, 0),
            (ALIGNMENT_COMMAND_TOPIC, 0),
            (PITCH_TOLERANCE_COMMAND_TOPIC, 0),
            (ROLL_TOLERANCE_COMMAND_TOPIC, 0),
            (MOTION_SENSITIVITY_COMMAND_TOPIC, 0),
            (SECURITY_ARM_COMMAND_TOPIC, 0),
            (SECURITY_TOTAL_COUNT_RESET_TOPIC, 0),
            (WHEELBASE_COMMAND_TOPIC, 0),
            (FRONT_TRACK_COMMAND_TOPIC, 0),
            (REAR_TRACK_COMMAND_TOPIC, 0),
        ])

        self._publish_availability(
            "online" if self.sensor_available else "offline"
        )
        self._publish_discovery()
        self._publish_alignment_state(self.initial_alignment_deg)
        self.publish_latest()

    def _on_message(self, client, userdata, message):
        payload = message.payload.decode(
            "utf-8", errors="replace"
        ).strip()

        if message.topic == HA_STATUS_TOPIC and payload == "online":
            print("Home Assistant online; refreshing discovery.", flush=True)
            self._publish_discovery()
            self._publish_availability(
                "online" if self.sensor_available else "offline"
            )
            self._publish_alignment_state(self.initial_alignment_deg)
            self.publish_latest()

        elif message.topic == LEVEL_RESET_TOPIC and payload == "RESET":
            print("Level Reset requested.", flush=True)
            self.on_level_reset()

        elif message.topic == ALIGNMENT_COMMAND_TOPIC:
            try:
                value = float(payload)
                if not math.isfinite(value) or not -180 <= value <= 180:
                    raise ValueError("Value outside allowed range")

                self.on_alignment_change(value)
                self.initial_alignment_deg = value
                self._publish_alignment_state(value)
                print(
                    f"Mounting forward alignment set to {value:.1f} degrees.",
                    flush=True,
                )
            except (ValueError, OSError) as error:
                print(f"Invalid mounting alignment: {error}", flush=True)

        elif message.topic in (
            PITCH_TOLERANCE_COMMAND_TOPIC,
            ROLL_TOLERANCE_COMMAND_TOPIC,
        ):
            axis = (
                "pitch"
                if message.topic == PITCH_TOLERANCE_COMMAND_TOPIC
                else "roll"
            )
            try:
                value = float(payload)
                if not math.isfinite(value) or not 0.1 <= value <= 10:
                    raise ValueError("Tolerance outside allowed range")

                self.on_tolerance_change(axis, value)
                print(
                    f"{axis.title()} tolerance set to {value:.1f} degrees.",
                    flush=True,
                )
            except (ValueError, OSError) as error:
                print(f"Invalid {axis} tolerance: {error}", flush=True)

        elif message.topic == MOTION_SENSITIVITY_COMMAND_TOPIC:
            try:
                numeric_value = float(payload)
                if not math.isfinite(numeric_value):
                    raise ValueError("Sensitivity must be a finite number")
                value = int(round(numeric_value))
                if abs(numeric_value - value) > 1e-6 or not 1 <= value <= 10:
                    raise ValueError("Sensitivity must be an integer from 1 to 10")
                self.on_motion_sensitivity_change(value)
                self.initial_motion_sensitivity = value
                print(f"Motion sensitivity set to {value}.", flush=True)
            except (ValueError, OSError) as error:
                print(f"Invalid motion sensitivity: {error}", flush=True)

        elif message.topic == SECURITY_TOTAL_COUNT_RESET_TOPIC:
            if payload.upper() not in ("PRESS", "RESET"):
                print(f"Ignoring invalid total-count reset payload: {payload!r}", flush=True)
                return
            try:
                self.on_security_total_count_reset()
                print("Lifetime security trigger count reset requested.", flush=True)
            except (ValueError, OSError) as error:
                print(f"Could not reset lifetime security trigger count: {error}", flush=True)

        elif message.topic == WHEELBASE_COMMAND_TOPIC:
            try:
                value = float(payload)
                if not math.isfinite(value) or not 2.0 <= value <= 8.0:
                    raise ValueError("Wheelbase must be between 2 and 8 metres")
                self.on_wheelbase_change(value)
                self.initial_wheelbase_m = round(value, 2)
                print(f"Van wheelbase set to {self.initial_wheelbase_m:.2f} m.", flush=True)
            except (ValueError, OSError) as error:
                print(f"Invalid van wheelbase: {error}", flush=True)

        elif message.topic in (FRONT_TRACK_COMMAND_TOPIC, REAR_TRACK_COMMAND_TOPIC):
            is_front = message.topic == FRONT_TRACK_COMMAND_TOPIC
            label = "front" if is_front else "rear"
            callback = self.on_front_track_change if is_front else self.on_rear_track_change
            try:
                value = float(payload)
                if not math.isfinite(value) or not 1.0 <= value <= 3.0:
                    raise ValueError("Track width must be between 1 and 3 metres")
                callback(value)
                rounded = round(round(value / 0.05) * 0.05, 2)
                if is_front:
                    self.initial_front_track_m = rounded
                else:
                    self.initial_rear_track_m = rounded
                print(f"Van {label} track set to {rounded:.2f} m.", flush=True)
            except (ValueError, OSError) as error:
                print(f"Invalid van {label} track: {error}", flush=True)

        elif message.topic == SECURITY_ARM_COMMAND_TOPIC:
            normalized = payload.casefold()
            if normalized in ("on", "true", "1"):
                armed = True
            elif normalized in ("off", "false", "0"):
                armed = False
            else:
                print(f"Ignoring invalid security switch payload: {payload!r}", flush=True)
                return

            try:
                self.on_security_armed_change(armed)
                self.initial_security_armed = armed
                print(
                    f"Van Motion Security switch changed to {'ARMED' if armed else 'DISARMED'}.",
                    flush=True,
                )
            except (ValueError, OSError) as error:
                print(f"Could not change security armed state: {error}", flush=True)

    def _publish_availability(self, status):
        self.client.publish(
            AVAILABILITY_TOPIC,
            payload=status,
            qos=1,
            retain=True,
        )

    def set_sensor_available(self, available: bool):
        """Update device availability without stopping the MQTT app."""
        self.sensor_available = bool(available)
        status = "online" if self.sensor_available else "offline"
        if self.client.is_connected():
            self._publish_availability(status)
        print(f"Sensor availability: {status}.", flush=True)

    def _publish_alignment_state(self, value):
        self.client.publish(
            ALIGNMENT_STATE_TOPIC,
            payload=str(round(float(value), 1)),
            qos=1,
            retain=True,
        )

    def _publish_discovery(self):
        for key, name, unit, state_class, category in ENTITIES:
            config = {
                "name": name,
                "unique_id": f"{DEVICE_ID}_{key}",
                "state_topic": STATE_TOPIC,
                "value_template": f"{{{{ value_json.{key} }}}}",
                "availability_topic": AVAILABILITY_TOPIC,
                "payload_available": "online",
                "payload_not_available": "offline",
                "device": DEVICE_INFO,
            }

            # Define stable default entity IDs for the new counters so the
            # companion dashboard card can reference them predictably.
            default_entity_ids = {
                "security_total_trigger_count": (
                    "sensor.ha_van_level_and_motion_van_security_total_triggers"
                ),
                "security_armed_trigger_count": (
                    "sensor.ha_van_level_and_motion_van_security_triggers_since_armed"
                ),
            }
            if key in default_entity_ids:
                config["default_entity_id"] = default_entity_ids[key]

            if unit:
                config["unit_of_measurement"] = unit
            if state_class:
                config["state_class"] = state_class
            if category:
                config["entity_category"] = category

            topic = (
                f"{DISCOVERY_PREFIX}/sensor/"
                f"{DEVICE_ID}/{key}/config"
            )
            self.client.publish(
                topic,
                payload=json.dumps(config),
                qos=1,
                retain=True,
            )

        snapshot_config = {
            "name": "Van Level Snapshot",
            "unique_id": f"{DEVICE_ID}_level_snapshot",
            "state_topic": SNAPSHOT_TOPIC,
            "value_template": "{{ value_json.van_level_status }}",
            "json_attributes_topic": SNAPSHOT_TOPIC,
            "availability_topic": AVAILABILITY_TOPIC,
            "payload_available": "online",
            "payload_not_available": "offline",
            "entity_category": "diagnostic",
            "device": DEVICE_INFO,
        }
        self.client.publish(
            f"{DISCOVERY_PREFIX}/sensor/{DEVICE_ID}/level_snapshot/config",
            payload=json.dumps(snapshot_config),
            qos=1,
            retain=True,
        )

        button_config = {
            "name": "Level Reset",
            "unique_id": f"{DEVICE_ID}_level_reset",
            "command_topic": LEVEL_RESET_TOPIC,
            "payload_press": "RESET",
            "availability_topic": AVAILABILITY_TOPIC,
            "entity_category": "config",
            "device": DEVICE_INFO,
        }
        self.client.publish(
            f"{DISCOVERY_PREFIX}/button/{DEVICE_ID}/level_reset/config",
            payload=json.dumps(button_config),
            qos=1,
            retain=True,
        )

        reset_count_button_config = {
            "name": "Reset Van Security Total Triggers",
            "unique_id": f"{DEVICE_ID}_reset_total_trigger_count",
            "default_entity_id": "button.ha_van_level_and_motion_reset_van_security_total_triggers",
            "command_topic": SECURITY_TOTAL_COUNT_RESET_TOPIC,
            "payload_press": "PRESS",
            "availability_topic": AVAILABILITY_TOPIC,
            "entity_category": "config",
            "device": DEVICE_INFO,
        }
        self.client.publish(
            f"{DISCOVERY_PREFIX}/button/{DEVICE_ID}/reset_total_trigger_count/config",
            payload=json.dumps(reset_count_button_config),
            qos=1,
            retain=True,
        )

        wheelbase_config = {
            "name": "Van Wheelbase",
            "unique_id": f"{DEVICE_ID}_wheelbase",
            "default_entity_id": "number.ha_van_level_and_motion_van_wheelbase",
            "state_topic": STATE_TOPIC,
            "value_template": "{{ value_json.wheelbase_m }}",
            "command_topic": WHEELBASE_COMMAND_TOPIC,
            "min": 2.0,
            "max": 8.0,
            "step": 0.05,
            "mode": "slider",
            "unit_of_measurement": "m",
            "availability_topic": AVAILABILITY_TOPIC,
            "entity_category": "config",
            "device": DEVICE_INFO,
        }
        self.client.publish(
            f"{DISCOVERY_PREFIX}/number/{DEVICE_ID}/wheelbase/config",
            payload=json.dumps(wheelbase_config),
            qos=1,
            retain=True,
        )

        for axle, command_topic, default_entity_id in (
            (
                "front",
                FRONT_TRACK_COMMAND_TOPIC,
                "number.ha_van_level_and_motion_van_front_track",
            ),
            (
                "rear",
                REAR_TRACK_COMMAND_TOPIC,
                "number.ha_van_level_and_motion_van_rear_track",
            ),
        ):
            track_config = {
                "name": f"Van {axle.title()} Track",
                "unique_id": f"{DEVICE_ID}_{axle}_track",
                "default_entity_id": default_entity_id,
                "state_topic": STATE_TOPIC,
                "value_template": f"{{{{ value_json.{axle}_track_m }}}}",
                "command_topic": command_topic,
                "min": 1.0,
                "max": 3.0,
                "step": 0.05,
                "mode": "slider",
                "unit_of_measurement": "m",
                "availability_topic": AVAILABILITY_TOPIC,
                "entity_category": "config",
                "device": DEVICE_INFO,
            }
            self.client.publish(
                f"{DISCOVERY_PREFIX}/number/{DEVICE_ID}/{axle}_track/config",
                payload=json.dumps(track_config),
                qos=1,
                retain=True,
            )

        number_config = {
            "name": "Mounting Forward Alignment",
            "unique_id": f"{DEVICE_ID}_mounting_alignment",
            "state_topic": ALIGNMENT_STATE_TOPIC,
            "command_topic": ALIGNMENT_COMMAND_TOPIC,
            "min": -180,
            "max": 180,
            "step": 1,
            "mode": "slider",
            "unit_of_measurement": "°",
            "availability_topic": AVAILABILITY_TOPIC,
            "entity_category": "config",
            "device": DEVICE_INFO,
        }
        self.client.publish(
            f"{DISCOVERY_PREFIX}/number/{DEVICE_ID}/mounting_alignment/config",
            payload=json.dumps(number_config),
            qos=1,
            retain=True,
        )

        for axis, command_topic in (
            ("pitch", PITCH_TOLERANCE_COMMAND_TOPIC),
            ("roll", ROLL_TOLERANCE_COMMAND_TOPIC),
        ):
            config = {
                "name": f"{axis.title()} Level Tolerance",
                "unique_id": f"{DEVICE_ID}_{axis}_tolerance",
                "state_topic": STATE_TOPIC,
                "value_template": f"{{{{ value_json.{axis}_tolerance_deg }}}}",
                "command_topic": command_topic,
                "min": 0.1,
                "max": 10.0,
                "step": 0.1,
                "mode": "slider",
                "unit_of_measurement": "°",
                "availability_topic": AVAILABILITY_TOPIC,
                "entity_category": "config",
                "device": DEVICE_INFO,
            }
            topic = (
                f"{DISCOVERY_PREFIX}/number/"
                f"{DEVICE_ID}/{axis}_tolerance/config"
            )
            self.client.publish(
                topic,
                payload=json.dumps(config),
                qos=1,
                retain=True,
            )

        motion_binary_config = {
            "name": "Movement Detected",
            "unique_id": f"{DEVICE_ID}_movement_detected",
            "state_topic": STATE_TOPIC,
            "value_template": "{{ value_json.movement_detected }}",
            "payload_on": "ON",
            "payload_off": "OFF",
            "device_class": "motion",
            "availability_topic": AVAILABILITY_TOPIC,
            "payload_available": "online",
            "payload_not_available": "offline",
            "device": DEVICE_INFO,
        }
        self.client.publish(
            f"{DISCOVERY_PREFIX}/binary_sensor/{DEVICE_ID}/movement_detected/config",
            payload=json.dumps(motion_binary_config),
            qos=1,
            retain=True,
        )

        motion_sensitivity_config = {
            "name": "Motion Sensitivity",
            "unique_id": f"{DEVICE_ID}_motion_sensitivity",
            "state_topic": STATE_TOPIC,
            "value_template": "{{ value_json.motion_sensitivity }}",
            "command_topic": MOTION_SENSITIVITY_COMMAND_TOPIC,
            "min": 1,
            "max": 10,
            "step": 1,
            "mode": "slider",
            "availability_topic": AVAILABILITY_TOPIC,
            "entity_category": "config",
            "device": DEVICE_INFO,
        }
        self.client.publish(
            f"{DISCOVERY_PREFIX}/number/{DEVICE_ID}/motion_sensitivity/config",
            payload=json.dumps(motion_sensitivity_config),
            qos=1,
            retain=True,
        )

        security_switch_config = {
            "name": "Van Motion Armed",
            "unique_id": f"{DEVICE_ID}_security_armed",
            "state_topic": STATE_TOPIC,
            "value_template": "{{ 'ON' if value_json.security_armed else 'OFF' }}",
            "command_topic": SECURITY_ARM_COMMAND_TOPIC,
            "payload_on": "ON",
            "payload_off": "OFF",
            "state_on": "ON",
            "state_off": "OFF",
            "availability_topic": AVAILABILITY_TOPIC,
            "entity_category": "config",
            "device": DEVICE_INFO,
        }
        self.client.publish(
            f"{DISCOVERY_PREFIX}/switch/{DEVICE_ID}/security_armed/config",
            payload=json.dumps(security_switch_config),
            qos=1,
            retain=True,
        )

        security_alert_config = {
            "name": "Van Security Alert",
            "unique_id": f"{DEVICE_ID}_security_alert",
            "state_topic": STATE_TOPIC,
            "value_template": "{{ value_json.security_alert }}",
            "payload_on": "ON",
            "payload_off": "OFF",
            "device_class": "safety",
            "availability_topic": AVAILABILITY_TOPIC,
            "payload_available": "online",
            "payload_not_available": "offline",
            "device": DEVICE_INFO,
        }
        self.client.publish(
            f"{DISCOVERY_PREFIX}/binary_sensor/{DEVICE_ID}/security_alert/config",
            payload=json.dumps(security_alert_config),
            qos=1,
            retain=True,
        )

        print(
            f"Published discovery for {len(ENTITIES)} sensors, "
            "two binary sensors, two buttons, seven number controls and "
            "one security switch.",
            flush=True,
        )

    def update_state(self, state, snapshot=None):
        with self.state_lock:
            self.latest_state = state
            self.latest_snapshot = snapshot

    def publish_latest(self):
        if not self.client.is_connected():
            return
        with self.state_lock:
            state = self.latest_state
            snapshot = self.latest_snapshot
        if state is None:
            return
        self.client.publish(
            STATE_TOPIC,
            payload=json.dumps(state, allow_nan=False),
            qos=0,
            retain=True,
        )
        if snapshot is not None:
            self.client.publish(
                SNAPSHOT_TOPIC,
                payload=json.dumps(snapshot, allow_nan=False),
                qos=0,
                retain=True,
            )

    def stop(self):
        print("Stopping MQTT publisher.", flush=True)
        if self.client.is_connected():
            self._publish_availability("offline")
            self.client.disconnect()
        self.client.loop_stop()
