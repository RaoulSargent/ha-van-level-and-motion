# App documentation

## MQTT and entity discovery

The app uses the Supervisor MQTT service and Home Assistant MQTT Discovery. It creates
one device named **HA Van Level and Motion** with:

- Raw accelerometer X/Y/Z and gyroscope X/Y/Z diagnostic sensors.
- Converted acceleration X/Y/Z and angular velocity X/Y/Z sensors.
- Van Pitch, Van Roll, and Van Level Status.
- Level Calibration Status and Mount Reference Axis.
- Van Motion Score, Motion Calibration Status, Motion Dynamic Acceleration,
  Motion Rotation Rate, and Movement Detected.
- Van GPS State and Van Security Status.
- Van Security Total Triggers and Van Security Triggers Since Armed.
- Van Motion Armed switch and Van Security Alert binary sensor.
- Level Reset and Reset Van Security Total Triggers buttons.
- Mounting Forward Alignment, Pitch Level Tolerance, Roll Level Tolerance,
  Motion Sensitivity, Van Wheelbase, Van Front Track, and Van Rear Track number controls.

MQTT entity IDs can be preserved in Home Assistant's entity registry. If an installation
has customised an entity ID, use the actual ID shown under Settings → Devices & services
→ Entities in the dashboard-card configuration.

## Level calibration

Level Reset captures a stable gravity reference and saves it in `/data`.
The sensor does not have to be mounted physically level. Mounting Forward Alignment
is used to align the selected horizontal reference axis with the van's forward direction.

Reset only when the van is stationary on a surface known to be level. The app checks
sample stability before accepting a new reference.

Pitch and roll tolerances are separately configurable from 0.1° to 10.0°. The cards
should use these existing number entities rather than maintaining separate tolerances.

## Vehicle geometry

The app exposes persistent slider entities:

| Setting | Range | Step | Units |
|---|---:|---:|---|
| Van Wheelbase | 2.00–8.00 | 0.05 | m |
| Van Front Track | 1.00–3.00 | 0.05 | m |
| Van Rear Track | 1.00–3.00 | 0.05 | m |

Measure wheelbase between the front and rear axle centres. Measure each track width
between the left and right wheel-position centres at that axle. For twin rear wheels,
use the midpoint of each dual-wheel group.

## Motion and security

The movement detector is independent of security arming. It continues reporting
movement diagnostics when security is disarmed or GPS state is unknown/moving.

Security alerts are permitted only when:
- The security system is armed.
- `sensor.van_state` is classified as parked.
- The motion detector has completed its baseline calibration.
- A new movement rising edge is detected and the cooldown has elapsed.

The app suppresses alerts when the van is moving or the GPS state is unknown/unavailable.
The security trigger count increases only when an accepted security alert is generated.

The lifetime count persists until the user presses **Reset Van Security Total Triggers**.
The since-armed count resets only on a real transition from disarmed to armed. Disarming
does not reset either count.

The app creates a persistent Home Assistant notification. Mobile push notifications are
not built into the app; users can add their own Home Assistant automation if desired.

## Recovery and availability

The app retries sensor reads and reinitialises the I²C connection after an I²C failure.
While the sensor is unavailable, its MQTT availability topic is set to offline. It is
set online again after successful reconfiguration and a successful sample.

The Home Assistant App watchdog is not configured in this release. The internal retry
loop handles transient sensor communication failures.
