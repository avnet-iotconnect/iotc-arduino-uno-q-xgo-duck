# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.

"""BlueZ GATT service for driving Duck from a nearby browser over Web Bluetooth.

It is off unless the switch on Duck's own control page allows it. The App posts that switch here every
second (the ble-control action), and the service closes when the updates stop, so a stopped App also
stops Bluetooth control.
Both characteristics need an encrypted link, so a phone or PC has to pair with Duck first. A device is
only accepted while the control page's pairing window is open; after that, only devices on the saved
list can send commands, until Forget paired devices clears it.
Commands go to the App's local joystick API (/api/cockpit/motion), the one the control page's joystick
uses, so the App's ownership, lease and Stop rules apply unchanged: a held direction stops 0.4 s after
its last update, and Stop and Torque off always go through.

Command characteristic, UTF-8 text, one command per write (at most 20 bytes, so no MTU exchange needed):
  hi                              check this device is allowed; the reply says so
  d <vx> <vy> <yaw>               hold a direction: m/s, m/s, rad/s; repeat at least every 0.3 s
  r                               let go of the direction
  stop | torque_off | stand | sit | default_pose | pick | roulade | left_kick | right_kick
  head_left | head_right | head_center | mouth_open | mouth_close
Status characteristic, read/notify, compact JSON:
  {"c": "<command>", "ok": 1} or {"c": "<command>", "e": "<reason>"}   the outcome of a command
  {"s": {"bat": 8.1, "low": 0, "mode": "policy", "own": "cockpit", "hz": 100}}   once a second
"""
import asyncio
import contextlib
import json
import math
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from dbus_next import BusType, DBusError, Message, MessageType, Variant
from dbus_next.aio import MessageBus
from dbus_next.service import ServiceInterface, method, dbus_property, PropertyAccess

BLUEZ = 'org.bluez'
ADAPTER = '/org/bluez/hci0'
ROOT = '/org/avnet/xgoduck/control'
SERVICE = ROOT + '/service0'
AD = ROOT + '/advertisement0'
SERVICE_UUID = 'd3020001-88c3-470f-bc32-c86edc3752f7'
COMMAND_UUID = 'd3020002-88c3-470f-bc32-c86edc3752f7'
STATUS_UUID = 'd3020003-88c3-470f-bc32-c86edc3752f7'
READ = PropertyAccess.READ
DISCONNECT_MATCH = ("type='signal',sender='org.bluez',interface='org.freedesktop.DBus.Properties',"
                    "member='PropertiesChanged',arg0='org.bluez.Device1'")

APP_URL = 'http://127.0.0.1:9527'
# The App posts its switch every second. Without an update for this long, Bluetooth control closes.
APP_UPDATE_TIMEOUT_S = 5.
STATUS_PERIOD_S = 1.
RETRY_S = 5.
IDLE_SESSION_S = 120.
ERROR_REPEAT_S = 1.
MAX_COMMAND_BYTES = 20
# The App's cockpit limits (motion_access.COCKPIT_TWIST_LIMITS): forward/back m/s, sideways m/s, turn rad/s.
TWIST_LIMITS = (.15, .3, 1.)
ACTIONS = ('stop', 'torque_off', 'stand', 'sit', 'default_pose', 'pick', 'roulade', 'left_kick', 'right_kick',
           'head_left', 'head_right', 'head_center', 'mouth_open', 'mouth_close')
NOT_ALLOWED = ("This device isn't paired for Bluetooth control. On Duck's control page, press "
               "Pair a phone or PC, then connect again within 2 minutes.")
DEVICE_RE = re.compile(r'/dev_([0-9A-F]{2}(?:_[0-9A-F]{2}){5})$')


def device_address(path):
    """'AA:BB:CC:DD:EE:FF' from a BlueZ device object path, or None."""
    match = DEVICE_RE.search(str(path or ''))
    return match.group(1).replace('_', ':') if match else None


