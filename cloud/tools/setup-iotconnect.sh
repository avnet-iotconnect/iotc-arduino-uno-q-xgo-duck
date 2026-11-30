#!/bin/bash
# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.
#
# Connects an XGO Duck to /IOTCONNECT over SSH, from Linux or macOS. See docs/iotconnect.md.
#
#   setup-iotconnect.sh cert --duid MYUNIQUEID [--board HOST] [--user USER] [--app-dir DIR]
#   setup-iotconnect.sh install --config iotcDeviceConfig.json [--board HOST] [--user USER] [--app-dir DIR]
#   setup-iotconnect.sh status [--board HOST] [--user USER] [--app-dir DIR]

set -e

BOARD_SCRIPT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/board-iotconnect.sh"
BOARD="arduino.local"
BOARD_USER="arduino"
DUID=""
CONFIG=""
APP_DIR=""

usage() {
    sed -n '8,10p' "${BASH_SOURCE[0]}" | sed 's/^# //' >&2
    exit 1
}

STEP="$1"
[ -n "$STEP" ] || usage
shift
while [ $# -gt 0 ]; do
    case "$1" in
        --board) BOARD="$2"; shift 2 ;;
        --user) BOARD_USER="$2"; shift 2 ;;
        --duid) DUID="$2"; shift 2 ;;
        --config) CONFIG="$2"; shift 2 ;;
        --app-dir) APP_DIR="$2"; shift 2 ;;
        *) usage ;;
    esac
done

TARGET="$BOARD_USER@$BOARD"
SSH_OPTS=(-o StrictHostKeyChecking=accept-new)
if [ -n "$APP_DIR" ] && ! [[ "$APP_DIR" =~ ^[A-Za-z0-9/._-]+$ ]]; then
    echo "The App folder can only contain letters, numbers and / . _ -" >&2
    exit 1
fi

case "$STEP" in
    cert)
        [ -n "$DUID" ] || usage
        if ! [[ "$DUID" =~ ^[A-Za-z0-9-]+$ ]]; then
            echo "The Unique ID can only contain letters, numbers and hyphens." >&2
            exit 1
        fi
        echo "Connecting to $TARGET. Enter the board's password if asked."
        ssh "${SSH_OPTS[@]}" "$TARGET" "bash -s -- cert '$DUID' '$APP_DIR'" < "$BOARD_SCRIPT"
        ;;
    install)
        [ -n "$CONFIG" ] || usage
        if [ ! -f "$CONFIG" ]; then
            echo "Can't find $CONFIG" >&2
            exit 1
        fi
        echo "Copying $CONFIG to $TARGET. Enter the board's password if asked."
        scp "${SSH_OPTS[@]}" -q "$CONFIG" "$TARGET:/tmp/xgoduck-iotcDeviceConfig.json"
        echo "Installing. Enter the board's password again if asked."
        ssh "${SSH_OPTS[@]}" "$TARGET" "bash -s -- config /tmp/xgoduck-iotcDeviceConfig.json '$APP_DIR'" < "$BOARD_SCRIPT"
        ;;
    status)
        ssh "${SSH_OPTS[@]}" "$TARGET" "bash -s -- status '$APP_DIR'" < "$BOARD_SCRIPT"
        ;;
    *)
        usage
        ;;
esac
