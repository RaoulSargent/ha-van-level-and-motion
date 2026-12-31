"""LSM6DS3 hardware driver and diagnostic."""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass

from smbus2 import SMBus, i2c_msg


ADDRESS = 0x6A
WHO_AM_I = 0x0F
EXPECTED_ID = 0x69

CTRL1_XL = 0x10
CTRL2_G = 0x11
CTRL3_C = 0x12
OUTX_L_G = 0x22

ACCEL_G_PER_LSB = 0.000061
GYRO_DPS_PER_LSB = 0.00875
STANDARD_GRAVITY = 9.80665


class LSM6DS3Error(RuntimeError):
    """Raised when the expected sensor cannot be used."""


@dataclass(frozen=True)
class SensorSample:
    accel_raw: tuple[int, int, int]
    gyro_raw: tuple[int, int, int]
    accel_g: tuple[float, float, float]
    accel_m_s2: tuple[float, float, float]
    gyro_dps: tuple[float, float, float]
    read_started_at: float | None = None


def signed_16(low: int, high: int) -> int:
    """Convert two little-endian bytes into a signed 16-bit value."""
    value = (high << 8) | low
    return value - 65536 if value & 0x8000 else value


class LSM6DS3:
    """Low-level LSM6DS3 I2C driver."""

    def __init__(self, bus_number: int = 1, address: int = ADDRESS):
        self.bus_number = bus_number
        self.address = address
        self.bus = SMBus(bus_number)

    def close(self) -> None:
        """Close the current I2C file descriptor, if it is open."""
        bus = getattr(self, "bus", None)
        if bus is not None:
            try:
                bus.close()
            except OSError:
                # A failed I2C transaction can leave close() reporting an
                # error too. We still want shutdown/recovery to continue.
                pass
            self.bus = None

    def reconnect(self) -> None:
        """Reopen the I2C bus after a transient bus or wiring failure."""
        self.close()
        time.sleep(0.1)
        self.bus = SMBus(self.bus_number)

    def __enter__(self) -> LSM6DS3:
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    def read_register(self, register: int) -> int:
        if self.bus is None:
            raise OSError("I2C bus is closed")
        return self.bus.read_byte_data(self.address, register)

    def write_register(self, register: int, value: int) -> None:
        if self.bus is None:
            raise OSError("I2C bus is closed")
        self.bus.write_byte_data(self.address, register, value)

    def read_block(self, register: int, length: int) -> list[int]:
        """Read consecutive registers in one I2C transaction."""
        if self.bus is None:
            raise OSError("I2C bus is closed")

        write_message = i2c_msg.write(self.address, [register])
        read_message = i2c_msg.read(self.address, length)
        self.bus.i2c_rdwr(write_message, read_message)

        data = list(read_message)
        if len(data) != length:
            raise OSError(
                f"Expected {length} bytes from register "
                f"0x{register:02X}, received {len(data)}"
            )

        return data

    def configure(self) -> None:
        """Check the chip and configure both measurement units."""
        chip_id = self.read_register(WHO_AM_I)

        if chip_id != EXPECTED_ID:
            raise LSM6DS3Error(
                f"Unexpected WHO_AM_I value: 0x{chip_id:02X}"
            )

        # Enable block-data-update and register auto-increment.
        self.write_register(CTRL3_C, 0x44)

        # Accelerometer: 104 Hz, +/- 2g.
        self.write_register(CTRL1_XL, 0x40)

        # Gyroscope: 104 Hz, +/- 245 degrees/second.
        self.write_register(CTRL2_G, 0x40)

        # Verify the configuration was accepted.
        if self.read_register(CTRL1_XL) != 0x40:
            raise LSM6DS3Error("Accelerometer configuration failed")

        if self.read_register(CTRL2_G) != 0x40:
            raise LSM6DS3Error("Gyroscope configuration failed")

        time.sleep(0.5)

    def read_sample(self) -> SensorSample:
        # Gyroscope registers 0x22-0x27 are followed by
        # accelerometer registers 0x28-0x2D.
        read_started_at = time.time()
        data = self.read_block(OUTX_L_G, 12)

        gyro_raw = tuple(
            signed_16(data[i], data[i + 1])
            for i in (0, 2, 4)
        )

        accel_raw = tuple(
            signed_16(data[i], data[i + 1])
            for i in (6, 8, 10)
        )

        accel_g = tuple(
            value * ACCEL_G_PER_LSB for value in accel_raw
        )

        accel_m_s2 = tuple(
            value * STANDARD_GRAVITY for value in accel_g
        )

        gyro_dps = tuple(
            value * GYRO_DPS_PER_LSB for value in gyro_raw
        )

        return SensorSample(
            read_started_at=read_started_at,
            accel_raw=accel_raw,
            gyro_raw=gyro_raw,
            accel_g=accel_g,
            accel_m_s2=accel_m_s2,
            gyro_dps=gyro_dps,
        )


def print_sample(number: int, sample: SensorSample) -> None:
    ax, ay, az = sample.accel_raw
    gx, gy, gz = sample.gyro_raw

    print(f"Sample {number}")
    print(f"  ACC raw: X={ax:6d} Y={ay:6d} Z={az:6d}")

    ax, ay, az = sample.accel_g
    print(
        f"  ACC g:   X={ax:+.4f} Y={ay:+.4f} Z={az:+.4f}"
    )

    ax, ay, az = sample.accel_m_s2
    print(
        f"  ACC m/s2: X={ax:+.3f} Y={ay:+.3f} Z={az:+.3f}"
    )

    print(f"  GYR raw: X={gx:6d} Y={gy:6d} Z={gz:6d}")

    gx, gy, gz = sample.gyro_dps
    print(
        f"  GYR deg/s: X={gx:+.3f} Y={gy:+.3f} Z={gz:+.3f}"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bus", type=int, default=1)
    parser.add_argument("--address", type=lambda x: int(x, 0), default=ADDRESS)
    parser.add_argument("--samples", type=int, default=10)
    parser.add_argument("--interval", type=float, default=0.25)
    args = parser.parse_args()

    if args.samples < 1 or args.interval < 0:
        parser.error("samples must be positive and interval cannot be negative")

    try:
        with LSM6DS3(args.bus, args.address) as sensor:
            sensor.configure()

            print("LSM6DS3 detected and configured.")
            print("Collecting sensor readings...")
            print()

            for number in range(1, args.samples + 1):
                sample = sensor.read_sample()
                print_sample(number, sample)
                time.sleep(args.interval)

            print()
            print("Sensor driver test complete.")

    except (OSError, LSM6DS3Error) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