def parse_command(text):
    """('drive', [vx, vy, yaw]), ('release', None), ('hi', None) or (cockpit kind, None).

    Raises ValueError for anything else. Directions are clamped to the App's cockpit limits.
    """
    words = text.strip().split()
    if not words:
        raise ValueError('empty command')
    if words[0] == 'd':
        if len(words) != 4:
            raise ValueError('d needs vx vy yaw')
        try:
            values = [float(w) for w in words[1:]]
        except ValueError:
            raise ValueError('d needs numbers') from None
        if not all(math.isfinite(v) for v in values):
            raise ValueError('d needs numbers')
        return 'drive', [round(max(-limit, min(limit, v)), 4) for v, limit in zip(values, TWIST_LIMITS)]
    if len(words) != 1:
        raise ValueError('unknown command')
    if words[0] == 'r':
        return 'release', None
    if words[0] == 'hi':
        return 'hi', None
    if words[0] in ACTIONS:
        return words[0], None
    raise ValueError('unknown command')


def _opener():
    # The App is on this board's loopback; never send these through a proxy.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def post_cockpit(body, base=APP_URL, timeout=1.5, opener=None):
    """POSTs one joystick/action message to the App. Returns (ok, reply dict or error text)."""
    request = urllib.request.Request(base + '/api/cockpit/motion', json.dumps(body).encode(),
                                     {'Content-Type': 'application/json', 'X-Duck-Cockpit': '1'})
    try:
        with (opener or _opener()).open(request, timeout=timeout) as response:
            reply = json.loads(response.read() or b'{}')
            return True, reply if isinstance(reply, dict) else {}
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read()).get('detail')
        except (OSError, ValueError, AttributeError):
            detail = None
        return False, str(detail or f'Duck refused the command (HTTP {exc.code}).')
    except (OSError, ValueError):
        return False, "Duck's App isn't answering. Check it's running, then try again."


def get_status(base=APP_URL, timeout=1.5, opener=None):
    """Compact motion status for the status characteristic, or None when the App doesn't answer."""
    try:
        with (opener or _opener()).open(base + '/api/status', timeout=timeout) as response:
            status = json.loads(response.read())
    except (OSError, ValueError):
        return None
    battery = status.get('battery') or {}
    hz = status.get('feedback_hz')
    voltage = battery.get('voltage_v')
    return dict(bat=round(voltage, 2) if isinstance(voltage, (int, float)) else None,
                low=1 if battery.get('low') else 0, mode=status.get('mode') or '',
                own=status.get('input_source') or '', hz=round(hz) if isinstance(hz, (int, float)) else None)


class Advertisement(ServiceInterface):
    def __init__(self, name):
        super().__init__('org.bluez.LEAdvertisement1')
        self.local_name = name

    @dbus_property(access=READ)
    def Type(self) -> 's':
        return 'peripheral'

    @dbus_property(access=READ)
    def ServiceUUIDs(self) -> 'as':
        return [SERVICE_UUID]

    # BlueZ moves the name to the scan response when it doesn't fit next to the 128-bit UUID. (Also listing
    # 'local-name' in Includes makes BlueZ reject the advertisement: "Local name already included".)
    @dbus_property(access=READ)
    def LocalName(self) -> 's':
        return self.local_name

    @method()
    def Release(self):
        pass


class Service(ServiceInterface):
    def __init__(self):
        super().__init__('org.bluez.GattService1')

    @dbus_property(access=READ)
    def UUID(self) -> 's':
        return SERVICE_UUID

    @dbus_property(access=READ)
    def Primary(self) -> 'b':
        return True


class Characteristic(ServiceInterface):
    def __init__(self, uuid, flags):
        super().__init__('org.bluez.GattCharacteristic1')
        self.uuid, self.flags = uuid, flags

    @dbus_property(access=READ)
    def UUID(self) -> 's':
        return self.uuid

    @dbus_property(access=READ)
    def Service(self) -> 'o':
        return SERVICE

    @dbus_property(access=READ)
    def Flags(self) -> 'as':
        return self.flags


