# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.

"""/IOTCONNECT child of the motion process. Has no Bridge access, only the authenticated loopback IPC.

Commands arrive on the MQTT client's thread and are queued for the main loop, which turns each one into a
MotionAccess action (cloud_commands.py) and acknowledges it with the result.
A heartbeat carries one session number per MQTT connection. When the connection drops, the heartbeat reports
no session, and MotionAccess cancels the cloud's running and queued actions within a second.
Telemetry (cloud_telemetry.py) is sent every TELEMETRY_PERIOD_S, and shortly after each command.
"""
import os
import queue
import sys
import threading
import time

sys.dont_write_bytecode = True

from app_paths import ROOT
from cloud_commands import CommandError, describe_result, translate
import cloud_settings
import cloud_telemetry
from local_ipc import JsonServer, request

TELEMETRY_PERIOD_S = 5.
TELEMETRY_AFTER_COMMAND_S = 1.5
HEARTBEAT_PERIOD_S = .25
RETRY_PERIOD_S = 30.
UNPROVISIONED_CHECK_S = 10.
FAILED_RESULTS = ('blocked', 'paused')


class CloudLink:
    def __init__(self, token, motion_port, voice_port, clock=time.monotonic):
        self.token, self.motion_port, self.voice_port = token, motion_port, voice_port
        self.clock = clock
        self.started = clock()
        self.commands = queue.Queue()
        self.client = None
        self.session = None
        self.state = 'starting'
        self.last_error = ''
        self.last_command = ''
        self.last_result = ''
        self.duid = None
        self.next_attempt = 0.
        self.disconnected_since = None
        self.next_telemetry = 0.
        self.last_telemetry = None
        self.stop_event = threading.Event()
        try:
            self.version = (ROOT / 'version.txt').read_text().strip()
        except OSError:
            self.version = ''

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
        client, self.client, self.session = self.client, None, None
        if client is not None:
            try:
                client.disconnect()
                client.mqtt.loop_stop()
            except Exception as exc:
                print('[cloud] disconnect:', type(exc).__name__, flush=True)

    def connect(self):
        from avnet.iotconnect.sdk.lite import Callbacks, Client, ClientSettings, DeviceConfig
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
        self.duid = config.duid
        client = Client(config=config,
                        callbacks=Callbacks(command_cb=self.commands.put, disconnected_cb=self._on_disconnect),
                        settings=ClientSettings(verbose=False, connect_timeout_secs=15, connect_tries=2))
        self.client = client
        client.mqtt.on_connect = self._on_connect(client.mqtt.on_connect)
        client.connect()
        if not client.is_connected():
            self.state = 'disconnected'
            self.disconnected_since = self.clock()

    def maintain_connection(self):
        now = self.clock()
        if self.client is not None and (self.client.is_connected() or self.disconnected_since is None
                                        or now - self.disconnected_since < RETRY_PERIOD_S):
            return  # paho reconnects by itself; only rebuild the client after a long outage
        if now < self.next_attempt:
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
        try:
            operation, value = translate(msg.command_name, msg.command_args)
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
        self.last_command = msg.command_raw[:100]
        self.last_result = f"{'ok' if is_ok else 'failed'}: {message}"[:200]
        self.next_telemetry = min(self.next_telemetry, self.clock() + TELEMETRY_AFTER_COMMAND_S)
        print(f"[cloud] {'ok' if is_ok else 'failed'}: {message}", flush=True)
        if msg.ack_id is not None and self.client is not None:
            from avnet.iotconnect.sdk.sdklib.mqtt import C2dAck
            self.client.send_command_ack(msg, C2dAck.CMD_SUCCESS_WITH_ACK if is_ok else C2dAck.CMD_FAILED,
                                         message[:250])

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
        motion, control = state['motion'], state['control']
        return cloud_telemetry.build(motion, control, motion.get('obstacle_avoidance') or {}, voice,
                                     last_command=self.last_command, last_result=self.last_result,
                                     uptime_s=self.clock() - self.started,
                                     version=self.version, cpu_temp_c=cloud_telemetry.cpu_temperature_c())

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
