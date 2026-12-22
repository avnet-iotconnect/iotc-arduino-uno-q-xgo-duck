# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.

"""/IOTCONNECT child of the motion process. Has no Bridge access, only the authenticated loopback IPC.

Commands arrive on the MQTT client's thread and are queued for the main loop, which turns each one into a
MotionAccess action (cloud_commands.py) and acknowledges it with the result.
A heartbeat carries one session number per MQTT connection. When the connection drops, the heartbeat reports
no session, and MotionAccess cancels the cloud's running and queued actions within a second.
Telemetry (cloud_telemetry.py) is sent every TELEMETRY_PERIOD_S, and shortly after each command.
Camera, speaker and snapshot commands (cloud_media.py) run on a worker thread and acknowledge themselves,
so they never hold up a stop queued behind them.
/IOTCONNECT sometimes delivers a command late, so the dashboard tags each one with an id and its send time and
re-sends it until the duck's telemetry shows that id (see cloud_commands.split_tag). A tagged command runs
only once, and not at all if it arrives more than TAGGED_COMMAND_MAX_AGE_S after it was sent.
"""
from collections import deque
import os
import re
from datetime import datetime, timezone
import queue
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True

from app_paths import ROOT
from cloud_commands import CommandError, describe_result, split_tag, translate
from cloud_media import Media, MediaError
from cloud_video import VideoStream
import cloud_settings
import cloud_telemetry
from local_ipc import JsonServer, request

TELEMETRY_PERIOD_S = 5.
TELEMETRY_AFTER_COMMAND_S = 1.5
HEARTBEAT_PERIOD_S = .25
RETRY_PERIOD_S = 30.
UNPROVISIONED_CHECK_S = 10.
CREDENTIALS_CHECK_S = 5.
FAILED_RESULTS = ('blocked', 'paused')
TAGGED_COMMAND_MAX_AGE_S = 5.
# A tagged command apparently older than this means the duck's clock is wrong, not that the command
# is late, so its age is ignored rather than refusing every command.
CLOCK_SANITY_S = 300.
RECENT_COMMAND_IDS = 64
SNAPSHOT_MIN_INTERVAL_S = 2.
DEFAULT_SAY_VOLUME = 80
# /IOTCONNECT sets up a new device's video channel and file storage a little after creating it. The SDK reads
# them once per connection, so a connection made too early is missing them until it reconnects.
IDENTITY_CHECK_S = 60.
IDENTITY_CHECK_WINDOW_S = 15 * 60.


# The dashboard tags commands only for a duck whose telemetry version names this feature (see split_tag).
TAGGED_COMMANDS = 'tagged commands'


def app_version():
    """'<kit release> (runtime <upstream version>, tagged commands)', e.g. '1.2.1 (runtime 0.3.6, tagged commands)'."""
    try:
        runtime = (ROOT / 'version.txt').read_text().strip()
    except OSError:
        runtime = ''
    try:
        found = re.search(r'^release_label:\s*(\S+)', (ROOT / 'release.yaml').read_text(), re.M)
    except OSError:
        found = None
    details = ', '.join(part for part in (f'runtime {runtime}' if runtime else '', TAGGED_COMMANDS) if part)
    return f'{found.group(1)} ({details})' if found else f'{runtime} ({TAGGED_COMMANDS})'.strip()


