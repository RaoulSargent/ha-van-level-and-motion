"""Persistent arming, trigger counters and parked-only security alert logic."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path


SETTINGS_FILE = Path("/data/security_settings.json")
ALERT_COOLDOWN_SECONDS = 120.0
ALERT_PULSE_SECONDS = 12.0


def _non_negative_int(value, default=0):
    try:
        parsed = int(value)
        return max(0, parsed)
    except (TypeError, ValueError, OverflowError):
        return default


class VanSecurity:
    """Arms movement alerts only when the van state is confirmed parked.

    Lifetime and since-armed trigger counts are stored in the same persistent
    settings file as the armed state. The since-armed count resets only on a
    real transition from disarmed to armed; disarming leaves it untouched.
    """

    def __init__(self):
        self._lock = threading.RLock()
        settings = self._load_settings()
        self._armed = settings["armed"]
        self._total_trigger_count = settings["total_trigger_count"]
        self._armed_trigger_count = settings["armed_trigger_count"]
        self._last_movement = False
        self._last_alert_time = 0.0
        self._alert_until = 0.0
        self._status = (
            "Disarmed" if not self._armed
            else "Armed - waiting for GPS state"
        )

    @staticmethod
    def _load_settings() -> dict:
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Security settings must be a JSON object")
            return {
                "armed": data.get("armed") is True,
                "total_trigger_count": _non_negative_int(
                    data.get("total_trigger_count", 0)
                ),
                "armed_trigger_count": _non_negative_int(
                    data.get("armed_trigger_count", 0)
                ),
            }
        except FileNotFoundError:
            return {
                "armed": False,
                "total_trigger_count": 0,
                "armed_trigger_count": 0,
            }
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
            print(
                f"Security settings could not be read; using safe defaults: {error}",
                flush=True,
            )
            return {
                "armed": False,
                "total_trigger_count": 0,
                "armed_trigger_count": 0,
            }

    def _save_settings_locked(self) -> None:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = SETTINGS_FILE.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(
                {
                    "armed": self._armed,
                    "total_trigger_count": self._total_trigger_count,
                    "armed_trigger_count": self._armed_trigger_count,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        temporary.replace(SETTINGS_FILE)

    @property
    def armed(self) -> bool:
        with self._lock:
            return self._armed

    @property
    def total_trigger_count(self) -> int:
        with self._lock:
            return self._total_trigger_count

    @property
    def armed_trigger_count(self) -> int:
        with self._lock:
            return self._armed_trigger_count

    def set_armed(self, value: bool) -> None:
        if not isinstance(value, bool):
            raise ValueError("Armed state must be true or false")

        with self._lock:
            old_armed = self._armed
            old_armed_count = self._armed_trigger_count

            # Duplicate ON/OFF commands are not new arm/disarm events.
            if value == old_armed:
                return

            self._armed = value
            if value and not old_armed:
                # Reset only when the alarm is newly armed, never on disarm.
                self._armed_trigger_count = 0

            try:
                self._save_settings_locked()
            except OSError:
                self._armed = old_armed
                self._armed_trigger_count = old_armed_count
                raise

            # Treat the current movement state as a fresh baseline after a
            # genuine arm/disarm transition.
            self._last_movement = False
            if not value:
                self._alert_until = 0.0
                self._status = "Disarmed"
            else:
                self._status = "Armed - waiting for GPS state"

        print(
            f"Van Motion Security {'ARMED' if value else 'DISARMED'}.",
            flush=True,
        )
        if value and not old_armed:
            print("Since-armed security trigger count reset to zero.", flush=True)

    def reset_total_trigger_count(self) -> None:
        """Reset only the lifetime total. The since-armed count is unchanged."""
        with self._lock:
            old_total = self._total_trigger_count
            self._total_trigger_count = 0
            try:
                self._save_settings_locked()
            except OSError:
                self._total_trigger_count = old_total
                raise

        print(
            "Lifetime security trigger count reset to zero; "
            "since-armed count was left unchanged.",
            flush=True,
        )

    def update(
        self,
        motion_state: dict,
        gps_snapshot: dict,
        now: float | None = None,
    ) -> tuple[dict, bool]:
        now = time.monotonic() if now is None else now
        movement = motion_state.get("movement_detected") == "ON"
        motion_ready = motion_state.get("motion_calibration_status") == "Ready"
        gps_category = gps_snapshot.get("category", "unknown")
        raw_gps_state = str(gps_snapshot.get("raw_state", "unknown"))

        with self._lock:
            rising_movement = movement and not self._last_movement
            self._last_movement = movement

            if not self._armed:
                self._status = "Disarmed"
            elif gps_category == "moving":
                self._status = "Armed - driving suppression"
            elif gps_category != "parked":
                self._status = "Armed - GPS state unknown; alerts suppressed"
            elif not motion_ready:
                self._status = "Armed - motion detector calibrating"
            else:
                self._status = "Armed - monitoring while parked"

            event = False
            allowed = (
                self._armed
                and gps_category == "parked"
                and motion_ready
            )

            if rising_movement and allowed:
                if now - self._last_alert_time >= ALERT_COOLDOWN_SECONDS:
                    event = True
                    self._last_alert_time = now
                    self._alert_until = now + ALERT_PULSE_SECONDS
                    self._total_trigger_count += 1
                    self._armed_trigger_count += 1
                    try:
                        self._save_settings_locked()
                    except OSError as error:
                        # Keep running and retain the increment in memory. A
                        # disk-write failure is visible in the log rather than
                        # crashing the sensor loop.
                        print(
                            f"WARNING: Could not persist security trigger counts: {error}",
                            flush=True,
                        )

            state = {
                "security_armed": self._armed,
                "van_gps_state": raw_gps_state,
                "van_gps_state_class": gps_category,
                "van_gps_state_detail": gps_snapshot.get("detail", ""),
                "security_status": self._status,
                "security_alert": "ON" if now < self._alert_until else "OFF",
                "security_total_trigger_count": self._total_trigger_count,
                "security_armed_trigger_count": self._armed_trigger_count,
            }

            return state, event
