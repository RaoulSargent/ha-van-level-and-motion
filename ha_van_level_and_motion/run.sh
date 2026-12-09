
#!/bin/sh

set -eu

echo "=================================="
echo " HA Van Level and Motion"
echo " Starting MQTT sensor"
echo "=================================="

TOKEN_FILE="/run/s6/container_environment/SUPERVISOR_TOKEN"

if [ ! -s "$TOKEN_FILE" ]; then
    echo "ERROR: Supervisor token file is missing or empty."
    exit 1
fi

SUPERVISOR_TOKEN="$(cat "$TOKEN_FILE")"
export SUPERVISOR_TOKEN

echo "Supervisor token file found."
echo "Requesting MQTT connection details..."

if ! SERVICE_JSON=$(curl --silent --show-error --fail \
    --header "Authorization: Bearer ${SUPERVISOR_TOKEN}" \
    http://supervisor/services/mqtt); then
    echo "ERROR: Could not retrieve MQTT service details."
    exit 1
fi

if ! printf '%s' "$SERVICE_JSON" | jq -e '.data.host' >/dev/null; then
    echo "ERROR: Supervisor did not return a valid MQTT service."
    exit 1
fi

MQTT_HOST=$(printf '%s' "$SERVICE_JSON" | jq -er '.data.host')
MQTT_PORT=$(printf '%s' "$SERVICE_JSON" | jq -er '.data.port | tostring')
MQTT_USER=$(printf '%s' "$SERVICE_JSON" | jq -r '.data.username // ""')
MQTT_PASSWORD=$(printf '%s' "$SERVICE_JSON" | jq -r '.data.password // ""')
MQTT_SSL=$(printf '%s' "$SERVICE_JSON" | jq -r '(.data.ssl // false) | tostring')

export MQTT_HOST MQTT_PORT MQTT_USER MQTT_PASSWORD MQTT_SSL

echo "MQTT service details retrieved."
echo "Broker: ${MQTT_HOST}:${MQTT_PORT}"
echo "Starting sensor application..."

exec python3 /app/ha_van.py