class Status(Characteristic):
    def __init__(self, control):
        # encrypt-*: an unpaired browser is asked to pair before it can read or subscribe.
        super().__init__(STATUS_UUID, ['read', 'notify', 'encrypt-read', 'encrypt-notify'])
        self.control = control
        self.value = b'{}'
        self.notifying = False

    @dbus_property(access=READ)
    def Value(self) -> 'ay':
        return self.value

    @method()
    def ReadValue(self, options: 'a{sv}') -> 'ay':
        offset = options.get('offset')
        return self.value[offset.value if offset else 0:]

    @method()
    def StartNotify(self):
        self.notifying = True

    @method()
    def StopNotify(self):
        # BlueZ calls this when the last subscriber leaves, including when it disconnects.
        self.notifying = False
        self.control.subscribers_gone()

    def send(self, message):
        self.value = json.dumps(message, separators=(',', ':')).encode()
        if self.notifying:
            self.emit_properties_changed({'Value': self.value})


class Command(Characteristic):
    def __init__(self, control):
        super().__init__(COMMAND_UUID, ['write', 'write-without-response', 'encrypt-write'])
        self.control = control

    @method()
    async def WriteValue(self, value: 'ay', options: 'a{sv}'):
        raw = bytes(value)
        if len(raw) > MAX_COMMAND_BYTES:
            raise DBusError('org.bluez.Error.InvalidValueLength', 'Command too long.')
        device = options.get('device')
        try:
            text = raw.decode('ascii')
        except UnicodeError:
            raise DBusError('org.bluez.Error.InvalidValueLength', 'Commands are ASCII text.') from None
        await self.control.command(device.value if device else None, text)


class Session:
    """One browser. Its own cockpit controller id, so the App tells two browsers apart."""
    def __init__(self, device, clock):
        self.device = device
        self.controller_id = secrets.token_hex(12)
        self.sequence = 0
        self.held = False
        self.drive = None
        self.pump = None
        self.last_error = ('', 0.)
        self.last_seen = clock()


