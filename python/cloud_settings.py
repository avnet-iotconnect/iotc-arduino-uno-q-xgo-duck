# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.

"""/IOTCONNECT files in data/iotconnect/ and the local switch that allows cloud motion."""
import json
import threading

from app_paths import DATA

CLOUD_DIR = DATA / 'iotconnect'
DEVICE_CONFIG_PATH = CLOUD_DIR / 'iotcDeviceConfig.json'
DEVICE_CERT_PATH = CLOUD_DIR / 'device-cert.pem'
DEVICE_KEY_PATH = CLOUD_DIR / 'device-pkey.pem'
SETTINGS_PATH = CLOUD_DIR / 'settings.json'
DEFAULTS = dict(motion_enabled=True)


def credentials_signature(directory=CLOUD_DIR):
    """Changes whenever iotconnect.sh writes a new certificate, key or configuration. None if one is missing."""
    try:
        return tuple((s.st_mtime_ns, s.st_size) for s in (
            (directory / name).stat() for name in (DEVICE_CONFIG_PATH.name, DEVICE_CERT_PATH.name, DEVICE_KEY_PATH.name)))
    except OSError:
        return None


def is_provisioned(directory=CLOUD_DIR):
    return all((directory / name).is_file() for name in (DEVICE_CONFIG_PATH.name, DEVICE_CERT_PATH.name,
                                                          DEVICE_KEY_PATH.name))


class CloudSettings:
    def __init__(self, path=SETTINGS_PATH):
        self.path = path
        self.lock = threading.Lock()
        self.values = dict(DEFAULTS)
        try:
            saved = json.loads(self.path.read_text())
            if isinstance(saved.get('motion_enabled'), bool):
                self.values['motion_enabled'] = saved['motion_enabled']
        except (OSError, ValueError, AttributeError):
            pass

    def motion_enabled(self):
        return self.values['motion_enabled']

    def set_motion_enabled(self, enabled):
        if not isinstance(enabled, bool):
            raise ValueError('enabled must be true or false')
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix('.tmp')
            temporary.write_text(json.dumps(dict(self.values, motion_enabled=enabled), indent=2) + '\n')
            temporary.replace(self.path)
            self.values['motion_enabled'] = enabled
        return dict(self.values)
