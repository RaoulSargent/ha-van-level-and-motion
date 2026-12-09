"""Movement detector for the LSM6DS3.

This first version is deliberately diagnostic-only: it reports a movement
state and score but does not arm security or send notifications.
"""

from __future__ import annotations

import json
import math
import statistics
import threading
import time
from collections import deque
from pathlib import Path


SETTINGS_FILE = Path("/data/motion_settings.json")
BASELINE_SAMPLES = 150          # 3 seconds at 50 Hz
ACCEL_STABILITY_LIMIT_G = 0.02
GYRO_STABILITY_LIMIT_DPS = 0.75
# Gravity reference tracking is deliberately separate from motion triggering.
# A previously captured gravity vector must be allowed to follow a new stable
# sensor orientation; otherwise a moved-but-now-stationary board can remain at
# 200% indefinitely.
STATIONARY_WINDOW_SAMPLES = 25       # 0.5 seconds at 50 Hz
STATIONARY_ACCEL_NOISE_LIMIT_G = 0.015
STATIONARY_GYRO_LIMIT_DPS = 8.0
STATIONARY_CONFIRM_SECONDS = 0.4
GRAVITY_TRACKING_TIME_CONSTANT_S = 0.8
CLEAR_HOLD_SECONDS = 1.5


class MotionDetector:
    """Calibrates gyro bias and reports transient movement activity."""

    def __init__(self, sensitivity: int = 5):
        self._lock = threading.RLock()
        self._sensitivity = self._load_sensitivity(sensitivity)
        self._baseline = deque(maxlen=BASELINE_SAMPLES)
        self._calibrated = False
        self._status = "Waiting for stationary sensor"
        self._gyro_bias = (0.0, 0.0, 0.0)
        self._gravity_estimate = None
        self._last_update = None
        self._detected = False
        self._quiet_since = None
        self._score = 0.0
        self._dynamic_accel_g = 0.0
        self._rotation_rate_dps = 0.0
        self._stationary_window = deque(maxlen=STATIONARY_WINDOW_SAMPLES)
        self._stationary_since = None
        self._gravity_tracking = False

    @staticmethod
    def _valid_sensitivity(value) -> int:
        number = int(value)
        if not 1 <= number <= 10:
            raise ValueError("Motion sensitivity must be from 1 to 10")
        return number

    def _load_sensitivity(self, fallback: int) -> int:
        try:
            data = json.loads(SETTINGS_FILE.read_text())
            return self._valid_sensitivity(data.get("sensitivity", fallback))
        except FileNotFoundError:
            return self._valid_sensitivity(fallback)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return self._valid_sensitivity(fallback)

    def _save_settings(self) -> None:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        temp = SETTINGS_FILE.with_suffix(".tmp")
        temp.write_text(json.dumps({"sensitivity": self._sensitivity}, indent=2))
        temp.replace(SETTINGS_FILE)

    @property
    def sensitivity(self) -> int:
        with self._lock:
            return self._sensitivity

    @property
    def status(self) -> str:
        with self._lock:
            return self._status

    def set_sensitivity(self, value) -> None:
        value = self._valid_sensitivity(value)
        with self._lock:
            old = self._sensitivity
            self._sensitivity = value
            try:
                self._save_settings()
            except OSError:
                self._sensitivity = old
                raise

    def reset_baseline(self) -> None:
        """Forget gyro bias after an I2C interruption and recalibrate while still."""
        with self._lock:
            self._baseline.clear()
            self._calibrated = False
            self._status = "Waiting for stationary sensor"
            self._gyro_bias = (0.0, 0.0, 0.0)
            self._gravity_estimate = None
            self._last_update = None
            self._detected = False
            self._quiet_since = None
            self._score = 0.0
            self._dynamic_accel_g = 0.0
            self._rotation_rate_dps = 0.0
            self._stationary_window.clear()
            self._stationary_since = None
            self._gravity_tracking = False

    def _try_calibrate(self) -> bool:
        if len(self._baseline) < BASELINE_SAMPLES:
            return False

        samples = list(self._baseline)
        accel_rows = [item.accel_g for item in samples]
        gyro_rows = [item.gyro_dps for item in samples]

        mean_accel = tuple(
            statistics.mean(row[axis] for row in accel_rows)
            for axis in range(3)
        )
        mean_gyro = tuple(
            statistics.mean(row[axis] for row in gyro_rows)
            for axis in range(3)
        )
        accel_noise = max(
            statistics.pstdev(row[axis] for row in accel_rows)
            for axis in range(3)
        )
        gyro_noise = max(
            statistics.pstdev(row[axis] for row in gyro_rows)
            for axis in range(3)
        )
        gravity_magnitude = math.sqrt(sum(value * value for value in mean_accel))

        stable = (
            0.85 <= gravity_magnitude <= 1.15
            and accel_noise <= ACCEL_STABILITY_LIMIT_G
            and gyro_noise <= GYRO_STABILITY_LIMIT_DPS
        )

        if not stable:
            self._status = "Waiting for stationary sensor"
            return False

        self._gyro_bias = mean_gyro
        self._gravity_estimate = mean_accel
        self._calibrated = True
        self._status = "Ready"
        self._last_update = time.monotonic()
        self._stationary_window.clear()
        for row in accel_rows[-STATIONARY_WINDOW_SAMPLES:]:
            self._stationary_window.append(row)
        self._stationary_since = self._last_update
        self._gravity_tracking = False
        print(
            "Motion baseline calibrated. Gyroscope zero-rate bias: "
            f"X={mean_gyro[0]:+.2f}, Y={mean_gyro[1]:+.2f}, "
            f"Z={mean_gyro[2]:+.2f} deg/s",
            flush=True,
        )
        return True

    def update(self, sample, now: float | None = None) -> dict:
        """Process a sensor sample and return current motion diagnostics."""
        now = time.monotonic() if now is None else now

        with self._lock:
            if not self._calibrated:
                self._baseline.append(sample)
                self._try_calibrate()
                return self.snapshot()

            dt = 0.02 if self._last_update is None else max(0.001, min(now - self._last_update, 0.5))
            self._last_update = now

            accel = sample.accel_g
            gyro = tuple(
                sample.gyro_dps[i] - self._gyro_bias[i]
                for i in range(3)
            )

            rotation_rate = math.sqrt(sum(value * value for value in gyro))

            # Detect a genuinely settled sensor position independently of the
            # old gravity reference. This lets the reference follow a new
            # resting orientation after the board has been moved or re-mounted.
            self._stationary_window.append(accel)
            accel_magnitude = math.sqrt(sum(value * value for value in accel))

            stationary_noise = float("inf")
            if len(self._stationary_window) == STATIONARY_WINDOW_SAMPLES:
                stationary_noise = max(
                    statistics.pstdev(
                        row[axis] for row in self._stationary_window
                    )
                    for axis in range(3)
                )

            stationary_candidate = (
                0.85 <= accel_magnitude <= 1.15
                and stationary_noise <= STATIONARY_ACCEL_NOISE_LIMIT_G
                and rotation_rate <= STATIONARY_GYRO_LIMIT_DPS
            )

            if stationary_candidate:
                if self._stationary_since is None:
                    self._stationary_since = now

                if now - self._stationary_since >= STATIONARY_CONFIRM_SECONDS:
                    alpha = 1.0 - math.exp(
                        -dt / GRAVITY_TRACKING_TIME_CONSTANT_S
                    )
                    gravity = self._gravity_estimate
                    self._gravity_estimate = tuple(
                        gravity[i] + alpha * (accel[i] - gravity[i])
                        for i in range(3)
                    )
                    self._gravity_tracking = True
                else:
                    self._gravity_tracking = False
            else:
                self._stationary_since = None
                self._gravity_tracking = False

            # Calculate dynamic acceleration against the slowly adapting
            # gravity vector. The separate stationarity test above prevents
            # transient movement from being immediately absorbed as gravity.
            gravity = self._gravity_estimate
            dynamic = tuple(accel[i] - gravity[i] for i in range(3))
            dynamic_magnitude = math.sqrt(sum(value * value for value in dynamic))

            # Higher sensitivity lowers the trigger thresholds.
            sensitivity = self._sensitivity
            accel_threshold_g = 0.30 - (sensitivity - 1) * 0.028
            gyro_threshold_dps = 60.0 - (sensitivity - 1) * 5.0

            ratio = max(
                dynamic_magnitude / accel_threshold_g,
                rotation_rate / gyro_threshold_dps,
            )
            # Score is expressed as a percentage of the trigger level.
            # 100 means the movement threshold has been reached; values above
            # 100 show how far the signal exceeds that threshold.
            self._score = min(200.0, ratio * 100.0)
            self._dynamic_accel_g = dynamic_magnitude
            self._rotation_rate_dps = rotation_rate

            if ratio >= 1.0:
                self._detected = True
                self._quiet_since = None
            elif self._detected:
                if ratio < 0.60:
                    if self._quiet_since is None:
                        self._quiet_since = now
                    elif now - self._quiet_since >= CLEAR_HOLD_SECONDS:
                        self._detected = False
                        self._quiet_since = None
                else:
                    self._quiet_since = None

            self._status = "Ready"
            return self.snapshot()

    def snapshot(self) -> dict:
        """Return a thread-safe copy of the current detector state."""
        return {
            "movement_detected": "ON" if self._detected else "OFF",
            "motion_score": round(self._score, 1),
            "motion_calibration_status": self._status,
            "motion_sensitivity": self._sensitivity,
            "motion_dynamic_accel_g": round(self._dynamic_accel_g, 4),
            "motion_rotation_rate_dps": round(self._rotation_rate_dps, 2),
        }
