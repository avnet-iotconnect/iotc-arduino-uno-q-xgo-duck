# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.

"""The control page's Bluetooth control switch and pairing window, passed to the host hardware service.

The Bluetooth side itself (tools/ai-support/ble_control.py) runs in the host service, which has the radio.
This process owns the setting: Allow Bluetooth control, off by default and saved in data/bluetooth-control.json,
and a PAIRING_WINDOW_S window in which a new phone or PC may pair. Every UPDATE_PERIOD_S it posts both to
the host service, which closes Bluetooth control when the updates stop, so it never outlives the App.
"""
import json
import os
import threading
import time
import httpx
from app_paths import DATA

SETTINGS_PATH = DATA / 'bluetooth-control.json'
PAIRING_WINDOW_S = 120.
UPDATE_PERIOD_S = 1.


class BluetoothControl:
    def __init__(self, path=SETTINGS_PATH, socket=None, clock=time.monotonic, client=None):
        self.path = path
        self.clock = clock
        self.lock = threading.Lock()
        self.enabled = False
        self.pairing_until = None
        self.helper = {}
        self.error = ''
        self.forget_wanted = False
        try:
            saved = json.loads(self.path.read_text())
            self.enabled = saved.get('enabled') is True
        except (OSError, ValueError, AttributeError):
            pass
        socket = socket or os.environ.get('DUCK_GAMEPAD_SOCKET', str(DATA / 'gamepad.sock'))
        self.client = client or httpx.Client(transport=httpx.HTTPTransport(uds=socket), base_url='http://hardware',
                                             timeout=httpx.Timeout(2, connect=.5), trust_env=False)
        self.stop_event = threading.Event()
        self.thread = None

    def pairing_left_s(self):
        if self.pairing_until is None:
            return 0
        return max(0, round(self.pairing_until - self.clock()))

    def status(self):
        with self.lock:
            helper = self.helper
            return dict(enabled=self.enabled, pairing_s=self.pairing_left_s() if self.enabled else 0,
                        advertising=bool(helper.get('advertising')), paired=helper.get('paired', 0),
                        clients=helper.get('connected', 0), error=self.error or helper.get('error', ''),
                        name=helper.get('name', ''))

    def controller_ids(self):
        """Cockpit controller ids of the browsers driving over Bluetooth, from the last host update."""
        with self.lock:
            return list(self.helper.get('controller_ids') or [])

    def set_enabled(self, enabled):
        if not isinstance(enabled, bool):
            raise ValueError('enabled must be true or false')
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix('.tmp')
            temporary.write_text(json.dumps(dict(enabled=enabled), indent=2) + '\n')
            temporary.replace(self.path)
            self.enabled = enabled
            # Turning it on opens the pairing window, so the first phone or PC can pair straight away.
            self.pairing_until = self.clock() + PAIRING_WINDOW_S if enabled else None
        self.update()

    def open_pairing(self):
        with self.lock:
            if not self.enabled:
                raise ValueError('Turn on Allow Bluetooth control first.')
            self.pairing_until = self.clock() + PAIRING_WINDOW_S
        self.update()

    def forget(self):
        with self.lock:
            self.forget_wanted = True
        self.update()

    def update(self):
        """One post to the host service. Errors are kept for the control page, never raised."""
        with self.lock:
            body = dict(enabled=self.enabled, pairing=self.enabled and self.pairing_left_s() > 0)
            if not body['pairing']:
                self.pairing_until = None
            forget, self.forget_wanted = self.forget_wanted, False
        try:
            if forget:
                self.client.post('/ble-forget', json={}).raise_for_status()
            response = self.client.post('/ble-control', json=body)
            if response.status_code == 400:
                # An older host service doesn't know ble-control.
                raise ValueError('Re-run the installer to update the host hardware service.')
            response.raise_for_status()
            helper = response.json().get('ble_control')
            if not isinstance(helper, dict):
                raise ValueError('Re-run the installer to update the host hardware service.')
            with self.lock:
                self.helper, self.error = helper, ''
        except (httpx.HTTPError, OSError) as exc:
            with self.lock:
                self.helper, self.error = {}, f'Host hardware service unavailable ({type(exc).__name__}).'
        except ValueError as exc:
            with self.lock:
                self.helper, self.error = {}, str(exc)

    def start(self):
        def run():
            while not self.stop_event.wait(UPDATE_PERIOD_S):
                self.update()
        self.update()
        self.thread = threading.Thread(target=run, name='bluetooth-control', daemon=True)
        self.thread.start()

    def close(self):
        self.stop_event.set()
        if self.thread is not None:
            self.thread.join(2)
        # Tell the host service straight away rather than waiting for its timeout. The saved switch is unchanged.
        try:
            self.client.post('/ble-control', json=dict(enabled=False, pairing=False))
        except (httpx.HTTPError, OSError):
            pass
        self.client.close()
