"""Persistent vehicle geometry settings."""

from __future__ import annotations

import json
import math
import threading
from pathlib import Path


SETTINGS_FILE = Path("/data/vehicle_settings.json")

DEFAULT_WHEELBASE_M = 4.0
MIN_WHEELBASE_M = 2.0
MAX_WHEELBASE_M = 8.0
WHEELBASE_STEP_M = 0.05

DEFAULT_FRONT_TRACK_M = 1.70
DEFAULT_REAR_TRACK_M = 1.70
MIN_TRACK_M = 1.0
MAX_TRACK_M = 3.0
TRACK_STEP_M = 0.05


class VehicleSettings:
    """Stores persistent axle and track dimensions configured in Home Assistant."""

    def __init__(self):
        self._lock = threading.RLock()
        data = self._load_data()
        self._wheelbase_m = self._load_value(
            data, "wheelbase_m", DEFAULT_WHEELBASE_M, self._validate_wheelbase
        )
        self._front_track_m = self._load_value(
            data, "front_track_m", DEFAULT_FRONT_TRACK_M, self._validate_track
        )
        self._rear_track_m = self._load_value(
            data, "rear_track_m", DEFAULT_REAR_TRACK_M, self._validate_track
        )

    @staticmethod
    def _load_data() -> dict:
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Vehicle settings must contain a JSON object")
            return data
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
            print(
                f"Vehicle settings could not be read; using defaults: {error}",
                flush=True,
            )
            return {}

    @staticmethod
    def _load_value(data, key, default, validator):
        try:
            return validator(data.get(key, default))
        except (ValueError, TypeError, OverflowError) as error:
            print(
                f"Invalid saved {key}; using default {default:.2f} m: {error}",
                flush=True,
            )
            return default

    @staticmethod
    def _validate_number(value, label, minimum, maximum, step):
        if isinstance(value, bool):
            raise ValueError(f"{label} must be a number")
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(f"{label} must be a number") from error

        if not math.isfinite(number) or not minimum <= number <= maximum:
            raise ValueError(f"{label} must be between {minimum:g} and {maximum:g} metres")

        return round(round(number / step) * step, 2)

    @classmethod
    def _validate_wheelbase(cls, value):
        return cls._validate_number(
            value, "Wheelbase", MIN_WHEELBASE_M, MAX_WHEELBASE_M, WHEELBASE_STEP_M
        )

    @classmethod
    def _validate_track(cls, value):
        return cls._validate_number(
            value, "Track width", MIN_TRACK_M, MAX_TRACK_M, TRACK_STEP_M
        )

    def _save_locked(self):
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "wheelbase_m": self._wheelbase_m,
            "front_track_m": self._front_track_m,
            "rear_track_m": self._rear_track_m,
        }
        temporary = SETTINGS_FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
        temporary.replace(SETTINGS_FILE)

    @property
    def wheelbase_m(self) -> float:
        with self._lock:
            return self._wheelbase_m

    @property
    def front_track_m(self) -> float:
        with self._lock:
            return self._front_track_m

    @property
    def rear_track_m(self) -> float:
        with self._lock:
            return self._rear_track_m

    def set_wheelbase(self, value) -> None:
        wheelbase = self._validate_wheelbase(value)
        with self._lock:
            old_value = self._wheelbase_m
            self._wheelbase_m = wheelbase
            try:
                self._save_locked()
            except OSError:
                self._wheelbase_m = old_value
                raise
        print(f"Van wheelbase saved: {wheelbase:.2f} m.", flush=True)

    def set_front_track(self, value) -> None:
        track = self._validate_track(value)
        with self._lock:
            old_value = self._front_track_m
            self._front_track_m = track
            try:
                self._save_locked()
            except OSError:
                self._front_track_m = old_value
                raise
        print(f"Van front track saved: {track:.2f} m.", flush=True)

    def set_rear_track(self, value) -> None:
        track = self._validate_track(value)
        with self._lock:
            old_value = self._rear_track_m
            self._rear_track_m = track
            try:
                self._save_locked()
            except OSError:
                self._rear_track_m = old_value
                raise
        print(f"Van rear track saved: {track:.2f} m.", flush=True)