class ControlManager:
    """Runs in the host hardware service's asyncio thread, next to BluFi."""
    def __init__(self, name, store, *, clock=time.monotonic, post=post_cockpit, status=get_status,
                 bus_factory=None, paired=None):
        self.name = name
        self.store = Path(store)
        self.clock = clock
        self.post, self.get_status = post, status
        self.bus_factory = bus_factory or (lambda: MessageBus(bus_type=BusType.SYSTEM))
        self.paired = paired  # test hook: async (device path) -> bool
        self.lock = threading.Lock()
        self.desired = self.pairing = False
        self.last_update = None
        self.closing = False
        self.sessions = {}
        self.bus = self.adapter = self.owner = None
        self.status_char = None
        self.paths = []
        self.gatt_registered = self.ad_registered = False
        self.state = dict(name=name, enabled=False, advertising=False, pairing=False, error='', connected=0)
        self.allowed = self._load()

    # -- called from the HTTP and GLib threads --------------------------------
    def request(self, enabled, pairing):
        if not isinstance(enabled, bool) or not isinstance(pairing, bool):
            raise ValueError('enabled and pairing must be booleans')
        with self.lock:
            self.desired, self.pairing = enabled, enabled and pairing
            self.last_update = self.clock()

    def _wanted(self):
        fresh = self.last_update is not None and self.clock() - self.last_update < APP_UPDATE_TIMEOUT_S
        return self.desired and fresh, self.pairing and fresh

    def pairing_allowed(self, device_path=None):
        """True while the control page's pairing window is open. The gamepad agent asks this for LE pairing."""
        with self.lock:
            return self._wanted()[1]

    def forget(self):
        """Clears the saved list. Returns the forgotten addresses so their bonds can be removed too."""
        with self.lock:
            forgotten, self.allowed = sorted(self.allowed), set()
            self._save()
        return forgotten

    def snapshot(self):
        with self.lock:
            enabled, pairing = self._wanted()
            return dict(self.state, enabled=enabled, pairing=pairing, paired=len(self.allowed),
                        controller_ids=[s.controller_id for s in self.sessions.values()])

    def _load(self):
        try:
            saved = json.loads(self.store.read_text())
            return {a for a in saved.get('devices', []) if isinstance(a, str) and re.fullmatch(r'[0-9A-F:]{17}', a)}
        except (OSError, ValueError, AttributeError):
            return set()

    def _save(self):
        # Called with self.lock held.
        self.store.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.store.with_suffix('.tmp')
        temporary.write_text(json.dumps(dict(devices=sorted(self.allowed)), indent=2) + '\n')
        temporary.replace(self.store)

    # -- GATT callbacks (asyncio thread) ---------------------------------------
    async def _paired_address(self, device):
        """The device's identity address if it is paired, else None.

        Android phones connect from private addresses that change. Pairing gives Duck the phone's identity, and
        BlueZ then reports it in Device1.Address, while the object path can keep the address of the first
        connection until bluetoothd restarts. So the saved list uses Address, never the path.
        """
        if self.paired is not None:
            result = await self.paired(device)
            return device_address(device) if result is True else (result or None)
        try:
            intro = await self.bus.introspect(BLUEZ, device)
            props = self.bus.get_proxy_object(BLUEZ, device, intro).get_interface('org.bluez.Device1')
            if not await props.get_paired():
                return None
            address = str(await props.get_address()).upper()
            return address if re.fullmatch(r'[0-9A-F]{2}(?::[0-9A-F]{2}){5}', address) else None
        except Exception:
            return None

    async def _authorized(self, device):
        address = await self._paired_address(device)
        if address is None:
            return False
        with self.lock:
            if address in self.allowed:
                return True
            if not self._wanted()[1]:
                return False
            self.allowed.add(address)
            self._save()
            return True

    def _notify(self, message):
        if self.status_char is not None:
            self.status_char.send(message)

    def _session(self, device):
        session = self.sessions.get(device)
        if session is None:
            session = self.sessions[device] = Session(device, self.clock)
        session.last_seen = self.clock()
        return session

    async def command(self, device, text):
        try:
            kind, twist = parse_command(text)
        except ValueError as exc:
            self._notify(dict(c=text.strip()[:12], e=str(exc)))
            return
        if not device or not await self._authorized(device):
            self._notify(dict(c=kind, e=NOT_ALLOWED))
            return
        with self.lock:
            enabled = self._wanted()[0]
        if not enabled:
            self._notify(dict(c=kind, e='Bluetooth control is turned off on Duck\'s control page.'))
            return
        session = self._session(device)
        if kind == 'hi':
            self._notify(dict(c='hi', ok=1))
            return
        if kind == 'drive':
            session.drive = twist
            if session.pump is None or session.pump.done():
                session.pump = asyncio.ensure_future(self._pump(session))
            return
        # Anything else ends a held direction first; Stop, Torque off and release must win over it.
        session.drive = None
        session.held = False
        ok, reply = await self._send(session, kind)
        if ok:
            self._notify(dict(c=kind, ok=1))
        else:
            self._notify(dict(c=kind, e=reply))

    async def _send(self, session, kind, twist=None):
        # Numbered here, on the one asyncio thread, so a later Stop always has a higher number than an
        # earlier direction. The App drops an older number that arrives late.
        session.sequence += 1
        body = dict(controller_id=session.controller_id, sequence=session.sequence, kind=kind)
        if twist is not None:
            body['twist'] = twist
        return await asyncio.get_running_loop().run_in_executor(None, self.post, body)

    async def _pump(self, session):
        """Sends the newest held direction, skipping ones overtaken while the last was in flight."""
        while session.drive is not None:
            twist, session.drive = session.drive, None
            ok, reply = await self._send(session, 'drive' if session.held else 'begin', twist)
            if ok:
                if not session.held:
                    self._notify(dict(c='d', ok=1))
                session.held = True
                continue
            session.held = False
            if 'retired' in reply:  # overtaken by a Stop or release sent after it
                continue
            text, at = session.last_error
            if reply != text or self.clock() - at >= ERROR_REPEAT_S:
                session.last_error = (reply, self.clock())
                self._notify(dict(c='d', e=reply))

    def subscribers_gone(self):
        asyncio.ensure_future(self._release_all())

    async def _release_all(self):
        for session in list(self.sessions.values()):
            session.drive = None
            if session.held:
                session.held = False
                await self._send(session, 'release')

    # -- lifecycle ------------------------------------------------------------
    async def start(self):
        try:
            async with asyncio.timeout(8):
                self.bus = self.bus_factory()
                await self.bus.connect()
                dbus_intro = await self.bus.introspect('org.freedesktop.DBus', '/org/freedesktop/DBus')
                dbus = self.bus.get_proxy_object('org.freedesktop.DBus', '/org/freedesktop/DBus', dbus_intro)
                self.owner = await dbus.get_interface('org.freedesktop.DBus').call_get_name_owner(BLUEZ)
                intro = await self.bus.introspect(BLUEZ, ADAPTER)
                self.adapter = self.bus.get_proxy_object(BLUEZ, ADAPTER, intro)
                await self.adapter.get_interface('org.bluez.Adapter1').set_powered(True)
                self.status_char = Status(self)
                for path, obj in [(SERVICE, Service()), (SERVICE + '/command', Command(self)),
                                  (SERVICE + '/status', self.status_char)]:
                    self.bus.export(path, obj)
                    self.paths.append(path)
                await self.adapter.get_interface('org.bluez.GattManager1').call_register_application(ROOT, {})
                self.gatt_registered = True
                await self._register_advertisement()
                # The controller stops advertising when a browser connects and doesn't start again when it
                # disconnects, so watch for disconnects and advertise afresh (see tick()).
                self.bus.add_message_handler(self._on_message)
                await self.bus.call(Message(destination='org.freedesktop.DBus', path='/org/freedesktop/DBus',
                                            interface='org.freedesktop.DBus', member='AddMatch', signature='s',
                                            body=[DISCONNECT_MATCH]))
        except (Exception, asyncio.CancelledError):
            await self.stop()
            raise

    async def _register_advertisement(self):
        manager = self.adapter.get_interface('org.bluez.LEAdvertisingManager1')
        for name in (self.name, ''):
            # Some controllers refuse the name next to a 128-bit UUID; the service UUID alone still lets the
            # browser find Duck, and it shows the name after connecting.
            self.bus.export(AD, Advertisement(name))
            try:
                await manager.call_register_advertisement(AD, {})
                self.ad_registered = True
                break
            except DBusError:
                self.bus.unexport(AD)
                if not name:
                    raise
        if AD not in self.paths:
            self.paths.append(AD)

    async def _refresh_advertisement(self):
        manager = self.adapter.get_interface('org.bluez.LEAdvertisingManager1')
        if self.ad_registered:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(manager.call_unregister_advertisement(AD), 2)
            self.ad_registered = False
        with contextlib.suppress(Exception):
            self.bus.unexport(AD)
        await self._register_advertisement()

    def _on_message(self, message):
        if (message.message_type == MessageType.SIGNAL and message.member == 'PropertiesChanged'
                and message.body and message.body[0] == 'org.bluez.Device1'):
            connected = message.body[1].get('Connected')
            if connected is not None and connected.value is False:
                self.readvertise = True
        return None

    async def healthy(self):
        try:
            async with asyncio.timeout(3):
                if self.bus is None or not self.bus.connected:
                    return False
                intro = await self.bus.introspect('org.freedesktop.DBus', '/org/freedesktop/DBus')
                dbus = self.bus.get_proxy_object('org.freedesktop.DBus', '/org/freedesktop/DBus', intro)
                owner = await dbus.get_interface('org.freedesktop.DBus').call_get_name_owner(BLUEZ)
                return owner == self.owner and await self.adapter.get_interface('org.bluez.Adapter1').get_powered()
        except Exception:
            return False

    async def _device_paths(self, addresses):
        """BlueZ object paths of the devices with these addresses (a path can still name an old private address)."""
        wanted = {a.upper() for a in addresses}
        try:
            intro = await self.bus.introspect(BLUEZ, '/')
            manager = self.bus.get_proxy_object(BLUEZ, '/', intro).get_interface('org.freedesktop.DBus.ObjectManager')
            objects = await asyncio.wait_for(manager.call_get_managed_objects(), 3)
        except Exception:
            objects = {}
        paths = [path for path, interfaces in objects.items()
                 if str(interfaces.get('org.bluez.Device1', {}).get('Address', Variant('s', '')).value).upper() in wanted]
        return paths or [ADAPTER + '/dev_' + a.replace(':', '_') for a in wanted]

    async def disconnect_devices(self, addresses=None):
        """Drops the browsers that used Bluetooth control (or the given addresses), never a gamepad."""
        if self.bus is None:
            return
        paths = [s.device for s in self.sessions.values()]
        if addresses is not None:
            paths = await self._device_paths(addresses)
        for path in paths:
            with contextlib.suppress(Exception):
                intro = await asyncio.wait_for(self.bus.introspect(BLUEZ, path), 2)
                device = self.bus.get_proxy_object(BLUEZ, path, intro).get_interface('org.bluez.Device1')
                await asyncio.wait_for(device.call_disconnect(), 3)

    async def remove_bonds(self, addresses):
        """Forget paired devices: drop their links and remove their bonds from BlueZ."""
        if self.bus is None:
            return
        paths = await self._device_paths(addresses)
        await self.disconnect_devices(addresses)
        adapter = self.adapter.get_interface('org.bluez.Adapter1')
        for path in paths:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(adapter.call_remove_device(path), 3)

    async def stop(self):
        await self._release_all()
        await self.disconnect_devices()
        self.sessions.clear()
        if self.adapter is not None:
            for registered, interface, method_name, path in [
                (self.ad_registered, 'org.bluez.LEAdvertisingManager1', 'call_unregister_advertisement', AD),
                (self.gatt_registered, 'org.bluez.GattManager1', 'call_unregister_application', ROOT)]:
                if registered:
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(getattr(self.adapter.get_interface(interface), method_name)(path), 2)
        if self.bus is not None:
            with contextlib.suppress(Exception):
                self.bus.remove_message_handler(self._on_message)
            for path in self.paths:
                with contextlib.suppress(Exception):
                    self.bus.unexport(path)
            self.bus.disconnect()
            for name in ('_stream', '_sock'):  # see blufi.close_bus
                resource = getattr(self.bus, name, None)
                if resource is not None:
                    with contextlib.suppress(Exception):
                        resource.close()
        self.bus = self.adapter = self.owner = self.status_char = None
        self.gatt_registered = self.ad_registered = self.readvertise = False
        self.paths.clear()
        with self.lock:
            self.state.update(advertising=False, connected=0)

    async def tick(self, forget=None):
        """One step of run(): open or close the service to match the switch, and send status."""
        with self.lock:
            enabled, _ = self._wanted()
        running = self.bus is not None
        if forget:
            await self.remove_bonds(forget)
        if running and (not enabled or not await self.healthy()):
            await self.stop()
            running = False
            if enabled:
                with self.lock:
                    self.state['error'] = 'Bluetooth controller reset; retrying.'
        if running and self.readvertise:
            self.readvertise = False
            try:
                await self._refresh_advertisement()
            except Exception as exc:
                await self.stop()  # start() tries again on the next tick
                running = False
                with self.lock:
                    self.state['error'] = type(exc).__name__
        if enabled and not running and self.clock() >= self.retry_at:
            try:
                await self.start()
                with self.lock:
                    self.state.update(advertising=True, error='')
            except Exception as exc:
                self.retry_at = self.clock() + RETRY_S
                with self.lock:
                    self.state.update(advertising=False, error=type(exc).__name__)
        now = self.clock()
        for device, session in list(self.sessions.items()):
            if now - session.last_seen > IDLE_SESSION_S and not session.held:
                del self.sessions[device]
        with self.lock:
            self.state['connected'] = len(self.sessions)
        if self.status_char is not None and self.status_char.notifying:
            status = await asyncio.get_running_loop().run_in_executor(None, self.get_status)
            if self.status_char is not None:
                self.status_char.send(dict(s=status) if status else dict(s=None, e="Duck's App isn't answering."))

    retry_at = 0.
    forget_requested = None
    readvertise = False

    def request_forget(self):
        """From the HTTP thread: clear the saved list now, remove the bonds on the next tick."""
        addresses = self.forget()
        with self.lock:
            self.forget_requested = (self.forget_requested or []) + addresses

    async def run(self):
        try:
            while not self.closing:
                with self.lock:
                    forget, self.forget_requested = self.forget_requested, None
                try:
                    await self.tick(forget)
                except Exception as exc:  # never let Bluetooth control take BluFi down with it
                    with self.lock:
                        self.state['error'] = type(exc).__name__
                await asyncio.sleep(STATUS_PERIOD_S)
        finally:
            await self.stop()
