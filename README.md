# HA Van Level and Motion

Home Assistant App repository for a Raspberry Pi based campervan levelling and movement
sensor using the ST LSM6DS3.

This repository contains the **HA Van Level and Motion** app. The three companion
Lovelace dashboard cards are maintained in separate HACS repositories:

- [HA Van Security Card](https://github.com/RaoulSargent/ha-van-security-card)
- [HA Van Level & Ramp Helper](https://github.com/RaoulSargent/ha-van-level-card)
- [HA Van Tilt Card](https://github.com/RaoulSargent/ha-van-tilt-card)

## Install the app

1. In Home Assistant, open **Settings → Apps → Install app**.
2. Open the repository menu and add:
   `https://github.com/RaoulSargent/ha-van-level-and-motion`
3. Wait for the repository to load and for the GHCR image to be published.
4. Install **HA Van Level and Motion**.
5. Start it and verify that the app detects the LSM6DS3 and connects to MQTT.

## Requirements

- Home Assistant OS on a 64-bit Raspberry Pi (`aarch64`).
- ST LSM6DS3 connected to I²C bus 1 at address `0x6A`.
- I²C enabled on the host and `/dev/i2c-1` available.
- Mosquitto Broker or another Supervisor-provided MQTT service.
- `sensor.van_state` in Home Assistant for parked/moving security gating.

The app requests access to the Home Assistant Core API and Supervisor MQTT service.
It does not contain MQTT credentials or a GPS receiver driver.

## Repository contents

- `ha_van_level_and_motion/` — app definition, Dockerfile, Python source and docs.
- `.github/workflows/` — GitHub Actions workflow to build and publish the ARM64 image to GHCR.
- `repository.yaml` — Home Assistant app repository metadata.

## Building and publishing

The app image is built by GitHub Actions using the official Home Assistant builder actions.
A push to `main` builds and publishes the version specified in
`ha_van_level_and_motion/config.yaml` and the `latest` tag.

Before a release:
1. Update the app version in `ha_van_level_and_motion/config.yaml`.
2. Update `ha_van_level_and_motion/CHANGELOG.md`.
3. Commit and push to `main`.
4. Check the GitHub Actions run.
5. Ensure the GHCR package is public so Home Assistant can pull it without credentials.

The image tag must match the `version` in `config.yaml`.

## Important migration note

The old development app used slug `bmi160_test`. This repository uses the new slug
`ha_van_level_and_motion`. Home Assistant treats these as different app installations,
so the old app's `/data` volume is not automatically transferred. The existing Pi 3B
development app should be left untouched. On the production Pi 4, perform a fresh install
and complete Level Reset only after the sensor is fitted and the van is genuinely level.

## Licence

No open-source licence has been selected yet. Before inviting community contributions
or advertising reuse, choose a licence and add the corresponding `LICENSE` file.
