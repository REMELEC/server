#!/bin/sh
set -eu

LDE_DIR="${LABDISCOVERYENGINE_DIRECTORY:-/data/deployment}"
CONFIG_SOURCE="${LDE_CONFIG_SOURCE:-/opt/remelec/lde-config}"
mkdir -p "$(dirname "$LDE_DIR")"

sync_configuration() {
    for file in configuration.yml laboratories.yml resources.yml; do
        if [ -f "$CONFIG_SOURCE/$file" ]; then
            cp "$CONFIG_SOURCE/$file" "$LDE_DIR/$file"
        fi
    done
}

case "${1:-web}" in
    init)
        if [ ! -f "$LDE_DIR/configuration.yml" ]; then
            lde deployments create -d "$LDE_DIR"
        fi

        sync_configuration
        if [ -f "$CONFIG_SOURCE/credentials.yml" ]; then
            cp "$CONFIG_SOURCE/credentials.yml" "$LDE_DIR/credentials.yml"
        fi

        cd "$LDE_DIR"
        if [ -z "${LDE_ADMIN_PASSWORD:-}" ]; then
            printf '%s\n' "LDE_ADMIN_PASSWORD must be set for initialization." >&2
            exit 1
        fi
        printf '%s\n' "$LDE_ADMIN_PASSWORD" | lde credentials administrators change-password --login admin
        unset LDE_ADMIN_PASSWORD

        lde deployments db upgrade
        ;;
    web)
        sync_configuration
        cd /opt/remelec
        unset SCRIPT_NAME
        exec gunicorn --workers 2 --keep-alive 75 --bind 0.0.0.0:8080 wsgi:application
        ;;
    worker)
        sync_configuration
        cd "$LDE_DIR"
        exec lde worker run
        ;;
    *)
        exec "$@"
        ;;
esac