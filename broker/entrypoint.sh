#!/bin/sh
# The station credentials arrive as Docker secrets owned by the host user; Mosquitto wants its psk_file and
# password_file owned by mosquitto and not readable by others. Copy them, then start as usual.
set -e
mkdir -p /mosquitto/secrets
for f in mqtt_station_psk mqtt_station_passwords mqtt_client_crl; do
    if [ -f "/run/secrets/$f" ]; then
        cp "/run/secrets/$f" "/mosquitto/secrets/$f"
        chmod 0600 "/mosquitto/secrets/$f"          # before the chown: root keeps no FOWNER (O6)
        chown mosquitto:mosquitto "/mosquitto/secrets/$f"
    fi
done
chown mosquitto:mosquitto /mosquitto/secrets       # last: root has no DAC_OVERRIDE to enter it after (O6)
exec /docker-entrypoint.sh "$@"
