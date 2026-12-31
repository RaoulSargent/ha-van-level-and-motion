"""Main application for HA Van Level and Motion."""

from __future__ import annotations

import math
import signal
import statistics
import threading
import time
from collections import deque

from lsm6ds3 import LSM6DS3, LSM6DS3Error
from level_calibration import LevelCalibration
from mqtt_publisher import MqttPublisher
from motion_detection import MotionDetector
from homeassistant_state import HomeAssistantAPI
from van_security import VanSecurity
from vehicle_settings import VehicleSettings


RUNNING = True

SAMPLE_INTERVAL = 0.02
PUBLISH_INTERVAL = 0.5
RESET_SAMPLE_COUNT = 150

INITIAL_RETRY_SECONDS = 0.5
MAX_RETRY_SECONDS = 10.0


def stop_application(signum, frame):
    global RUNNING
    RUNNING = False


def restored_calibration_status(calibration):
    return "Calibration loaded" if calibration.calibrated else "Not calibrated"


def configure_sensor_with_retries(sensor, publisher, calibration):
    """Keep the app alive and retry sensor setup until it succeeds."""
    retry_delay = INITIAL_RETRY_SECONDS

    while RUNNING:
        try:
            sensor.reconnect()
            sensor.configure()
            publisher.set_sensor_available(True)
            calibration.set_status(restored_calibration_status(calibration))
            print("LSM6DS3 detected and configured.", flush=True)
            return True
        except (OSError, LSM6DS3Error) as error:
            publisher.set_sensor_available(False)
            calibration.set_status("Sensor unavailable - reconnecting")
            print(
                f"Sensor setup failed: {error}. Retrying in "
                f"{retry_delay:.1f} seconds.",
                flush=True,
            )
            time.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, MAX_RETRY_SECONDS)

    return False


def read_sample_with_recovery(sensor, publisher, calibration):
    """Read a sample, recovering the I2C bus if a transaction fails."""
    try:
        return sensor.read_sample(), False
    except OSError as first_error:
        print(
            f"I2C read failed: {first_error}. Marking sensor unavailable.",
            flush=True,
        )

    publisher.set_sensor_available(False)
    calibration.set_status("Sensor unavailable - reconnecting")
    retry_delay = INITIAL_RETRY_SECONDS

    while RUNNING:
        print(
            f"Attempting I2C recovery in {retry_delay:.1f} seconds...",
            flush=True,
        )
        time.sleep(retry_delay)

        try:
            sensor.reconnect()
            sensor.configure()
            sample = sensor.read_sample()
        except (OSError, LSM6DS3Error) as error:
            print(f"I2C recovery attempt failed: {error}", flush=True)
            retry_delay = min(retry_delay * 2, MAX_RETRY_SECONDS)
            continue

        publisher.set_sensor_available(True)
        calibration.set_status(restored_calibration_status(calibration))
        print("I2C connection recovered; sensor is available again.", flush=True)
        return sample, True

    return None, True


def make_state(
    sample,
    calibration,
    accel_window,
    motion_state,
    security_state,
    vehicle_settings,
):
    ax, ay, az = sample.accel_raw
    gx, gy, gz = sample.gyro_raw

    amx, amy, amz = sample.accel_m_s2
    gdx, gdy, gdz = sample.gyro_dps

    state = {
        "accel_x_raw": ax,
        "accel_y_raw": ay,
        "accel_z_raw": az,
        "gyro_x_raw": gx,
        "gyro_y_raw": gy,
        "gyro_z_raw": gz,
        "accel_x_ms2": round(amx, 4),
        "accel_y_ms2": round(amy, 4),
        "accel_z_ms2": round(amz, 4),
        "gyro_x_dps": round(gdx, 4),
        "gyro_y_dps": round(gdy, 4),
        "gyro_z_dps": round(gdz, 4),
        "level_calibration_status": calibration.status,
        "mount_reference_axis": calibration.reference_axis,
        "pitch_tolerance_deg": calibration.pitch_tolerance_deg,
        "roll_tolerance_deg": calibration.roll_tolerance_deg,
        "wheelbase_m": vehicle_settings.wheelbase_m,
        "front_track_m": vehicle_settings.front_track_m,
        "rear_track_m": vehicle_settings.rear_track_m,
    }
    state.update(motion_state)
    state.update(security_state)

    state["van_pitch"] = None
    state["van_roll"] = None

    if not calibration.calibrated:
        state["van_level_status"] = "Not calibrated"
        return state

    if len(accel_window) < 10:
        state["van_level_status"] = "Stabilising"
        return state

    average_accel = tuple(
        sum(reading[axis] for reading in accel_window) / len(accel_window)
        for axis in range(3)
    )
    axis_noise = [
        statistics.pstdev(reading[axis] for reading in accel_window)
        for axis in range(3)
    ]
    magnitude = math.sqrt(sum(value * value for value in average_accel))
    stable = 0.85 <= magnitude <= 1.15 and max(axis_noise) <= 0.02
    angles = calibration.calculate(average_accel)

    if angles is None:
        state["van_level_status"] = "Unstable"
        return state

    pitch, roll = angles
    state["van_pitch"] = round(pitch, 2)
    state["van_roll"] = round(roll, 2)

    if not stable:
        state["van_level_status"] = "Unstable"
    elif (
        abs(pitch) <= calibration.pitch_tolerance_deg
        and abs(roll) <= calibration.roll_tolerance_deg
    ):
        state["van_level_status"] = "Level"
    else:
        state["van_level_status"] = "Not level"

    return state


