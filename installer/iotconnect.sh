#!/bin/bash
# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
#
# Connects this XGO-Duck to /IOTCONNECT. Run on the board, after install.sh:
#
#   bash iotconnect.sh cert MYUNIQUEID   create the device certificate and print it
#   bash iotconnect.sh config [FILE]     install iotcDeviceConfig.json, from FILE or pasted
#   bash iotconnect.sh status            print the connection status
set -euo pipefail

bundle="$(cd -- "$(dirname -- "$0")" && pwd -P)"
ards=("$bundle"/*.ard)
app="/var/lib/arduino-app-cli/releases/$(basename "${ards[0]}" .ard)"
board="$bundle/board-iotconnect.sh"

usage() {
    sed -n '7,9p' "$0" | sed 's/^# *//' >&2
    exit 1
}

case "${1:-}" in
    cert)
        [ $# -eq 2 ] || usage
        bash "$board" cert "$2" "$app"
        ;;
    config)
        # board-iotconnect.sh deletes the file it is given, so pass it a copy.
        copy=$(mktemp)
        trap 'rm -f "$copy"' EXIT
        if [ $# -eq 2 ]; then
            cat -- "$2" > "$copy"
        else
            echo 'Paste the contents of iotcDeviceConfig.json, then press Enter and Ctrl+D.' >&2
            cat > "$copy"
        fi
        bash "$board" config "$copy" "$app"
        ;;
    status)
        bash "$board" status "$app"
        ;;
    *)
        usage
        ;;
esac
