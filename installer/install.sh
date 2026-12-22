#!/bin/bash
# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
#
# Installs XGO-Duck with /IOTCONNECT on an Arduino UNO Q, or upgrades an existing XGO-Duck App.
# Based on Luwu Dynamics' XGO-Duck 0.3.6 offline installer. Run on the board as arduino:
#
#   bash install.sh [--yes] [--from OLD_APP_DIR | --fresh]
#
#   --yes    don't ask before stopping running Apps
#   --from   copy calibration and settings from this App folder instead of the detected one
#   --fresh  don't copy calibration or settings
set -euo pipefail

bundle="$(cd -- "$(dirname -- "$0")" && pwd -P)"
releases=/var/lib/arduino-app-cli/releases
yes=0
fresh=0
from=""

die() {
    echo "ERROR: $*" >&2
    exit 1
}

while [ $# -gt 0 ]; do
    case "$1" in
        --yes) yes=1; shift ;;
        --fresh) fresh=1; shift ;;
        --from) [ $# -ge 2 ] || die "--from needs an App folder."; from="$2"; shift 2 ;;
        *) sed -n '5,11p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 1 ;;
    esac
done

if [ "$(id -un)" != arduino ] || [ "$(id -u)" != 1000 ] || [ "$(uname -m)" != aarch64 ]; then
    die 'Run this on the Arduino UNO Q as the arduino user, without sudo.'
fi
. /etc/os-release
[ "$ID" = debian ] && [ "$VERSION_ID" = 13 ] || die 'The UNO Q needs its official Debian 13 image.'
if [ -n "$from" ]; then
    [ "$fresh" = 0 ] || die 'Use --from or --fresh, not both.'
    from="$(realpath -e -- "$from")" || die 'The --from folder was not found.'
    [ -d "$from/data" ] || die "$from has no data folder."
fi