class CloudLink:
    def __init__(self, token, motion_port, voice_port, clock=time.monotonic, media=None, wall=time.time):
        self.token, self.motion_port, self.voice_port = token, motion_port, voice_port
        self.media = media or Media(os.environ.get('DUCK_MEDIA_URL', 'http://127.0.0.1:9528'))
        self.media_lock = threading.Lock()
        self.video = VideoStream(self.media)
        self.last_snapshot = None
        self.last_snapshot_at = None
        self.clock, self.wall = clock, wall
        self.started = clock()
        self.recent_ids = deque(maxlen=RECENT_COMMAND_IDS)
        self.commands = queue.Queue()
        self.client = None
        self.session = None
        self.state = 'starting'
        self.last_error = ''
        self.last_command = ''
        self.last_result = ''
        self.duid = None
        self.config = None
        self.refresh_wanted = False  # reconnect now, to pick up features added after the last connection
        self.credentials = None  # cloud_settings.credentials_signature() at the last connection attempt
        self.next_credentials_check = 0.
        self.stream_wanted = False  # the portal asked for video while this connection had no stream details
        self.identity_check = None
        self.identity_check_until = None
        self.next_identity_check = 0.
        self.next_attempt = 0.
        self.disconnected_since = None
        self.next_telemetry = 0.
        self.last_telemetry = None
        self.stop_event = threading.Event()
        self.version = app_version()

    def status(self):
        return dict(state=self.state, provisioned=cloud_settings.is_provisioned(), duid=self.duid,
                    connected=self.session is not None, last_error=self.last_error, last_command=self.last_command,
                    last_result=self.last_result,
                    telemetry_period_s=TELEMETRY_PERIOD_S,
                    last_telemetry_age_s=round(self.clock() - self.last_telemetry, 1) if self.last_telemetry else None)

    def motion(self, path, body=None, timeout=2.):
        return request(self.motion_port, self.token, path, body, timeout=timeout)

    # -- connection -------------------------------------------------------
    def _on_connect(self, original):
        def on_connect(mqttc, obj, flags, reason_code, properties):
            original(mqttc, obj, flags, reason_code, properties)
            if reason_code.is_failure:
                return
            # The SDK subscribes only once, in Client.connect(). paho's automatic reconnects need it again.
            mqttc.subscribe(self.client._identity_data.topics.c2d, qos=1)
            self.session = time.monotonic_ns()
            self.state, self.last_error, self.disconnected_since = 'connected', '', None
            self.next_telemetry = 0.
            print('[cloud] /IOTCONNECT connected as', self.duid, flush=True)
        return on_connect

    def _on_disconnect(self, reason, from_server):
        self.session = None
        self.state = 'disconnected'
        self.disconnected_since = self.clock()
        print(f'[cloud] /IOTCONNECT disconnected: {reason}', flush=True)

    def _teardown(self):
        self.video.stop()
        client, self.client, self.session = self.client, None, None
        if client is not None:
            try:
                client.disconnect()
                client.mqtt.loop_stop()
            except Exception as exc:
                print('[cloud] disconnect:', type(exc).__name__, flush=True)

    def connect(self):
        from avnet.iotconnect.sdk.lite import Callbacks, Client, ClientSettings, DeviceConfig
        from avnet.iotconnect.sdk.sdklib.mqtt import C2dMessage
        self.credentials = cloud_settings.credentials_signature()
        if not cloud_settings.is_provisioned():
            self.state = 'unprovisioned'
            self.next_attempt = self.clock() + UNPROVISIONED_CHECK_S
            return
        self.state = 'connecting'
        self.next_attempt = self.clock() + RETRY_PERIOD_S
        config = DeviceConfig.from_iotc_device_config_json_file(
            device_config_json_path=str(cloud_settings.DEVICE_CONFIG_PATH),
            device_cert_path=str(cloud_settings.DEVICE_CERT_PATH),
            device_pkey_path=str(cloud_settings.DEVICE_KEY_PATH),
        )
        self.duid, self.config = config.duid, config
        # Stream start and stop go to _on_stream_message, not the SDK's vs_cb: with no KVS client the SDK's own
        # handling raises on the MQTT thread, and the connection stops receiving.
        stream = {C2dMessage.START_STREAM: self._on_stream_message, C2dMessage.STOP_STREAM: self._on_stream_message}
        client = Client(config=config,
                        callbacks=Callbacks(command_cb=self.commands.put, disconnected_cb=self._on_disconnect,
                                            generic_message_callbacks=stream),
                        settings=ClientSettings(verbose=False, connect_timeout_secs=15, connect_tries=2))
        self.client = client
        client.mqtt.on_connect = self._on_connect(client.mqtt.on_connect)
        client.connect()
        if not client.is_connected():
            self.state = 'disconnected'
            self.disconnected_since = self.clock()
            return
        kvs = client.get_kvs_client()  # None unless the device has a WebRTC stream resource
        wanted, self.stream_wanted = self.stream_wanted, False
        if kvs is not None and (kvs.is_auto_start() or wanted):
            self.video.on_stream_event(kvs, True)
        elif wanted:
            print('[cloud] video requested, but the device has no WebRTC stream resource', flush=True)
        now = self.clock()
        missing = kvs is None or client.get_s3_client() is None
        self.identity_check_until = now + IDENTITY_CHECK_WINDOW_S if missing else None
        self.next_identity_check = now + IDENTITY_CHECK_S

    def _on_stream_message(self, message, raw=None):
        """The portal started or stopped the live video. Runs on the MQTT thread."""
        from avnet.iotconnect.sdk.sdklib.mqtt import C2dMessage
        start = message.type == C2dMessage.START_STREAM
        client = self.client
        kvs = client.get_kvs_client() if client is not None else None
        if kvs is not None:
            self.video.on_stream_event(kvs, start)
        elif start:
            print('[cloud] video requested before this connection had stream details; reconnecting', flush=True)
            self.stream_wanted = self.refresh_wanted = True
        else:
            self.stream_wanted = False

    def check_identity(self):
        """For a while after connecting without video or file storage, checks whether the device has them now."""
        now = self.clock()
        if self.identity_check_until is None or self.session is None or now < self.next_identity_check:
            return
        if now >= self.identity_check_until:
            self.identity_check_until = None
            return
        if self.identity_check is not None and self.identity_check.is_alive():
            return
        self.next_identity_check = now + IDENTITY_CHECK_S
        # The REST call can take seconds; the main loop must keep handling commands meanwhile.
        self.identity_check = threading.Thread(target=self._check_identity, args=(self.client, self.config),
                                               name='cloud-identity', daemon=True)
        self.identity_check.start()

    def _check_identity(self, client, config):
        from avnet.iotconnect.sdk.sdklib.dra import DeviceRestApi
        try:
            identity = DeviceRestApi(config=config.to_properties(),
                                     tls_credentials=config.to_tls_credentials()).get_identity_data()
        except Exception as exc:
            print('[cloud] feature check failed:', type(exc).__name__, flush=True)
            return
        added = []
        if client.get_kvs_client() is None and identity.vs and identity.vs.url:
            added.append('live video')
        if client.get_s3_client() is None and identity.filesystem and identity.filesystem.url:
            added.append('file upload')
        if added and client is self.client:
            print(f"[cloud] /IOTCONNECT added {' and '.join(added)} to this device; reconnecting", flush=True)
            self.refresh_wanted = True

    def check_credentials(self, now):
        """Reconnects when iotconnect.sh installs a new certificate or configuration, e.g. when the duck is
        onboarded again under another Unique ID. The SDK reads them only when it connects."""
        if self.credentials is None or now < self.next_credentials_check:
            return
        self.next_credentials_check = now + CREDENTIALS_CHECK_S
        current = cloud_settings.credentials_signature()
        if current is not None and current != self.credentials:
            print('[cloud] new /IOTCONNECT certificate or configuration; reconnecting', flush=True)
            self.credentials = current
            self.refresh_wanted = True

    def maintain_connection(self):
        now = self.clock()
        self.check_credentials(now)
        if self.refresh_wanted:
            # A reconnect ends the session, which cancels any cloud motion. It happens at most once per feature.
            self.refresh_wanted = False
        elif self.client is not None and (self.client.is_connected() or self.disconnected_since is None
                                          or now - self.disconnected_since < RETRY_PERIOD_S):
            return  # paho reconnects by itself; only rebuild the client after a long outage
        elif now < self.next_attempt:
            return
        self._teardown()
        try:
            self.connect()
        except Exception as exc:
            self._teardown()
            self.state, self.last_error = 'error', f'{type(exc).__name__}: {exc}'[:300]
            print('[cloud] connect failed:', self.last_error, flush=True)

    # -- commands -----------------------------------------------------------
    def run_command(self, msg):
        print(f'[cloud] command: {msg.command_raw}', flush=True)
        is_ok, message = False, ''
        args, command_id, sent_at = split_tag(msg.command_args)
        if command_id is not None:
            if command_id in self.recent_ids:
                self._finish(msg, True, 'already received')
                return
            age = self.wall() - sent_at
            if TAGGED_COMMAND_MAX_AGE_S < age < CLOCK_SANITY_S:
                # Not remembered: the dashboard's re-send, with a fresh time, still runs.
                self._finish(msg, False, f'expired: /IOTCONNECT delivered it {age:.0f} s after it was sent')
                return
            self.recent_ids.append(command_id)
        try:
            operation, value = translate(msg.command_name, args)
            if operation in ('media', 'snapshot'):
                if not self.media_lock.acquire(blocking=False):
                    raise CommandError('busy: the previous camera or speaker command is still running')
                threading.Thread(target=self._media_command, args=(msg, operation, value),
                                 name='cloud-media', daemon=True).start()
                return
            if operation == 'action':
                result = self.motion('/cloud/action', dict(value, session=self.session, issued_at=time.monotonic()))
                is_ok, message = result.get('status') not in FAILED_RESULTS, describe_result(result)
            elif operation == 'quack':
                # Playback can take seconds. It must not hold up a stop queued behind it.
                threading.Thread(target=self._quack, args=(value,), name='cloud-quack', daemon=True).start()
                is_ok, message = True, f'playing {value}'
            else:
                is_ok, message = True, self.summary()
        except (CommandError, ValueError, OSError) as exc:
            message = str(exc)
        self._finish(msg, is_ok, message)

    def _finish(self, msg, is_ok, message):
        raw = msg.command_raw
        tag = (msg.command_args or [''])[-1]
        if split_tag([tag])[1] is not None and len(raw) > 100:
            # Keep the tag when a long "say" is shortened: the dashboard looks for it in telemetry.
            raw = raw[:99 - len(tag)] + ' ' + tag
        self.last_command = raw[:100]
        self.last_result = f"{'ok' if is_ok else 'failed'}: {message}"[:200]
        self.next_telemetry = min(self.next_telemetry, self.clock() + TELEMETRY_AFTER_COMMAND_S)
        print(f"[cloud] {'ok' if is_ok else 'failed'}: {message}", flush=True)
        if msg.ack_id is not None and self.client is not None:
            from avnet.iotconnect.sdk.sdklib.mqtt import C2dAck
            self.client.send_command_ack(msg, C2dAck.CMD_SUCCESS_WITH_ACK if is_ok else C2dAck.CMD_FAILED,
                                         message[:250])

    def _media_command(self, msg, operation, value):
        is_ok, message = False, ''
        try:
            if operation == 'snapshot':
                message = self._snapshot()
            else:
                kind, argument = value
                if kind == 'light':
                    self.media.set_light(argument)
                    message = f"camera light {'on' if argument else 'off'}"
                elif kind == 'volume':
                    self.media.set_volume(argument)
                    message = f'volume {argument}'
                else:
                    volume = (self.media.status().get('audio') or {}).get('volume')
                    self.media.say(argument, volume if isinstance(volume, int) else DEFAULT_SAY_VOLUME)
                    message = 'speaking'
            is_ok = True
        except (MediaError, ValueError, OSError) as exc:
            message = str(exc)
        except Exception as exc:
            message = f'{type(exc).__name__}: {exc}'
        finally:
            self.media_lock.release()
        self._finish(msg, is_ok, message)

    def _snapshot(self):
        """Uploads one camera frame to the device's /IOTCONNECT file storage (Telemetry Files)."""
        from avnet.iotconnect.sdk.sdklib.error import NotSupportedError
        now = self.clock()
        if self.last_snapshot_at is not None and now - self.last_snapshot_at < SNAPSHOT_MIN_INTERVAL_S:
            raise MediaError(f'wait {SNAPSHOT_MIN_INTERVAL_S:g} s between snapshots')
        client = self.client
        if client is None or self.session is None:
            raise MediaError('not connected')
        jpeg = self.media.snapshot()
        name = datetime.now(timezone.utc).strftime('snapshot-%Y%m%dT%H%M%SZ.jpg')
        with tempfile.TemporaryDirectory(prefix='duck-snapshot-') as folder:
            path = os.path.join(folder, name)
            with open(path, 'wb') as file:
                file.write(jpeg)
            try:
                client.s3_upload(path, custom_values={'cf': 'snapshot'}, relative_upload_path=f'snapshots/{name}')
            except NotSupportedError as exc:
                # Look again soon, in case /IOTCONNECT added file storage after this connection.
                self.identity_check_until = max(self.identity_check_until or 0., now + IDENTITY_CHECK_S)
                self.next_identity_check = now
                raise MediaError('file upload unavailable: ' + str(exc)[:120]
                                 + '. If the device is new, try again in a minute.') from None
        self.last_snapshot, self.last_snapshot_at = name, now
        return f'uploaded {name} ({len(jpeg) // 1024} KB)'

    def _quack(self, kind):
        try:
            request(self.voice_port, self.token, '/duck-call', {'kind': kind}, timeout=12)
        except (OSError, ValueError) as exc:
            print('[cloud] quack failed:', exc, flush=True)

    # -- telemetry ----------------------------------------------------------
    def telemetry(self):
        state = self.motion('/state')
        try:
            voice = request(self.voice_port, self.token, '/status', timeout=.4)
        except (OSError, ValueError):
            voice = dict(state='unavailable')
        try:
            media = self.media.status()
        except MediaError:
            media = None
        motion, control = state['motion'], state['control']
        return cloud_telemetry.build(motion, control, motion.get('obstacle_avoidance') or {}, voice,
                                     last_command=self.last_command, last_result=self.last_result,
                                     uptime_s=self.clock() - self.started,
                                     version=self.version, cpu_temp_c=cloud_telemetry.cpu_temperature_c(),
                                     media=media, snapshot=self.last_snapshot,
                                     video=self.video.describe() if self.client is not None
                                     and self.client.get_kvs_client() is not None else None)

    def summary(self):
        values = self.telemetry()
        return ', '.join(f'{key} {values[key]}' for key in ('posture', 'mode', 'action', 'owner', 'battery_v',
                                                             'tilt_deg', 'servos_online', 'tof_mm', 'cloud_motion')
                         if values.get(key) not in (None, ''))

    def send_telemetry(self):
        now = self.clock()
        if self.session is None or now < self.next_telemetry:
            return
        self.next_telemetry = now + TELEMETRY_PERIOD_S
        try:
            self.client.send_telemetry(self.telemetry())
            self.last_telemetry = now
        except Exception as exc:
            print('[cloud] telemetry failed:', type(exc).__name__, exc, flush=True)

    # -- loops ----------------------------------------------------------------
    def heartbeat_loop(self):
        while not self.stop_event.wait(HEARTBEAT_PERIOD_S):
            try:
                self.motion('/cloud/heartbeat', {'session': self.session}, timeout=.5)
            except (OSError, ValueError):
                pass

    def run(self, parent_pid=None):
        threading.Thread(target=self.heartbeat_loop, name='cloud-heartbeat', daemon=True).start()
        while not self.stop_event.is_set():
            if parent_pid and os.getppid() != parent_pid:
                print('[cloud] motion process exited', flush=True)
                break
            self.maintain_connection()
            self.check_identity()
            try:
                self.run_command(self.commands.get(timeout=.1))
            except queue.Empty:
                pass
            self.send_telemetry()
        self.stop_event.set()
        self._teardown()


def main():
    token = os.environ['DUCK_IPC_TOKEN']
    link = CloudLink(token, int(os.environ.get('DUCK_MOTION_PORT', 9531)), int(os.environ.get('DUCK_VOICE_PORT', 9530)))

    def dispatch(method, path, body):
        if (method, path) != ('GET', '/status'):
            raise ValueError('Unknown cloud IPC route')
        return link.status()

    status_server = JsonServer(int(os.environ.get('DUCK_CLOUD_PORT', 9532)), token, dispatch)
    status_server.start()
    try:
        link.run(int(os.environ.get('DUCK_PARENT_PID', 0)) or None)
    finally:
        status_server.close()


if __name__ == '__main__':
    main()
