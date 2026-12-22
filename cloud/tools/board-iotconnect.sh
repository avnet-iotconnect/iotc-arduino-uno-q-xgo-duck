#!/bin/bash
# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.
#
# Runs on the UNO Q, sent over SSH by setup-iotconnect.sh / setup-iotconnect.ps1 on the PC.
# The files go in the installed App's data/iotconnect/ folder, which the App reads while running.
#
#   board-iotconnect.sh cert <unique-id> [app-dir]   create the device key and certificate, and print the certificate
#   board-iotconnect.sh config <file> [app-dir]      install iotcDeviceConfig.json and wait for the connection
#   board-iotconnect.sh status [app-dir]             print the App's /IOTCONNECT status

set -e

STATUS_URL="http://127.0.0.1:9527/api/cloud/status"

# The App is either a release under /var/lib/arduino-app-cli/releases or an App Lab import under ~/ArduinoApps.
find_app_dir() {
    if [ -n "$1" ]; then
        [ -f "$1/python/cloud_process.py" ] || { echo "$1 is not an XGO-Duck App with /IOTCONNECT support." >&2; exit 1; }
        echo "$1"
        return
    fi
    local candidates=() dir
    for dir in /var/lib/arduino-app-cli/releases/* "$HOME"/ArduinoApps/*; do
        [ -f "$dir/python/cloud_process.py" ] && candidates+=("$dir")
    done
    if [ ${#candidates[@]} -eq 0 ]; then
        echo "No XGO-Duck App with /IOTCONNECT support is installed. Install or update the App first." >&2
        exit 1
    fi
    if [ ${#candidates[@]} -gt 1 ]; then
        local default
        default=$(arduino-app-cli properties get default 2>/dev/null || true)
        for dir in "${candidates[@]}"; do
            if [ -n "$default" ] && [[ "$default" == *"$(basename "$dir")"* ]]; then
                echo "$dir"
                return
            fi
        done
        echo "Several XGO-Duck Apps are installed. Pass the App folder with --app-dir:" >&2
        printf '  %s\n' "${candidates[@]}" >&2
        exit 1
    fi
    echo "${candidates[0]}"
}

make_cert() {
    local duid="$1" dir
    dir="$(find_app_dir "$2")/data/iotconnect"
    mkdir -p "$dir"
    chmod 700 "$dir"
    cd "$dir"
    if [ -f device-cert.pem ] && [ -f device-pkey.pem ] &&
        openssl x509 -in device-cert.pem -noout -subject | grep -q "CN *= *$duid\$"; then
        echo "Using the existing certificate for $duid in $dir."
    else
        openssl ecparam -name prime256v1 -genkey -noout -out device-pkey.pem
        chmod 600 device-pkey.pem
        openssl req -new -x509 -days 36500 -key device-pkey.pem -subj "/CN=$duid" -out device-cert.pem
        rm -f iotcDeviceConfig.json
        echo "Created a new certificate for $duid in $dir."
    fi
    echo
    cat device-cert.pem
}

install_config() {
    local file="$1" dir uid cn
    dir="$(find_app_dir "$2")/data/iotconnect"
    if [ ! -f "$dir/device-cert.pem" ]; then
        rm -f "$file"
        echo "No device certificate on the board. Run the cert step first." >&2
        exit 1
    fi
    if ! uid=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["uid"])' "$file" 2>/dev/null); then
        rm -f "$file"
        echo "The file isn't an /IOTCONNECT device configuration. Download it from the device page again." >&2
        exit 1
    fi
    cn=$(openssl x509 -in "$dir/device-cert.pem" -noout -subject | sed 's/.*CN *= *//')
    if [ "$uid" != "$cn" ]; then
        rm -f "$file"
        echo "The configuration is for device $uid, but the board's certificate is for $cn." >&2
        exit 1
    fi
    install -m 600 "$file" "$dir/iotcDeviceConfig.json"
    rm -f "$file"
    echo "Installed the configuration for $uid. Waiting for the App to connect..."
    for _ in $(seq 30); do
        # Connected as THIS device: a duck onboarded again stays connected under its old Unique ID until the App
        # picks up the new files, and that old connection mustn't count.
        if curl -fsS --max-time 2 "$STATUS_URL" 2>/dev/null | python3 -c \
            'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("connected") and d.get("duid") == sys.argv[1] else 1)' \
            "$uid" 2>/dev/null; then
            echo "/IOTCONNECT connected."
            return
        fi
        sleep 2
    done
    echo "Not connected yet. Check that the App is running, then run the status step." >&2
    show_status
}

show_status() {
    curl -fsS --max-time 3 "$STATUS_URL" || echo "The App isn't answering on port 9527. Check that it is running." >&2
    echo
}

case "$1" in
    cert)
        if ! [[ "$2" =~ ^[A-Za-z0-9-]+$ ]]; then
            echo "The Unique ID can only contain letters, numbers and hyphens." >&2
            exit 1
        fi
        make_cert "$2" "$3"
        ;;
    config)
        install_config "$2" "$3"
        ;;
    status)
        find_app_dir "$2" >/dev/null
        show_status
        ;;
    *)
        echo "usage: board-iotconnect.sh cert <unique-id> [app-dir] | config <file> [app-dir] | status [app-dir]" >&2
        exit 1
        ;;
esac
