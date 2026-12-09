"""Read a Home Assistant entity through the Supervisor Core API."""

from __future__ import annotations

import json
import os
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_ENTITY_ID = "sensor.van_state"
POLL_INTERVAL_SECONDS = 2.0
REQUEST_TIMEOUT_SECONDS = 3.0
MAX_STATE_AGE_SECONDS = 8.0


class HomeAssistantAPI:
    """Small standard-library client for the Home Assistant Core API proxy."""

    def __init__(self, entity_id: str = DEFAULT_ENTITY_ID):
        self.entity_id = entity_id
        self.token = os.getenv("SUPERVISOR_TOKEN", "").strip()
        if not self.token:
            # The app's run.sh exports this token from S6's environment file.
            token_file = "/run/s6/container_environment/SUPERVISOR_TOKEN"
            try:
                with open(token_file, "r", encoding="utf-8") as handle:
                    self.token = handle.read().strip()
            except OSError:
                self.token = ""

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._raw_state = "unknown"
        self._category = "unknown"
        self._detail = "Waiting for Home Assistant state"
        self._last_success: float | None = None
        self._last_error: str | None = None

    @staticmethod
    def classify_state(raw_state: str) -> str:
        """Map common parked/moving labels to a safe normalized state."""
        value = " ".join(
            raw_state.strip().casefold().replace("_", " ").replace("-", " ").split()
        )

        parked_values = {
            "parked", "park", "stationary", "stopped", "not moving",
            "standstill", "at rest", "idle",
        }
        moving_values = {
            "moving", "move", "driving", "in motion", "on the move",
            "travelling", "traveling", "in transit",
        }

        if value in parked_values or value.startswith("parked "):
            return "parked"
        if value in moving_values or value.startswith("driv") or value.startswith("mov"):
            return "moving"
        return "unknown"

    def _request(self, path: str, payload: dict | None = None):
        if not self.token:
            raise RuntimeError("SUPERVISOR_TOKEN is unavailable")

        body = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"Authorization": f"Bearer {self.token}"}
        if body is not None:
            headers["Content-Type"] = "application/json"

        request = Request(
            f"http://supervisor{path}",
            data=body,
            headers=headers,
            method="GET" if body is None else "POST",
        )

        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))

    def read_entity_state(self) -> str:
        result = self._request(f"/core/api/states/{self.entity_id}")
        if not isinstance(result, dict):
            raise ValueError("Home Assistant returned an invalid entity-state response")
        state = result.get("state")
        if not isinstance(state, str) or not state.strip():
            raise ValueError(f"{self.entity_id} returned an empty state")
        return state.strip()

    def create_movement_notification(self, raw_state: str) -> None:
        """Create a Home Assistant persistent notification for a security event."""
        message = (
            "Movement was detected while Van Motion Armed was enabled and "
            f"{self.entity_id} reported '{raw_state}'."
        )
        self._request(
            "/core/api/services/persistent_notification/create",
            {
                "title": "Van security alert",
                "message": message,
                "notification_id": "ha_van_level_and_motion_alert",
            },
        )

    def start(self) -> None:
        if not self.token:
            print(
                "Home Assistant API token unavailable; GPS state will remain unknown "
                "and security alerts will be suppressed.",
                flush=True,
            )
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._poll_loop,
            name="van-state-poller",
            daemon=True,
        )
        self._thread.start()

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                raw = self.read_entity_state()
                category = self.classify_state(raw)
                with self._lock:
                    previous = (self._raw_state, self._category)
                    self._raw_state = raw
                    self._category = category
                    self._detail = "Available" if category != "unknown" else "Unrecognised state"
                    self._last_success = time.monotonic()
                    self._last_error = None
                    current = (self._raw_state, self._category)

                if current != previous:
                    print(
                        f"Van state from {self.entity_id}: {raw!r} ({category}).",
                        flush=True,
                    )

            except (HTTPError, URLError, TimeoutError, OSError, ValueError, RuntimeError) as error:
                error_text = str(error)
                with self._lock:
                    self._raw_state = "unknown"
                    self._category = "unknown"
                    self._detail = error_text
                    should_log = error_text != self._last_error
                    self._last_error = error_text
                if should_log:
                    print(
                        f"Cannot read {self.entity_id}; security alerts suppressed: "
                        f"{error_text}",
                        flush=True,
                    )

            self._stop_event.wait(POLL_INTERVAL_SECONDS)

    def snapshot(self) -> dict:
        now = time.monotonic()
        with self._lock:
            raw = self._raw_state
            category = self._category
            detail = self._detail
            last_success = self._last_success

        stale = last_success is None or now - last_success > MAX_STATE_AGE_SECONDS
        if stale:
            category = "unknown"
            detail = "GPS state missing or stale; security alerts suppressed"

        return {
            "raw_state": raw,
            "category": category,
            "detail": detail,
            "available": not stale,
        }

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)

    @staticmethod
    def notify_async(api: "HomeAssistantAPI", raw_state: str) -> None:
        def worker() -> None:
            try:
                api.create_movement_notification(raw_state)
                print("Home Assistant persistent security notification created.", flush=True)
            except (HTTPError, URLError, TimeoutError, OSError, ValueError, RuntimeError) as error:
                print(f"Could not create Home Assistant notification: {error}", flush=True)

        threading.Thread(
            target=worker,
            name="van-security-notification",
            daemon=True,
        ).start()
