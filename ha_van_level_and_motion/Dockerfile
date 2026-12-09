FROM ghcr.io/home-assistant/base-python:3.14-alpine3.24

RUN python3 -m pip install --no-cache-dir --break-system-packages \
    smbus2 \
    paho-mqtt==2.1.0

WORKDIR /app

COPY lsm6ds3.py /app/lsm6ds3.py
COPY level_calibration.py /app/level_calibration.py
COPY motion_detection.py /app/motion_detection.py
COPY homeassistant_state.py /app/homeassistant_state.py
COPY van_security.py /app/van_security.py
COPY vehicle_settings.py /app/vehicle_settings.py
COPY mqtt_publisher.py /app/mqtt_publisher.py
COPY ha_van.py /app/ha_van.py
COPY run.sh /run.sh

RUN chmod a+x /run.sh

CMD ["/run.sh"]
