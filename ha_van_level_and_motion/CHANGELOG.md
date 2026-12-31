# Changelog

## 0.8.3

- Adds an experimental diagnostic snapshot of the level readings and their oldest
  I²C read-start time. This timestamp does not establish hardware measurement
  freshness; the snapshot is not yet suitable for levelling guidance.

## 0.8.2

- Recovers the motion detector gravity reference after the sensor settles in a new
  stationary orientation, so the motion score can return towards zero.
- Includes the previous persistent wheelbase and front/rear track settings.
- Includes persistent lifetime and since-armed security trigger counters and the
  lifetime counter reset button.
- Includes I²C reconnect/reconfiguration recovery and sensor availability reporting.
- Includes parked-only security suppression using `sensor.van_state`.

## 0.8.1

- Added persistent front and rear track-width sliders.

## 0.8.0

- Added persistent security trigger counters and reset control.
- Added persistent wheelbase slider.
