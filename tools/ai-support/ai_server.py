#!/usr/bin/env python3
"""USB/gamepad worker plus headless BluFi and Bluetooth control. No new TCP port.

Bluetooth control (ble_control.py) forwards to the App's own local joystick API and is off unless the App's
control page allows it."""
import argparse
import asyncio
import grp
import json
import os
from pathlib import Path
import signal
import threading
from gi.repository import GLib
from server import Bluetooth, Handler, Server
from usb_role import USBRole
from usb_prepare import StartupUSB
from blufi import SetupManager
from ble_control import ControlManager
from provisioning import identity_bytes
from audio_caps import capture_devices
from provisioning import wifi_device_status


class HardwareHandler(Handler):
    def do_GET(self):
        if self.path == '/network':
            self.respond(200, wifi_device_status())
        elif self.path == '/serial-number':
            # The cockpit proxies /status, so keep the serial on a separate
            # route on the local Unix socket.
            self.respond(200, {'serial_number': self.server.manager.setup.peripheral.serial_number})
        else:
            super().do_GET()


class Hardware:
    def __init__(self, identity, app_root=None):
        self.setup = SetupManager(identity, app_root=app_root)
        name = 'XGO-Duck' + identity_bytes(identity).hex()[-4:].upper()
        store = Path(app_root or '.') / 'data/bluetooth-control-devices.json'
        self.control = ControlManager(name, store)
        self.usb = USBRole()
        self.startup_usb = StartupUSB(self.usb)
        self.gamepad = None
        self.gamepad_error = ''
        # A failed Bluetooth controller must not take down USB/Wi-Fi recovery.
        try:
            self.gamepad = Bluetooth()
            # Its pairing agent also accepts a phone or PC while the control page's pairing window is open.
            self.gamepad.allow_pairing = self.control.pairing_allowed
        except Exception as exc:
            self.gamepad_error = type(exc).__name__

    def snapshot(self):
        if self.gamepad is not None:
            data = self.gamepad.snapshot()
        else:
            data = dict(bluetooth=dict(available=False, devices=[], error=self.gamepad_error),
                        input=dict(connected=False, devices=[]), usb=self.usb.status())
        return dict(data, provisioning=self.setup.snapshot(), ble_control=self.control.snapshot(),
                    audio_inputs=capture_devices())

    def dispatch(self, action, body):
        if action == 'provision':
            if set(body) != {'enabled'}:
                raise ValueError('Expected only enabled.')
            self.setup.request(body['enabled'])
        elif action == 'ble-control':
            if set(body) != {'enabled', 'pairing'}:
                raise ValueError('Expected only enabled and pairing.')
            self.control.request(body['enabled'], body['pairing'])
        elif action == 'ble-forget':
            if body:
                raise ValueError('Forgetting paired devices takes no parameters.')
            self.control.request_forget()
        elif action == 'prepare-usb':
            if body:
                raise ValueError('USB startup preparation takes no parameters.')
            self.startup_usb.verify()
        elif action == 'usb':
            self.usb.set_host(body.get('host'))
        elif self.gamepad is not None:
            self.gamepad.dispatch(action, body)
        else:
            raise ValueError('Bluetooth controller unavailable.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--socket', required=True)
    parser.add_argument('--device-id', required=True)
    parser.add_argument('--app-root', required=True)
    args = parser.parse_args()
    path = Path(args.socket)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    hardware = Hardware(args.device_id, args.app_root)
    loop = asyncio.new_event_loop()
    def provision():
        asyncio.set_event_loop(loop)
        async def both():
            await asyncio.gather(hardware.setup.run(), hardware.control.run())
        loop.run_until_complete(both())
        loop.close()
    thread = threading.Thread(target=provision, name='blufi', daemon=True)
    thread.start()
    glib = GLib.MainLoop()
    def stop(*_):
        hardware.setup.closing = hardware.control.closing = True
        glib.quit()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, stop)
    try:
        with Server(str(path), HardwareHandler) as server:
            server.manager = hardware
            os.chown(path, 0, grp.getgrnam('arduino').gr_gid)
            os.chmod(path, 0o660)
            http = threading.Thread(target=server.serve_forever, daemon=True)
            http.start()
            try:
                glib.run()
            finally:
                server.shutdown()
                http.join(2)
    finally:
        hardware.setup.closing = hardware.control.closing = True
        thread.join(12)
        path.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