def make_level_snapshot(state, read_times):
    keys = (
        "van_pitch", "van_roll", "van_level_status", "level_calibration_status",
        "accel_x_ms2", "accel_y_ms2", "accel_z_ms2",
    )
    snapshot = {key: state.get(key) for key in keys}
    snapshot["read_started_at"] = (
        min(read_times) if read_times and all(t is not None for t in read_times)
        else None
    )
    return snapshot


def update_security_and_publish(
    sample,
    calibration,
    accel_window,
    motion_state,
    gps_monitor,
    security,
    publisher,
    vehicle_settings,
    read_times,
):
    gps_snapshot = gps_monitor.snapshot()
    security_state, alert_event = security.update(motion_state, gps_snapshot)
    state = make_state(
        sample,
        calibration,
        accel_window,
        motion_state,
        security_state,
        vehicle_settings,
    )
    publisher.update_state(state, make_level_snapshot(state, read_times))

    if alert_event:
        print(
            "SECURITY ALERT: movement detected while armed and van state is parked.",
            flush=True,
        )
        HomeAssistantAPI.notify_async(gps_monitor, gps_snapshot["raw_state"])


def main():
    global RUNNING

    signal.signal(signal.SIGTERM, stop_application)
    signal.signal(signal.SIGINT, stop_application)

    publisher = None
    sensor = None
    gps_monitor = None

    try:
        print("==================================", flush=True)
        print(" HA Van Level and Motion", flush=True)
        print(" LSM6DS3 Security Integration", flush=True)
        print("==================================", flush=True)

        calibration = LevelCalibration()
        motion_detector = MotionDetector()
        security = VanSecurity()
        vehicle_settings = VehicleSettings()
        reset_requested = threading.Event()
        gps_monitor = HomeAssistantAPI(entity_id="sensor.van_state")
        sensor = LSM6DS3()

        publisher = MqttPublisher(
            on_level_reset=reset_requested.set,
            on_alignment_change=calibration.set_forward_alignment,
            on_tolerance_change=calibration.set_tolerance,
            on_motion_sensitivity_change=motion_detector.set_sensitivity,
            on_security_armed_change=security.set_armed,
            on_security_total_count_reset=security.reset_total_trigger_count,
            on_wheelbase_change=vehicle_settings.set_wheelbase,
            on_front_track_change=vehicle_settings.set_front_track,
            on_rear_track_change=vehicle_settings.set_rear_track,
            initial_alignment_deg=calibration.forward_alignment_deg,
            initial_motion_sensitivity=motion_detector.sensitivity,
            initial_security_armed=security.armed,
            initial_wheelbase_m=vehicle_settings.wheelbase_m,
            initial_front_track_m=vehicle_settings.front_track_m,
            initial_rear_track_m=vehicle_settings.rear_track_m,
        )

        publisher.set_sensor_available(False)
        publisher.start()
        gps_monitor.start()

        print(f"Calibration status: {calibration.status}", flush=True)
        print(
            f"Van Motion Security at startup: {'ARMED' if security.armed else 'DISARMED'}.",
            flush=True,
        )
        print("Driving-state source: sensor.van_state", flush=True)
        print(
            f"Vehicle dimensions: wheelbase={vehicle_settings.wheelbase_m:.2f} m, "
            f"front track={vehicle_settings.front_track_m:.2f} m, "
            f"rear track={vehicle_settings.rear_track_m:.2f} m.",
            flush=True,
        )
        print(
            f"Persistent security triggers: lifetime={security.total_trigger_count}, "
            f"since armed={security.armed_trigger_count}.",
            flush=True,
        )

        if not configure_sensor_with_retries(sensor, publisher, calibration):
            return 0

        accel_window = deque(maxlen=25)
        read_times = deque(maxlen=25)
        next_sample = time.monotonic()
        next_publish = next_sample

        print("Sampling at 50 Hz; publishing at 2 Hz.", flush=True)
        print(
            f"Motion sensitivity: {motion_detector.sensitivity}/10. "
            "Keep the sensor still briefly for motion baseline calibration.",
            flush=True,
        )

        motion_state = motion_detector.snapshot()
        security_state = security.update(motion_state, gps_monitor.snapshot())[0]
        last_sample = None

        while RUNNING:
            sample, recovered = read_sample_with_recovery(
                sensor, publisher, calibration
            )
            if sample is None:
                break

            if recovered:
                accel_window.clear()
                read_times.clear()
                motion_detector.reset_baseline()
                next_sample = time.monotonic()
                next_publish = next_sample

            last_sample = sample
            accel_window.append(sample.accel_g)
            read_times.append(sample.read_started_at)
            motion_state = motion_detector.update(sample)

            update_security_and_publish(
                sample,
                calibration,
                accel_window,
                motion_state,
                gps_monitor,
                security,
                publisher,
                vehicle_settings,
                read_times,
            )

            if reset_requested.is_set():
                reset_requested.clear()
                calibration.set_status("Calibrating - keep the sensor still")
                publisher.publish_latest()
                print(
                    f"Collecting {RESET_SAMPLE_COUNT} calibration samples.",
                    flush=True,
                )

                reset_samples = []
                reset_interrupted = False

                for _ in range(RESET_SAMPLE_COUNT):
                    if not RUNNING:
                        break
                    reading, recovered_during_reset = read_sample_with_recovery(
                        sensor, publisher, calibration
                    )
                    if reading is None or recovered_during_reset:
                        reset_interrupted = True
                        if reading is not None:
                            last_sample = reading
                        break
                    reset_samples.append(reading)
                    last_sample = reading
                    motion_state = motion_detector.update(reading)
                    time.sleep(SAMPLE_INTERVAL)

                if not RUNNING:
                    break

                if reset_interrupted:
                    calibration.set_status(
                        "Reset cancelled: sensor connection interrupted"
                    )
                    print(
                        "Level Reset cancelled because the sensor connection "
                        "was interrupted. The previous reference is unchanged.",
                        flush=True,
                    )
                    accel_window.clear()
                    read_times.clear()
                    if last_sample is not None:
                        accel_window.append(last_sample.accel_g)
                        read_times.append(last_sample.read_started_at)
                    motion_detector.reset_baseline()
                    motion_state = motion_detector.snapshot()
                else:
                    success, message = calibration.reset(reset_samples)
                    print(f"Level Reset: {message}", flush=True)
                    accel_window.clear()
                    read_times.clear()
                    for reading in reset_samples[-25:]:
                        accel_window.append(reading.accel_g)
                        read_times.append(reading.read_started_at)

                update_security_and_publish(
                    last_sample,
                    calibration,
                    accel_window,
                    motion_state,
                    gps_monitor,
                    security,
                    publisher,
                    vehicle_settings,
                    read_times,
                )
                publisher.publish_latest()
                next_sample = time.monotonic()
                next_publish = next_sample
                continue

            now = time.monotonic()
            if now >= next_publish:
                publisher.publish_latest()
                next_publish = now + PUBLISH_INTERVAL

            next_sample += SAMPLE_INTERVAL
            delay = next_sample - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                next_sample = time.monotonic()

        return 0

    except (OSError, RuntimeError, ValueError) as error:
        print(f"FATAL application error: {error}", flush=True)
        return 1

    finally:
        if gps_monitor is not None:
            gps_monitor.stop()
        if publisher is not None:
            publisher.stop()
        if sensor is not None:
            sensor.close()


if __name__ == "__main__":
    raise SystemExit(main())
