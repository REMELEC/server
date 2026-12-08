#!/usr/bin/env bash
set -euo pipefail

broker_host="${1:-mqtt.localhost}"
secret_dir="secrets/mqtt"

if ! command -v openssl >/dev/null 2>&1; then
    printf '%s\n' "OpenSSL es necesario para generar certificados de desarrollo." >&2
    exit 1
fi

if [[ -e "$secret_dir/broker.key" || -e "$secret_dir/client-ca.key" || -e secrets/adapter_token.txt ]]; then
    printf '%s\n' "Ya existe material de desarrollo; no se sobrescribira." >&2
    exit 1
fi

mkdir -p "$secret_dir"
umask 077

openssl req -x509 -newkey rsa:3072 -nodes -days 3650 \
    -keyout "$secret_dir/server-ca.key" \
    -out "$secret_dir/server-ca.crt" \
    -subj "/CN=REMELEC Development MQTT Server CA" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign"

openssl req -x509 -newkey rsa:3072 -nodes -days 3650 \
    -keyout "$secret_dir/client-ca.key" \
    -out "$secret_dir/client-ca.crt" \
    -subj "/CN=REMELEC Development MQTT Client CA" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign"

openssl req -new -newkey rsa:2048 -nodes \
    -keyout "$secret_dir/broker.key" \
    -out "$secret_dir/broker.csr" \
    -subj "/CN=$broker_host"
openssl x509 -req -in "$secret_dir/broker.csr" \
    -CA "$secret_dir/server-ca.crt" -CAkey "$secret_dir/server-ca.key" \
    -CAcreateserial -days 365 -sha256 -out "$secret_dir/broker.crt" \
    -extfile <(printf 'basicConstraints=CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:mqtt-broker,DNS:%s\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n' "$broker_host")

issue_client_certificate() {
    local name="$1"
    openssl req -new -newkey rsa:2048 -nodes \
        -keyout "$secret_dir/$name.key" \
        -out "$secret_dir/$name.csr" \
        -subj "/CN=$name"
    openssl x509 -req -in "$secret_dir/$name.csr" \
        -CA "$secret_dir/client-ca.crt" -CAkey "$secret_dir/client-ca.key" \
        -CAcreateserial -days 365 -sha256 -out "$secret_dir/$name.crt" \
        -extfile <(printf 'basicConstraints=CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=clientAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n')
    rm "$secret_dir/$name.csr"
}

issue_client_certificate remelec-adapter
issue_client_certificate station-001
# B2: the (empty) revocation list of the client CA, then the station keys and broker credentials
python3 scripts/provision_station.py --credentials
openssl rand -hex 32 > secrets/adapter_token.txt
openssl rand -hex 32 > secrets/adapter_admin_token.txt
# The stations come from the experiments: scripts/sync-labs.sh --hardware writes adapter/stations.d/<experiment>.json

chmod 600 secrets/adapter_token.txt secrets/adapter_admin_token.txt "$secret_dir"/*.key
chmod 644 "$secret_dir"/*.crt
rm -f "$secret_dir"/*.csr "$secret_dir"/*.srl

printf '%s\n' "Certificados de DESARROLLO generados en $secret_dir" \
    "El certificado de station-001 es solo para una placa de prueba." \
    "No reutilices estas CA ni claves en produccion."