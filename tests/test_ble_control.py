"""Bluetooth control: command parsing, the pairing and switch gates, joystick forwarding, and a real private
D-Bus GATT round trip (only the radio is simulated). The App side's switch and window are tested too."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools/ai-support'))
sys.path.insert(0, str(ROOT / 'python'))
try:
    import dbus_next  # noqa: F401
except ImportError:
    dbus_next = None
try:
    import httpx
except ImportError:
    httpx = None

PHONE = '/org/bluez/hci0/dev_AA_BB_CC_DD_EE_01'
LAPTOP = '/org/bluez/hci0/dev_AA_BB_CC_DD_EE_02'


class Clock:
    def __init__(self):
        self.now = 100.

    def __call__(self):
        return self.now


class Sink:
    """Stands in for the status characteristic."""
    def __init__(self):
        self.messages = []
        self.notifying = False

    def send(self, message):
        self.messages.append(message)


@unittest.skipUnless(dbus_next, 'dbus-next required (the UNO Q and the Linux validation image include it)')
class ParseTest(unittest.TestCase):
    def test_commands(self):
        from ble_control import parse_command
        self.assertEqual(parse_command('d 0.1 0 -0.5'), ('drive', [.1, 0., -.5]))
        # Clamped to the App's cockpit limits rather than refused.
        self.assertEqual(parse_command('d 9 -9 9'), ('drive', [.15, -.3, 1.]))
        self.assertEqual(parse_command('r'), ('release', None))
        self.assertEqual(parse_command('hi'), ('hi', None))
        self.assertEqual(parse_command('stop'), ('stop', None))
        self.assertEqual(parse_command('roulade'), ('roulade', None))
        for bad in ('', 'd 1 2', 'd a b c', 'd nan 0 0', 'jump', 'stop now', 'place'):
            with self.assertRaises(ValueError, msg=bad):
                parse_command(bad)

    def test_device_address(self):
        from ble_control import device_address
        self.assertEqual(device_address(PHONE), 'AA:BB:CC:DD:EE:01')
        self.assertIsNone(device_address('/org/bluez/hci0'))
        self.assertIsNone(device_address(None))


@unittest.skipUnless(dbus_next, 'dbus-next required (the UNO Q and the Linux validation image include it)')
class GateTest(unittest.IsolatedAsyncioTestCase):
    def make(self, paired=(PHONE, LAPTOP)):
        from ble_control import ControlManager
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = Clock()
        self.posts = []
        self.replies = []

        def post(body):
            self.posts.append(dict(body))
            return self.replies.pop(0) if self.replies else (True, {'ok': True})

        async def is_paired(device):
            return device in paired

        control = ControlManager('XGO-DuckABCD', Path(self.tmp.name) / 'devices.json', clock=self.clock, post=post,
                                 status=lambda: None, paired=is_paired)
        control.status_char = self.sink = Sink()
        return control

    async def settle(self):
        for _ in range(20):
            await asyncio.sleep(0)
            await asyncio.sleep(.001)

    async def test_off_by_default_and_closes_without_app_updates(self):
        control = self.make()
        await control.command(PHONE, 'stand')
        self.assertEqual(self.posts, [])
        self.assertIn('paired', self.sink.messages[-1]['e'])  # not on the list, no window
        control.request(True, True)
        await control.command(PHONE, 'stand')
        self.assertEqual(self.posts[-1]['kind'], 'stand')
        self.clock.now += 6  # the App stopped posting its switch
        await control.command(PHONE, 'stand')
        self.assertEqual(len(self.posts), 1)
        self.assertIn('turned off', self.sink.messages[-1]['e'])
        self.assertFalse(control.snapshot()['enabled'])

    async def test_pairing_window_admits_a_device_once_and_keeps_it(self):
        control = self.make()
        control.request(True, False)
        await control.command(PHONE, 'hi')
        self.assertIn("isn't paired", self.sink.messages[-1]['e'])
        self.assertFalse(control.pairing_allowed(PHONE))
        control.request(True, True)
        self.assertTrue(control.pairing_allowed(PHONE))
        await control.command(PHONE, 'hi')
        self.assertEqual(self.sink.messages[-1], {'c': 'hi', 'ok': 1})
        control.request(True, False)  # window closed: the saved phone still works, a new laptop doesn't
        await control.command(PHONE, 'sit')
        self.assertEqual(self.sink.messages[-1], {'c': 'sit', 'ok': 1})
        await control.command(LAPTOP, 'sit')
        self.assertIn("isn't paired", self.sink.messages[-1]['e'])
        saved = json.loads((Path(self.tmp.name) / 'devices.json').read_text())
        self.assertEqual(saved['devices'], ['AA:BB:CC:DD:EE:01'])
        self.assertEqual(control.snapshot()['paired'], 1)
        control.request_forget()
        await control.command(PHONE, 'sit')
        self.assertIn("isn't paired", self.sink.messages[-1]['e'])
        self.assertEqual(control.snapshot()['paired'], 0)

    async def test_an_unbonded_link_is_refused_even_in_the_window(self):
        control = self.make(paired=())
        control.request(True, True)
        await control.command(PHONE, 'hi')
        self.assertIn("isn't paired", self.sink.messages[-1]['e'])
        self.assertEqual(self.posts, [])

    async def test_held_direction_begins_then_drives_and_stop_wins(self):
        control = self.make()
        control.request(True, True)
        await control.command(PHONE, 'd 0.1 0 0')
        await self.settle()
        await control.command(PHONE, 'd 0.1 0 0.5')
        await self.settle()
        self.assertEqual([p['kind'] for p in self.posts], ['begin', 'drive'])
        self.assertEqual(self.posts[1]['twist'], [.1, 0., .5])
        await control.command(PHONE, 'stop')
        self.assertEqual(self.posts[-1]['kind'], 'stop')
        sequences = [p['sequence'] for p in self.posts]
        self.assertEqual(sequences, sorted(sequences))
        self.assertEqual(len({p['controller_id'] for p in self.posts}), 1)
        await control.command(PHONE, 'd 0.1 0 0')  # pressing again after a Stop starts a new hold
        await self.settle()
        self.assertEqual(self.posts[-1]['kind'], 'begin')
        await control.command(PHONE, 'r')
        self.assertEqual(self.posts[-1]['kind'], 'release')

    async def test_two_browsers_are_separate_controllers(self):
        control = self.make()
        control.request(True, True)
        await control.command(PHONE, 'stand')
        await control.command(LAPTOP, 'stand')
        self.assertNotEqual(self.posts[0]['controller_id'], self.posts[1]['controller_id'])
        self.assertEqual(len(control.snapshot()['controller_ids']), 2)

    async def test_refused_direction_is_reported_once_a_second_and_retried_with_begin(self):
        control = self.make()
        control.request(True, True)
        self.replies = [(False, 'Stand Duck up first.')] * 3
        for _ in range(3):
            await control.command(PHONE, 'd 0.1 0 0')
            await self.settle()
        self.assertEqual([p['kind'] for p in self.posts], ['begin'] * 3)
        errors = [m for m in self.sink.messages if m.get('e')]
        self.assertEqual(errors, [{'c': 'd', 'e': 'Stand Duck up first.'}])
        self.clock.now += 1.5
        self.replies = [(False, 'Stand Duck up first.')]
        await control.command(PHONE, 'd 0.1 0 0')
        await self.settle()
        self.assertEqual(len([m for m in self.sink.messages if m.get('e')]), 2)

    async def test_last_subscriber_leaving_releases_a_held_direction(self):
        control = self.make()
        control.request(True, True)
        await control.command(PHONE, 'd 0.1 0 0')
        await self.settle()
        control.subscribers_gone()
        await self.settle()
        self.assertEqual(self.posts[-1]['kind'], 'release')

    async def test_bad_text_is_answered_not_raised(self):
        control = self.make()
        control.request(True, True)
        await control.command(PHONE, 'fly')
        self.assertEqual(self.sink.messages[-1], {'c': 'fly', 'e': 'unknown command'})
        self.assertEqual(self.posts, [])

    async def test_saved_list_uses_the_identity_address_not_a_private_one(self):
        # An Android phone first connects from a private address; after pairing BlueZ reports its identity.
        control = self.make()

        async def identity(device):
            return 'AA:BB:CC:DD:EE:99' if device in (PHONE, LAPTOP) else None
        control.paired = identity
        control.request(True, True)
        await control.command(PHONE, 'hi')
        control.request(True, False)
        # Same phone, new private address in the object path: still allowed.
        await control.command(LAPTOP, 'hi')
        self.assertEqual(self.sink.messages[-1], {'c': 'hi', 'ok': 1})
        self.assertEqual(control.snapshot()['paired'], 1)

    def test_request_validates(self):
        control = self.make()
        with self.assertRaises(ValueError):
            control.request('yes', False)


@unittest.skipUnless(dbus_next, 'dbus-next required (the UNO Q and the Linux validation image include it)')
class ForwardTest(unittest.TestCase):
    def test_post_and_status_against_a_local_app(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        import threading
        from ble_control import get_status, post_cockpit
        seen = []

        class App(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, code, body):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                self.reply(200, {'battery': {'voltage_v': 8.123, 'low': False}, 'mode': 'policy',
                                 'input_source': 'cockpit', 'feedback_hz': 99.6})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                seen.append((self.headers.get('X-Duck-Cockpit'), self.headers.get('Origin'), body))
                if body['kind'] == 'sit':
                    self.reply(400, {'detail': 'Gamepad, calibration or servo setup owns motion.'})
                else:
                    self.reply(200, {'ok': True})

        server = HTTPServer(('127.0.0.1', 0), App)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f'http://127.0.0.1:{server.server_port}'
            self.assertEqual(post_cockpit({'kind': 'stand'}, base=base), (True, {'ok': True}))
            self.assertEqual(post_cockpit({'kind': 'sit'}, base=base),
                             (False, 'Gamepad, calibration or servo setup owns motion.'))
            # The App's cockpit route wants this header and no foreign Origin.
            self.assertEqual(seen[0][:2], ('1', None))
            self.assertEqual(get_status(base=base), dict(bat=8.12, low=0, mode='policy', own='cockpit', hz=100))
        finally:
            server.shutdown()
            server.server_close()
        ok, text = post_cockpit({'kind': 'stand'}, base=base, timeout=.5)
        self.assertFalse(ok)
        self.assertIn("isn't answering", text)
        self.assertIsNone(get_status(base=base, timeout=.5))


@unittest.skipUnless(dbus_next and shutil.which('dbus-daemon'), 'dbus-next and a private D-Bus daemon required')
class GattRoundTripTest(unittest.IsolatedAsyncioTestCase):
    async def test_real_gatt_export_flags_write_notify_and_cleanup(self):
        from dbus_next import Variant
        from dbus_next.aio import MessageBus
        from blufi import close_bus
        from ble_control import (ADAPTER, AD, SERVICE, SERVICE_UUID, COMMAND_UUID, STATUS_UUID, ControlManager)
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_blufi_dbus import Adapter, GattManager, AdManager as BaseAdManager
        from dbus_next import Message
        from dbus_next.service import method as dbus_method

        class AdManager(BaseAdManager):
            registrations = 0

            @dbus_method()
            def RegisterAdvertisement(self, path: 'o', options: 'a{sv}'):
                self.active = 1
                AdManager.registrations += 1
        daemon = await asyncio.create_subprocess_exec('dbus-daemon', '--session', '--nofork', '--print-address=1',
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        bluez = browser = control = None
        tmp = tempfile.TemporaryDirectory()
        try:
            address = (await asyncio.wait_for(daemon.stdout.readline(), 3)).decode().strip()
            bluez = await MessageBus(bus_address=address).connect()
            await bluez.request_name('org.bluez')
            adapter, gatt, advertisements = Adapter(), GattManager(), AdManager()
            for obj in (adapter, gatt, advertisements):
                bluez.export(ADAPTER, obj)
            posts = []

            async def is_paired(device):
                return True

            with patch.dict(os.environ, DBUS_SYSTEM_BUS_ADDRESS=address):
                control = ControlManager('XGO-DuckABCD', Path(tmp.name) / 'devices.json', paired=is_paired,
                                         post=lambda body: posts.append(body) or (True, {'ok': True}),
                                         status=lambda: dict(bat=8.1, low=0, mode='policy', own='web', hz=100))
                await control.tick()
                self.assertFalse(gatt.registered)  # off until the App allows it
                control.request(True, True)
                await control.tick()
                self.assertTrue(gatt.registered)
                self.assertEqual(advertisements.active, 1)
                self.assertTrue(adapter.powered)
                self.assertTrue(control.snapshot()['advertising'])
                owner = control.bus.unique_name
                browser = await MessageBus(bus_address=address).connect()

                async def props(path, interface):
                    intro = await browser.introspect(owner, path)
                    p = browser.get_proxy_object(owner, path, intro).get_interface('org.freedesktop.DBus.Properties')
                    return {k: v.value for k, v in (await p.call_get_all(interface)).items()}

                ad = await props(AD, 'org.bluez.LEAdvertisement1')
                self.assertEqual(ad['ServiceUUIDs'], [SERVICE_UUID])
                self.assertEqual(ad['LocalName'], 'XGO-DuckABCD')
                self.assertEqual((await props(SERVICE, 'org.bluez.GattService1'))['UUID'], SERVICE_UUID)
                command = await props(SERVICE + '/command', 'org.bluez.GattCharacteristic1')
                status = await props(SERVICE + '/status', 'org.bluez.GattCharacteristic1')
                self.assertEqual(command['UUID'], COMMAND_UUID)
                self.assertEqual(status['UUID'], STATUS_UUID)
                self.assertIn('encrypt-write', command['Flags'])
                self.assertIn('encrypt-notify', status['Flags'])
                self.assertIn('encrypt-read', status['Flags'])

                values = []
                intro = await browser.introspect(owner, SERVICE + '/status')
                status_obj = browser.get_proxy_object(owner, SERVICE + '/status', intro)
                status_obj.get_interface('org.freedesktop.DBus.Properties').on_properties_changed(
                    lambda iface, changed, invalidated: values.append(json.loads(bytes(changed['Value'].value)))
                    if 'Value' in changed else None)
                await status_obj.get_interface('org.bluez.GattCharacteristic1').call_start_notify()
                intro = await browser.introspect(owner, SERVICE + '/command')
                write = browser.get_proxy_object(owner, SERVICE + '/command', intro).get_interface(
                    'org.bluez.GattCharacteristic1')
                options = {'device': Variant('o', PHONE)}
                await write.call_write_value(b'hi', options)
                await write.call_write_value(b'stand', options)
                with self.assertRaises(dbus_next.DBusError):
                    await write.call_write_value(b'x' * 21, options)
                await control.tick()  # sends the status line to the subscriber
                for _ in range(100):
                    if any('s' in v for v in values):
                        break
                    await asyncio.sleep(.01)
                self.assertIn({'c': 'hi', 'ok': 1}, values)
                self.assertIn({'c': 'stand', 'ok': 1}, values)
                self.assertIn({'s': dict(bat=8.1, low=0, mode='policy', own='web', hz=100)}, values)
                self.assertEqual([p['kind'] for p in posts], ['stand'])
                # A browser disconnecting leaves the controller silent; Duck advertises again on the next tick.
                before = AdManager.registrations
                await bluez.send(Message.new_signal(PHONE, 'org.freedesktop.DBus.Properties', 'PropertiesChanged',
                                                    'sa{sv}as', ['org.bluez.Device1',
                                                                 {'Connected': Variant('b', False)}, []]))
                for _ in range(100):
                    if control.readvertise:
                        break
                    await asyncio.sleep(.01)
                await control.tick()
                self.assertEqual(AdManager.registrations, before + 1)
                self.assertEqual(advertisements.active, 1)
                self.assertFalse(control.readvertise)
                control.request(False, False)  # switched off on the control page
                await control.tick()
                self.assertFalse(gatt.registered)
                self.assertEqual(advertisements.active, 0)
                self.assertFalse(control.snapshot()['advertising'])
        finally:
            if control:
                await control.stop()
            for bus in (browser, bluez):
                if bus:
                    await close_bus(bus)
            daemon.terminate()
            await daemon.wait()
            tmp.cleanup()


@unittest.skipUnless(httpx, 'httpx required')
class AppSwitchTest(unittest.TestCase):
    def make(self, handler=None):
        os.environ.setdefault('DUCK_DATA_DIR', tempfile.mkdtemp())
        from bluetooth_control import BluetoothControl
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.requests = []

        def default(request):
            self.requests.append((request.url.path, json.loads(request.content or b'{}')))
            return httpx.Response(200, json={'ble_control': {'advertising': True, 'paired': 1, 'connected': 0,
                                                             'name': 'XGO-DuckABCD', 'controller_ids': ['ab' * 12]}})

        self.clock = Clock()
        client = httpx.Client(transport=httpx.MockTransport(handler or default), base_url='http://hardware')
        self.addCleanup(client.close)
        return BluetoothControl(Path(self.tmp.name) / 'bluetooth-control.json', clock=self.clock, client=client)

    def test_off_by_default_switch_persists_and_opens_the_window(self):
        bt = self.make()
        self.assertFalse(bt.status()['enabled'])
        bt.update()
        self.assertEqual(self.requests[-1], ('/ble-control', {'enabled': False, 'pairing': False}))
        bt.set_enabled(True)
        self.assertEqual(self.requests[-1], ('/ble-control', {'enabled': True, 'pairing': True}))
        self.assertEqual(bt.status()['pairing_s'], 120)
        self.assertEqual(bt.controller_ids(), ['ab' * 12])
        self.clock.now += 121
        bt.update()
        self.assertEqual(self.requests[-1], ('/ble-control', {'enabled': True, 'pairing': False}))
        self.assertEqual(bt.status()['pairing_s'], 0)
        bt.open_pairing()
        self.assertEqual(self.requests[-1][1]['pairing'], True)
        self.assertTrue(json.loads(bt.path.read_text())['enabled'])

    def test_saved_switch_is_read_back(self):
        bt = self.make()
        bt.set_enabled(True)
        from bluetooth_control import BluetoothControl
        reread = BluetoothControl(bt.path, clock=self.clock, client=bt.client)
        self.assertTrue(reread.status()['enabled'])
        self.assertEqual(reread.status()['pairing_s'], 0)  # a restart doesn't reopen pairing

    def test_pairing_needs_the_switch_and_forget_is_sent(self):
        bt = self.make()
        with self.assertRaises(ValueError):
            bt.open_pairing()
        bt.forget()
        self.assertEqual([path for path, _ in self.requests[-2:]], ['/ble-forget', '/ble-control'])
        with self.assertRaises(ValueError):
            bt.set_enabled('on')

    def test_old_or_missing_host_service_is_explained(self):
        bt = self.make(lambda request: httpx.Response(400, json={'error': 'Unknown action'}))
        bt.update()
        self.assertIn('Re-run the installer', bt.status()['error'])

        def down(request):
            raise httpx.ConnectError('no socket')
        bt = self.make(down)
        bt.update()
        self.assertIn('unavailable', bt.status()['error'])
        self.assertFalse(bt.status()['advertising'])


if __name__ == '__main__':
    unittest.main()
