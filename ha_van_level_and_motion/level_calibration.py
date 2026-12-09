
"""Persistent mounting calibration and van pitch/roll calculations."""

from __future__ import annotations

import json
import math
import statistics
import threading
from pathlib import Path


DATA_FILE = Path("/data/level_calibration.json")

AXES = {
    "X": (1.0, 0.0, 0.0),
    "Y": (0.0, 1.0, 0.0),
    "Z": (0.0, 0.0, 1.0),
}


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def normalise(vector):
    magnitude = math.sqrt(dot(vector, vector))

    if magnitude < 0.000001:
        raise ValueError("Cannot normalise a zero-length vector")

    return tuple(value / magnitude for value in vector)


class LevelCalibration:

    def __init__(self):
        self._lock = threading.RLock()

        self._data = {
            "calibrated": False,
            "up": None,
            "reference_axis": None,
            "forward_alignment_deg": 0.0,
	        "pitch_tolerance_deg": 1.0,
            "roll_tolerance_deg": 1.0,
        }

        self._status = "Not calibrated"
        self._load()

    def _load(self):
        try:
            data = json.loads(DATA_FILE.read_text())

            up = normalise(tuple(float(x) for x in data["up"]))
            axis = data["reference_axis"]

            if axis not in AXES:
                raise ValueError("Invalid reference axis")

            alignment = float(data.get("forward_alignment_deg", 0))

            if not math.isfinite(alignment) or not -180 <= alignment <= 180:
                raise ValueError("Invalid mounting alignment")

            pitch_tolerance = float(data.get("pitch_tolerance_deg", 1.0))
            roll_tolerance = float(data.get("roll_tolerance_deg", 1.0))

            if not math.isfinite(pitch_tolerance) or not 0.1 <= pitch_tolerance <= 10:
                pitch_tolerance = 1.0

            if not math.isfinite(roll_tolerance) or not 0.1 <= roll_tolerance <= 10:
                roll_tolerance = 1.0

            self._data = {
                "calibrated": True,
                "up": up,
                "reference_axis": axis,
                "forward_alignment_deg": alignment,
                "pitch_tolerance_deg": pitch_tolerance,
                "roll_tolerance_deg": roll_tolerance,
            }

            self._status = "Calibration loaded"

        except FileNotFoundError:
            self._status = "Not calibrated"

        except (ValueError, KeyError, TypeError, OSError):
            self._status = "Calibration file invalid"
            print("Existing calibration could not be loaded.", flush=True)

    def _save_locked(self):
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)

        temporary_file = DATA_FILE.with_suffix(".tmp")

        temporary_file.write_text(
            json.dumps(self._data, indent=2)
        )

        temporary_file.replace(DATA_FILE)

    @property
    def calibrated(self):
        with self._lock:
            return self._data["calibrated"]

    @property
    def status(self):
        with self._lock:
            return self._status

    @property
    def reference_axis(self):
        with self._lock:
            return self._data["reference_axis"] or "Not set"

    @property
    def forward_alignment_deg(self):
        with self._lock:
            return self._data["forward_alignment_deg"]

    @property
    def pitch_tolerance_deg(self):
        with self._lock:
            return self._data["pitch_tolerance_deg"]


    @property
    def roll_tolerance_deg(self):
        with self._lock:
            return self._data["roll_tolerance_deg"]


    def set_tolerance(self, axis, degrees):
        degrees = float(degrees)

        if not math.isfinite(degrees) or not 0.1 <= degrees <= 10:
            raise ValueError("Tolerance must be between 0.1 and 10 degrees")

        if axis not in ("pitch", "roll"):
            raise ValueError("Axis must be pitch or roll")

        key = f"{axis}_tolerance_deg"

        with self._lock:
            old_value = self._data[key]
            self._data[key] = degrees

            try:
                self._save_locked()
            except OSError:
                self._data[key] = old_value
                raise


    def set_status(self, status):
        with self._lock:
            self._status = status

    def set_forward_alignment(self, degrees):
        degrees = float(degrees)

        if not math.isfinite(degrees) or not -180 <= degrees <= 180:
            raise ValueError("Mounting alignment must be between -180 and 180")

        with self._lock:
            old_value = self._data["forward_alignment_deg"]

            self._data["forward_alignment_deg"] = degrees

            try:
                self._save_locked()
            except OSError:
                self._data["forward_alignment_deg"] = old_value
                raise

    def reset(self, samples):
        """Capture a new level reference from stationary samples."""

        if len(samples) < 100:
            self.set_status("Reset rejected: insufficient readings")
            return False, self.status

        accel = [sample.accel_g for sample in samples]
        gyro = [sample.gyro_dps for sample in samples]

        mean_accel = tuple(
            statistics.mean(row[axis] for row in accel)
            for axis in range(3)
        )

        magnitude = math.sqrt(dot(mean_accel, mean_accel))

        accel_noise = max(
            statistics.pstdev(row[axis] for row in accel)
            for axis in range(3)
        )

        gyro_noise = max(
            statistics.pstdev(row[axis] for row in gyro)
            for axis in range(3)
        )

        if not 0.85 <= magnitude <= 1.15:
            message = "Reset rejected: acceleration magnitude is abnormal"

        elif accel_noise > 0.02:
            message = "Reset rejected: accelerometer readings are unstable"

        elif gyro_noise > 1.0:
            message = "Reset rejected: gyroscope readings are unstable"

        else:
            message = None

        if message:
            self.set_status(message)
            return False, message

        up = normalise(mean_accel)

        # Select whichever positive sensor axis lies most nearly
        # in the horizontal plane.
        reference_axis = min(
            AXES,
            key=lambda name: abs(dot(AXES[name], up))
        )

        with self._lock:
            old_data = self._data.copy()

            self._data.update({
                "calibrated": True,
                "up": up,
                "reference_axis": reference_axis,
            })

            try:
                self._save_locked()
                self._status = "Level reference saved"

            except OSError as error:
                self._data = old_data
                self._status = "Reset failed: could not save calibration"
                return False, str(error)

        return True, "Level reference saved"

    def calculate(self, acceleration_g):
        """Return pitch and roll relative to the saved reference."""

        with self._lock:
            data = self._data.copy()

        if not data["calibrated"]:
            return None

        try:
            current_up = normalise(acceleration_g)
            reference_up = data["up"]

            # Project the selected sensor axis into the horizontal plane.
            reference_axis = AXES[data["reference_axis"]]

            projection_amount = dot(reference_axis, reference_up)

            projected_forward = tuple(
                reference_axis[i] -
                projection_amount * reference_up[i]
                for i in range(3)
            )

            forward_zero = normalise(projected_forward)
            right_zero = normalise(cross(reference_up, forward_zero))

            # Rotate the horizontal reference to align with the van.
            alignment = math.radians(data["forward_alignment_deg"])

            forward = tuple(
                math.cos(alignment) * forward_zero[i] +
                math.sin(alignment) * right_zero[i]
                for i in range(3)
            )

            right = normalise(cross(reference_up, forward))

            forward_component = dot(current_up, forward)
            right_component = dot(current_up, right)
            up_component = dot(current_up, reference_up)

            pitch = math.degrees(math.atan2(
                -forward_component,
                math.sqrt(right_component ** 2 + up_component ** 2)
            ))

            roll = math.degrees(math.atan2(
                right_component,
                math.sqrt(forward_component ** 2 + up_component ** 2)
            ))

            return pitch, roll

        except (ValueError, KeyError):
            return None
