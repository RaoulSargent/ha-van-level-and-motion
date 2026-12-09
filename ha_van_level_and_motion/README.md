# HA Van Level and Motion

Home Assistant OS app for a Raspberry Pi connected to an STMicroelectronics LSM6DS3
six-axis inertial measurement unit (IMU). It publishes sensor measurements and controls
to Home Assistant through MQTT Discovery.

**App version:** 0.8.2  
**App slug:** `ha_van_level_and_motion`  
**Supported architecture:** `aarch64` (64-bit Raspberry Pi OS / Home Assistant OS)

## Features

- Six raw accelerometer and gyroscope axis measurements.
- Converted acceleration (m/s²) and rotation rate (°/s).
- Pitch and roll relative to a saved Level Reset reference.
- Persistent Level Reset and configurable mounting-forward alignment.
- Configurable pitch and roll level tolerances.
- Movement detection with sensitivity control, stationary baseline calibration,
  gyroscope bias compensation, and recovery after temporary I²C interruptions.
- Parked-only security arming using the Home Assistant entity `sensor.van_state`.
- Driving and unknown-GPS suppression for security alerts.
- Persistent lifetime and since-armed security trigger counters.
- Persistent wheelbase, front track, and rear track settings.
- Home Assistant MQTT Discovery for sensors, binary sensors, buttons, number controls,
  and the security switch.

## Hardware requirements

- Home Assistant OS on a 64-bit Raspberry Pi.
- ST LSM6DS3 breakout connected to I²C bus 1.
- The app expects the sensor at I²C address `0x6A`.
- I²C enabled on the Raspberry Pi host.
- The host device `/dev/i2c-1` available to the app.

The app requests `/dev/i2c-1` through its app configuration. Do not expose additional
host devices unless your own hardware setup requires them.

## Home Assistant requirements

- Mosquitto Broker (or another MQTT broker exposed through the Supervisor MQTT service).
- A Home Assistant entity named `sensor.van_state` for parked/moving state.
  - `parked` enables security monitoring while armed.
  - `moving` suppresses security alerts.
  - `unknown`, unavailable, stale, or unrecognised values suppress security alerts.
- The app uses the Home Assistant Core API to read `sensor.van_state` and create
  persistent Home Assistant notifications.

A GPS receiver is not required on the Pi running the app if another service in the
same Home Assistant instance supplies `sensor.van_state`. For development, a helper
and template sensor can provide this entity.

## Install

1. In Home Assistant, open **Settings → Apps → Install app**.
2. Open the repository menu and add:
   `https://github.com/RaoulSargent/ha-van-level-and-motion`
3. Wait for the repository and app image to become available.
4. Install **HA Van Level and Motion**.
5. Start the app and check its log for LSM6DS3 and MQTT connection messages.
6. Open the app's MQTT device and verify that entities are discovered.

The app is configured to start automatically after Home Assistant starts.

## First-time setup

1. Confirm the LSM6DS3 is detected and MQTT is connected.
2. Set Van Wheelbase, Van Front Track, and Van Rear Track to measured vehicle dimensions.
3. Set the preferred Pitch Level Tolerance and Roll Level Tolerance.
4. Install the sensor in its final mounting position.
5. Park the van on a genuinely level surface and press **Level Reset**.
6. Set **Mounting Forward Alignment** so the calculated pitch/roll directions correspond
   to the van's front/rear and left/right axes.
7. Verify sign conventions and ramp guidance before relying on them.

A development/workbench calibration must not be treated as the production van reference.

## Persistent data

The app stores its settings in the Supervisor-managed `/data` volume, including:

- `/data/level_calibration.json`
- `/data/motion_settings.json`
- `/data/security_settings.json`
- `/data/vehicle_settings.json`

The `/data` volume survives normal updates of this app. The new GitHub app uses the
new slug `ha_van_level_and_motion`; its data volume is distinct from the old local app
slug `bmi160_test`. Existing `/data` files are not automatically moved between those
two app installations.

## Development and releases

See the repository root README for GitHub Actions, GHCR publishing, release/version
management, and contribution guidance.