echo '[1/6] Checking the download'
(cd "$bundle" && sha256sum -c --quiet SHA256SUMS) || die 'The download is damaged. Download the ZIP again.'
ards=("$bundle"/*.ard)
[ ${#ards[@]} -eq 1 ] && [ -f "${ards[0]}" ] || die 'Extract the ZIP into an empty folder and try again.'
release="${ards[0]}"
name="$(basename "$release" .ard)"
app_root="$releases/$name"
receipt="$app_root/.xgoduck-full-install.sha256"
release_sha=$(sha256sum "$release" | cut -d ' ' -f 1)

image=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["image"])' "$bundle/image.json")
image_id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["image_id"])' "$bundle/image.json")
image_installed() {
    [ "$(docker image inspect --format '{{.Id}} {{.Os}}/{{.Architecture}}' "$image" 2>/dev/null || true)" = "$image_id linux/arm64" ]
}
need_mb=950
image_installed || need_mb=2050
for place in /var/lib /home/arduino; do
    free_mb=$(df --output=avail -BM "$place" | tail -1 | tr -dc 0-9)
    [ "$free_mb" -ge "$need_mb" ] || die "$place has $free_mb MB free. The installer needs $need_mb MB."
done

running_apps() {
    docker ps --filter label=cc.arduino.app.main=true --format '{{.Label "cc.arduino.app.path"}}'
}
stop_apps() {
    local app
    while read -r app; do
        [ -n "$app" ] || continue
        echo "Stopping $app"
        # App CLI may read stdin, which here is the list of Apps.
        arduino-app-cli app stop "$app" < /dev/null
    done < <(running_apps)
    [ -z "$(running_apps)" ] || die 'An Arduino App is still running. Stop it in App Lab and try again.'
}
echo '[2/6] Stopping running Apps'
if [ -n "$(running_apps)" ] && [ "$yes" = 0 ]; then
    running_apps
    echo 'These Apps must stop. If Duck is powered, hold it up: it may go limp.'
    [ -t 0 ] || die 'Run again with --yes to allow this.'
    read -r -p 'Press Enter when ready, or Ctrl+C to cancel. '
fi
stop_apps

echo '[3/6] Installing system packages (enter the board password if asked)'
sudo -v
# The whole install takes longer than one sudo login lasts.
while sleep 60; do sudo -n -v 2>/dev/null || exit; done > /dev/null 2>&1 &
keepalive=$!
apt_state=$(mktemp -d /var/tmp/xgoduck-apt.XXXXXX)
cleanup() {
    kill "$keepalive" 2>/dev/null || true
    sudo -n rm -rf -- "$apt_state" || true
}
trap cleanup EXIT
chmod 0755 "$apt_state"
mkdir -p "$apt_state/lists" "$apt_state/archives" "$apt_state/repo"
install -m 0644 "$bundle/debs/Packages" "$bundle/debs/"*.deb "$apt_state/repo/"
printf 'deb [trusted=yes] file://%s ./\n' "$apt_state/repo" > "$apt_state/bundle.list"
cat > "$apt_state/apt.conf" <<APT
Dir::Etc::sourcelist "$apt_state/bundle.list";
Dir::Etc::sourceparts "-";
Dir::State::lists "$apt_state/lists";
Dir::Cache::archives "$apt_state/archives";
Dir::Cache::pkgcache "$apt_state/pkgcache.bin";
Dir::Cache::srcpkgcache "$apt_state/srcpkgcache.bin";
Acquire::Languages "none";
Acquire::Retries "0";
Dpkg::Use-Pty "0";
APT
apt_env=("APT_CONFIG=$apt_state/apt.conf" DEBIAN_FRONTEND=noninteractive)
sudo -n env "${apt_env[@]}" apt-get update
required_cli=()
for package in arduino-app-cli=0.14.1 arduino-router=0.11.0 arduino-cli=1.5.1; do
    current=$(dpkg-query -W -f='${Version}' "${package%=*}" 2>/dev/null || true)
    if [ -z "$current" ] || dpkg --compare-versions "$current" lt "${package#*=}"; then
        required_cli+=("${package%=*}")
    fi
done
if (("${#required_cli[@]}")); then
    sudo -n env "${apt_env[@]}" apt-get -y --no-remove install "${required_cli[@]}"
fi
cli_version=$(dpkg-query -W -f='${Version}' arduino-app-cli)
if ! arduino-app-cli version | grep -Fxq "daemon version: $cli_version"; then
    sudo -n systemctl restart arduino-app-cli.service
    required_cli+=(restarted)
fi
arduino-app-cli app install --help | grep -Fq -- '--no-prepare' || die 'Arduino App CLI 0.14.1 or newer is required.'
if (("${#required_cli[@]}")); then
    # A restarted daemon starts the default App.
    sleep 15
    stop_apps
fi

echo '[4/6] Installing XGO-Duck'
if image_installed; then
    echo "Reusing $image."
else
    echo 'Loading the runtime image. This takes a few minutes.'
    docker load --input "$bundle/runner.tar"
    image_installed || die 'The runtime image did not load.'
fi

# Prints the App folder whose calibration and settings to keep, or nothing.
# Fails rather than guess: another Duck's servo centers are unsafe.
find_old_app() {
    local default dir found=()
    default=$(arduino-app-cli properties get default --format json |
        python3 -c 'import json,sys; print(((json.load(sys.stdin) or {}).get("app") or {}).get("FullPath") or "")')
    if [ -n "$default" ] && [ -f "$default/python/motion_access.py" ] && [ -d "$default/data" ]; then
        echo "$default"
        return
    fi
    for dir in "$releases"/* /home/arduino/ArduinoApps/*; do
        if [ "$dir" != "$app_root" ] && [ -f "$dir/python/motion_access.py" ] && [ -d "$dir/data" ]; then
            found+=("$dir")
        fi
    done
    if [ ${#found[@]} -gt 1 ]; then
        echo 'Several XGO-Duck Apps are installed, and none is the default:' >&2
        printf '  %s\n' "${found[@]}" >&2
        echo 'Run again with --from and the App whose calibration to keep, or with --fresh.' >&2
        return 1
    fi
    if [ ${#found[@]} -eq 1 ]; then
        echo "${found[0]}"
    fi
}

if [ -f "$receipt" ] && [ "$(cat "$receipt")" = "$release_sha" ]; then
    echo "$name is already installed. Keeping its settings and repairing the setup."
else
    old="$from"
    if [ -z "$old" ] && [ "$fresh" = 0 ]; then
        old=$(find_old_app)
    fi
    if [ -e "$app_root" ]; then
        # An interrupted install, or another build of this version.
        mkdir -p /home/arduino/xgoduck-backup
        backup="/home/arduino/xgoduck-backup/$name-$(date +%Y%m%d-%H%M%S)"
        sudo -n systemctl stop xgoduck-ai-hardware.service 2>/dev/null || true
        sudo -n mv -- "$app_root" "$backup"
        echo "Moved the existing $name to $backup."
        [ "$old" != "$app_root" ] || old="$backup"
    fi
    arduino-app-cli --format json app install --yes --no-prepare "$release"
    test -s "$app_root/.cache/sketch.fw" || die "App CLI did not install $name in $app_root."
    if [ -n "$old" ]; then
        echo "Copying calibration and settings from $old."
        sudo -n systemctl stop xgoduck-ai-hardware.service 2>/dev/null || true
        install -d -m 0755 "$app_root/data"
        # Sockets and the native tools belong to the old install. tar skips sockets.
        sudo -n tar -C "$old/data" --exclude=./native --exclude=./native.new -cf - . |
            sudo -n tar -C "$app_root/data" -xpf -
    else
        echo 'No earlier XGO-Duck settings to copy.'
    fi
    printf '%s\n' "$release_sha" > "$receipt"
fi

python3 - "$bundle" "$app_root" <<'PY'
import importlib.util
from pathlib import Path
import sys

bundle, app = map(Path, sys.argv[1:])
tools = bundle / 'upload-tools'
spec = importlib.util.spec_from_file_location('firmware_tools', tools / 'firmware-tools.py')
installer = importlib.util.module_from_spec(spec)
sys.dont_write_bytecode = True
spec.loader.exec_module(installer)
installer.ensure(app / '.cache/sketch.fw', None, lambda *args, **kwargs: None, lambda: None, local_tools=tools)
PY

echo '[5/6] Setting up hardware support and autostart'
stop_apps
sudo -n env "${apt_env[@]}" bash "$app_root/tools/install-ai-support.sh"
sudo -n bash "$app_root/tools/router-2m.sh"

echo '[6/6] Starting XGO-Duck'
arduino-app-cli app start --no-prepare "$app_root"
up=0
for _ in $(seq 60); do
    if curl -fsS --max-time 2 http://127.0.0.1:9527/api/cloud/status >/dev/null 2>&1; then
        up=1
        break
    fi
    sleep 3
done
[ "$up" = 1 ] || die "XGO-Duck is installed but not answering on port 9527. See: arduino-app-cli app logs $app_root"

# A fixed path to this kit's iotconnect.sh, so the commands in the docs and the /IOTCONNECT Interface work
# whatever the version: ~/xgoduck-iotconnect -> the folder this ZIP was extracted to.
link=/home/arduino/xgoduck-iotconnect
kit="$bundle"
if [ -L "$link" ] || [ ! -e "$link" ]; then
    ln -sfn -- "$bundle" "$link"
    kit='~/xgoduck-iotconnect'
else
    echo "WARNING: $link exists and isn't a link, so it wasn't pointed at this kit." >&2
fi

ip=$(ip -4 -o addr show wlan0 2>/dev/null | awk '{sub("/.*", "", $4); print $4; exit}' || true)
echo
echo 'XGO-Duck with /IOTCONNECT is installed and running. It starts by itself at power-on.'
echo "  Control page:    http://${ip:-<board-ip>}:9527/"
echo "  Cockpit:         http://${ip:-<board-ip>}/"
echo "  /IOTCONNECT:     https://avnet-iotconnect.github.io/iotc-arduino-uno-q-xgo-duck/"
echo "  Kit commands:    bash $kit/iotconnect.sh cert|config|status"
echo "Keep this folder ($bundle): the /IOTCONNECT setup uses its iotconnect.sh."
