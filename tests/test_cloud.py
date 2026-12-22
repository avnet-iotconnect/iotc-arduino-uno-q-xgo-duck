# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.

"""/IOTCONNECT cloud control: command translation, telemetry, MotionAccess arbitration and acks."""
import json
import math
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'python'))
sys.path.insert(0, str(ROOT / 'tests'))
import cloud_commands
from cloud_commands import CommandError, translate
import cloud_media
from cloud_media import MediaError
import cloud_process
import cloud_settings
import cloud_telemetry
import cloud_video
from motion_access import LOCAL_OWNS_MOTION
import test_voice_motion as voice_tests


class CommandTranslationTest(unittest.TestCase):
    def test_travel_commands_scale_speed_and_default_duration(self):
        self.assertEqual(translate('forward', []), ('action', dict(kind='move', twist=[.1, 0., 0.], duration=2.)))
        self.assertEqual(translate('backward', ['100', '3']),
                         ('action', dict(kind='move', twist=[-.18, 0., 0.], duration=3.)))
        self.assertEqual(translate('right', ['50'])[1]['twist'], [0., -.15, 0.])
        self.assertEqual(translate('turn-left', ['40', '1.5']),
                         ('action', dict(kind='turn', twist=[0., 0., .4], duration=1.5)))

    def test_simple_actions_and_presets(self):
        self.assertEqual(translate('STOP', []), ('action', dict(kind='stop')))
        self.assertEqual(translate('torque-off', []), ('action', dict(kind='torque_off')))
        self.assertEqual(translate('kick', ['left']), ('action', dict(kind='left_kick')))
        self.assertEqual(translate('walking-mode', ['roller']), ('action', dict(kind='walking_mode', walking_mode='roller')))
        self.assertEqual(translate('place', []), ('action', dict(kind='place')))
        self.assertEqual(translate('tumble', []), ('action', dict(kind='roulade')))
        self.assertEqual(translate('mouth', ['20']), ('action', dict(kind='mouth', mouth=20.)))
        self.assertEqual(translate('quack', ['greet']), ('quack', 'greet'))
        self.assertEqual(translate('status', []), ('status', None))
        self.assertEqual(translate('snapshot', []), ('snapshot', None))
        self.assertEqual(translate('say', ['Hello,', 'I', 'am', 'Duck.']), ('media', ('say', 'Hello, I am Duck.')))
        self.assertEqual(translate('volume', ['65.4']), ('media', ('volume', 65)))
        self.assertEqual(translate('light', ['off']), ('media', ('light', False)))
        head = translate('look', ['left'])[1]['head']
        self.assertEqual(head[:2] + head[3:], [None, None, None])
        self.assertAlmostEqual(head[2], .2967, places=3)

    def test_head_keeps_unspecified_axes_in_radians(self):
        _, body = translate('head', ['_', '10', '-', '-28'])
        self.assertIsNone(body['head'][0])
        self.assertAlmostEqual(body['head'][1], math.radians(10))
        self.assertIsNone(body['head'][2])
        self.assertAlmostEqual(body['head'][3], math.radians(-28))

    def test_invalid_commands_report_usage(self):
        for name, args in (('forward', ['101']), ('forward', ['50', '11']), ('forward', ['fast']),
                           ('move', ['.3', '0', '0']), ('head', ['_', '_', '_', '_']), ('head', ['40', '_', '_', '_']),
                           ('kick', []), ('stand', ['now']), ('mouth', ['nan']), ('quack', ['moo']),
                           ('say', []), ('say', ['x' * 201]), ('volume', ['101']), ('volume', []),
                           ('light', ['dim']), ('snapshot', ['now'])):
            with self.subTest(name=name, args=args), self.assertRaises(CommandError) as raised:
                translate(name, args)
            self.assertIn('Usage: ', str(raised.exception))
        with self.assertRaisesRegex(CommandError, 'unknown command'):
            translate('fly', [])

    def test_result_description(self):
        self.assertEqual(cloud_commands.describe_result(dict(status='accepted')), 'accepted')
        self.assertEqual(cloud_commands.describe_result(dict(status='queued', queue_position=2)), 'queued at position 2')
        self.assertEqual(cloud_commands.describe_result(dict(status='blocked', reason='obstacle')), 'blocked: obstacle')


class TelemetryTest(unittest.TestCase):
    def motion(self, **changes):
        return dict(dict(mode='policy', enabled=True, recovery=dict(phase='walk', angle_deg=3.14159),
                         sitstand=dict(phase='idle'), command=[0., 0., 0.], input_source='web',
                         battery=dict(voltage_v=8.123, low=False), feedback_hz=99.87, feedback_age_ms=4,
                         missing_joint_ids=[21], imu_ok=True, roller=dict(enabled=False)), **changes)

    def test_build_flattens_state(self):
        values = cloud_telemetry.build(self.motion(), dict(cloud_motion_enabled=True, action=None),
                                       dict(available=True, front_distance_mm=412.6), dict(state='idle'),
                                       last_command='forward 50', last_result='ok: accepted', uptime_s=12.7, version='0.3.6',
                                       cpu_temp_c=51.5)
        self.assertEqual(values, dict(posture='standing', mode='policy', action='', owner='web', cmd='forward 50',
                                      cmd_result='ok: accepted',
                                      battery_v=8.12, battery_low=0, tilt_deg=3.1, servos_online=14, missing_ids='21',
                                      feedback_hz=99.9, imu_ok=1, tof_mm=412, roller=0, cloud_motion=1, voice='idle',
                                      cpu_temp_c=51.5, version='0.3.6', up=12))

    def test_unknown_readings_are_left_out_and_queue_owner_is_named(self):
        motion = self.motion(input_source='voice', battery=dict(voltage_v=None), feedback_age_ms=None)
        values = cloud_telemetry.build(motion, dict(queue_origin='cloud', action=dict(kind='move', state='running')),
                                       dict(available=False), {}, last_command='', uptime_s=0, version='')
        self.assertNotIn('battery_v', values)
        self.assertNotIn('tof_mm', values)
        self.assertNotIn('cpu_temp_c', values)
        self.assertEqual((values['owner'], values['posture'], values['servos_online']), ('cloud', 'walking', 0))

    def test_posture(self):
        posture = lambda **changes: cloud_telemetry.posture(self.motion(**changes), {})
        self.assertEqual(posture(mode='off'), 'torque-off')
        self.assertEqual(posture(mode='hold'), 'default-pose')
        self.assertEqual(posture(mode='calibrate'), 'setup')
        self.assertEqual(posture(recovery=dict(phase='getup')), 'recovering')
        self.assertEqual(posture(sitstand=dict(phase='sit')), 'sitting')
        self.assertEqual(posture(command=[.1, 0, 0]), 'walking')


class TemplateTest(unittest.TestCase):
    def test_template_matches_commands_and_telemetry(self):
        template = json.loads((ROOT / 'cloud/templates/xgoduck-template.json').read_text())
        self.assertEqual(template['code'], 'xgoduck')
        self.assertEqual([c['command'] for c in template['commands']], list(cloud_commands.USAGE))
        motion = TelemetryTest.motion(None)
        values = cloud_telemetry.build(motion, dict(cloud_motion_enabled=True, action=dict(kind='move', state='running')),
                                       dict(available=True, front_distance_mm=1), dict(state='idle'),
                                       last_command='x', uptime_s=1, version='1', cpu_temp_c=1.,
                                       media=MediaTelemetryTest.STATUS, snapshot='snapshot-1.jpg', video='live 1')
        attributes = {a['name']: a['type'] for a in template['attributes']}
        self.assertEqual(set(values), set(attributes))
        kinds = dict(STRING=str, INTEGER=int, DECIMAL=float)
        for name, value in values.items():
            with self.subTest(name=name):
                self.assertIsInstance(value, kinds[attributes[name]])


class CloudSettingsTest(unittest.TestCase):
    def test_motion_switch_persists_and_defaults_on(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'iotconnect/settings.json'
            self.assertTrue(cloud_settings.CloudSettings(path).motion_enabled())
            cloud_settings.CloudSettings(path).set_motion_enabled(False)
            self.assertFalse(cloud_settings.CloudSettings(path).motion_enabled())
            with self.assertRaises(ValueError):
                cloud_settings.CloudSettings(path).set_motion_enabled('no')
            self.assertFalse(cloud_settings.is_provisioned(Path(directory)))


class CloudMotionTest(unittest.TestCase):
    setUp_voice = voice_tests.VoiceMotionTest.setUp
    with_ready_model = voice_tests.VoiceMotionTest.with_ready_model

    def setUp(self):
        self.cloud_on, self.voice_live, self.cloud_session = True, True, None
        self.setUp_voice()
        self.access.cloud_allowed = lambda: self.cloud_on
        self.cloud_session = 5
        self.access.cloud_heartbeat(self.cloud_session)

    def advance(self, seconds):
        end = self.now + seconds
        while self.now < end:
            self.now = min(end, self.now + .05)
            if self.voice_live:
                self.access.heartbeat(101)
            if self.cloud_session is not None:
                self.access.cloud_heartbeat(self.cloud_session)
            self.access.tick()

    def cloud(self, **body):
        return self.access.start_action(**dict(dict(kind='move', twist=[.08, 0, 0], duration=2, session=5),
                                                origin='cloud', **body))

    def test_cloud_action_needs_its_own_live_session(self):
        with self.assertRaisesRegex(ValueError, 'cloud session ended'):
            self.cloud(session=101)
        self.assertEqual(self.cloud()['status'], 'accepted')
        self.assertEqual(self.access.queue_origin, 'cloud')
        self.assertEqual(self.c.input_source, 'voice')
        self.assertEqual(self.access.action['origin'], 'cloud')
        self.assertEqual(self.access.state()['queue_origin'], 'cloud')

    def test_cloud_action_runs_without_a_voice_session(self):
        self.voice_live = False
        self.access.heartbeat(None)
        self.advance(1.)
        self.assertEqual(self.cloud()['status'], 'accepted')
        self.advance(1.)
        self.assertEqual(self.access.action['state'], 'running')
        self.assertEqual(self.c.twist[0], .08)
        self.advance(1.1)
        self.assertEqual(self.access.action['state'], 'completed')
        self.assertEqual(self.c.twist, [0, 0, 0])
        self.assertIsNone(self.access.queue_origin)
        self.assertEqual(self.c.input_source, 'web')

    def test_voice_session_change_leaves_cloud_actions_alone(self):
        self.cloud()
        self.access.heartbeat(102)
        self.assertEqual(self.access.action['state'], 'running')

    def test_disconnect_cancels_cloud_actions(self):
        self.cloud()
        self.cloud(duration=1)
        self.cloud_session = None
        self.access.cloud_heartbeat(None)
        self.assertEqual(self.access.action['state'], 'cancelled')
        self.assertFalse(self.access.pending)
        self.assertEqual(self.c.twist, [0, 0, 0])
        with self.assertRaisesRegex(ValueError, 'cloud session ended'):
            self.cloud()
        self.assertEqual(self.access.cloud_heartbeat(5), {'ok': False, 'reason': 'cloud session ended'})

    def test_stale_heartbeat_cancels_cloud_actions(self):
        self.cloud()
        self.cloud_session = None
        self.advance(1.)
        self.assertEqual(self.access.action['state'], 'cancelled')
        self.assertEqual(self.access.action['reason'], 'cloud unavailable')

    def test_local_switch_blocks_motion_but_not_stop(self):
        self.cloud_on = False
        with self.assertRaisesRegex(ValueError, 'Cloud motion is turned off'):
            self.cloud()
        self.assertEqual(self.cloud(kind='stop')['status'], 'completed')

    def test_switching_off_mid_action_cancels_it(self):
        self.cloud()
        self.cloud_on = False
        self.advance(.1)
        self.assertEqual(self.access.action['state'], 'cancelled')
        self.assertEqual(self.c.twist, [0, 0, 0])

    def test_local_control_owns_motion(self):
        self.access.gamepad = SimpleNamespace(enabled=True, wait_for_neutral=False)
        with self.assertRaises(ValueError) as raised:
            self.cloud()
        self.assertEqual(str(raised.exception), LOCAL_OWNS_MOTION)
        self.access.gamepad = None
        self.access.cockpit_driver, self.access.cockpit_deadline = 'a' * 24, self.now + .3
        with self.assertRaises(ValueError):
            self.cloud()
        self.assertEqual(self.cloud(kind='stop')['status'], 'completed')
        self.assertIsNone(self.access.cockpit_driver)

    def test_newest_origin_takes_over_the_queue(self):
        self.access.start_action(kind='move', twist=[.08, 0, 0], duration=2, session=101)
        self.access.start_action(kind='turn', twist=[0, 0, .5], duration=2, session=101)
        self.assertEqual(self.access.queue_origin, 'voice')
        self.assertEqual(self.cloud(kind='turn', twist=[0, 0, -.5])['status'], 'accepted')
        self.assertEqual(self.access.queue_origin, 'cloud')
        self.assertFalse(self.access.pending)
        self.assertEqual([job['state'] for job in list(self.access.recent_actions)[-2:]], ['cancelled', 'cancelled'])
        self.assertEqual(self.c.twist[2], -.25 if self.c.roller_mode else -.5)

    def test_cloud_turn_is_clamped_in_roller_mode(self):
        self.c.roller_mode = True
        self.cloud(kind='turn', twist=[0, 0, 1.])
        self.assertEqual(self.access.action['command_twist'], [0., 0., .25])

    def test_remote_flag_is_voice_only(self):
        with self.assertRaises(ValueError):
            self.cloud(remote=True, controller_id='abcdefgh', sequence=1)


class CloudLinkTest(unittest.TestCase):
    def setUp(self):
        self.link = cloud_process.CloudLink('token', 1, 2, clock=lambda: 50.)
        self.link.session = 7
        self.link.client = Mock()
        self.requests = []

    def run_command(self, raw, reply):
        def fake_request(port, token, path, body=None, timeout=1.):
            self.requests.append((port, path, body))
            if isinstance(reply, Exception):
                raise reply
            return reply
        name, *args = raw.split()
        msg = SimpleNamespace(command_name=name, command_args=args, command_raw=raw, ack_id='ack-1')
        with patch.object(cloud_process, 'request', fake_request):
            self.link.run_command(msg)
        return self.link.client.send_command_ack.call_args.args

    def test_accepted_action_is_acknowledged_as_success(self):
        msg, status, text = self.run_command('forward 50 3', dict(status='accepted', action_id='x'))
        self.assertEqual((status, text), (2, 'accepted'))
        port, path, body = self.requests[0]
        self.assertEqual((port, path, body['session'], body['kind'], body['twist']), (1, '/cloud/action', 7, 'move', [.1, 0., 0.]))
        self.assertEqual(self.link.last_command, 'forward 50 3')
        self.assertEqual(self.link.last_result, 'ok: accepted')

    def test_blocked_and_rejected_actions_are_acknowledged_as_failures(self):
        self.assertEqual(self.run_command('forward', dict(status='blocked', reason='obstacle'))[1:], (1, 'blocked: obstacle'))
        self.assertEqual(self.run_command('stand', ValueError('Motion not ready.'))[1:], (1, 'Motion not ready.'))
        status, text = self.run_command('forward 200', {})[1:]
        self.assertEqual(status, 1)
        self.assertIn('Usage: forward', text)

    def test_new_credentials_trigger_a_reconnect(self):
        now = [100.]
        self.link.clock = lambda: now[0]
        self.link.credentials = ((1, 10), (1, 20), (1, 30))
        signature = [self.link.credentials]
        with patch.object(cloud_process.cloud_settings, 'credentials_signature', lambda: signature[0]), \
                patch('builtins.print'):
            self.link.check_credentials(now[0])
            self.assertFalse(self.link.refresh_wanted)
            signature[0] = ((2, 11), (1, 20), (1, 30))  # iotconnect.sh installed a new configuration
            self.link.check_credentials(now[0] + 1)  # checked at most every CREDENTIALS_CHECK_S
            self.assertFalse(self.link.refresh_wanted)
            self.link.check_credentials(now[0] + cloud_process.CREDENTIALS_CHECK_S)
            self.assertTrue(self.link.refresh_wanted)
            self.assertEqual(self.link.credentials, signature[0])

    def test_a_missing_file_is_not_a_change(self):
        self.link.credentials = ((1, 10), (1, 20), (1, 30))
        with patch.object(cloud_process.cloud_settings, 'credentials_signature', lambda: None):
            self.link.check_credentials(100.)
        self.assertFalse(self.link.refresh_wanted)

    def test_credentials_signature_follows_the_files(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.assertIsNone(cloud_process.cloud_settings.credentials_signature(d))
            for name in ('iotcDeviceConfig.json', 'device-cert.pem', 'device-pkey.pem'):
                (d / name).write_text('a')
            first = cloud_process.cloud_settings.credentials_signature(d)
            (d / 'iotcDeviceConfig.json').write_text('{"uid": "ARNOLD"}')
            self.assertNotEqual(cloud_process.cloud_settings.credentials_signature(d), first)

    def test_every_reconnect_resubscribes_and_starts_a_new_session(self):
        original = Mock()
        self.link.client._identity_data.topics.c2d = 'devices/duck/c2d'
        on_connect = self.link._on_connect(original)
        mqttc = Mock()
        sessions = []
        for _ in range(2):
            on_connect(mqttc, None, {}, SimpleNamespace(is_failure=False), None)
            sessions.append(self.link.session)
        self.assertEqual(mqttc.subscribe.call_count, 2)
        mqttc.subscribe.assert_called_with('devices/duck/c2d', qos=1)
        self.assertLess(sessions[0], sessions[1])
        self.link._on_disconnect('lost', False)
        self.assertIsNone(self.link.session)
        on_connect(mqttc, None, {}, SimpleNamespace(is_failure=True), None)
        self.assertIsNone(self.link.session)
        self.assertEqual(original.call_count, 3)

    def test_unprovisioned_link_waits_without_importing_credentials(self):
        self.link.client = None
        with patch.object(cloud_settings, 'is_provisioned', return_value=False):
            self.link.maintain_connection()
        self.assertEqual(self.link.state, 'unprovisioned')
        self.assertIsNone(self.link.client)

    def test_tagged_command_runs_once(self):
        self.link.wall = lambda: 1766089001.
        tag = '#k3j9x2ab@1766089000123'
        self.assertEqual(self.run_command('forward 50 3 ' + tag, dict(status='accepted'))[1:], (2, 'accepted'))
        self.assertEqual(self.requests[0][2]['twist'], [.1, 0., 0.])  # the tag isn't an argument
        self.assertEqual(self.link.last_command, 'forward 50 3 ' + tag)
        # The dashboard's re-send, or the late original: acknowledged, not run again.
        self.assertEqual(self.run_command('forward 50 3 #k3j9x2ab@1766089003000', {})[1:], (2, 'already received'))
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.run_command('stop #other123@1766089000500', dict(status='completed'))[1:],
                         (2, 'completed'))
        self.assertEqual(len(self.requests), 2)

    def test_late_tagged_command_expires_but_its_resend_runs(self):
        self.link.wall = lambda: 1766089027.
        status, text = self.run_command('forward 50 2 #late1234@1766089000000', {})[1:]
        self.assertEqual(status, 1)
        self.assertIn('expired', text)
        self.assertEqual(self.requests, [])
        self.assertEqual(self.run_command('forward 50 2 #late1234@1766089025000', dict(status='accepted'))[1:],
                         (2, 'accepted'))
        self.assertEqual(len(self.requests), 1)

    def test_tag_age_is_ignored_when_the_clock_is_far_off(self):
        self.link.wall = lambda: 1766099000.
        self.assertEqual(self.run_command('stand #clock123@1766089000000', dict(status='accepted'))[1:],
                         (2, 'accepted'))

    def test_untagged_and_text_commands(self):
        self.link.wall = lambda: 1766089001.
        self.assertEqual(self.run_command('stand', dict(status='accepted'))[1:], (2, 'accepted'))
        self.assertEqual(self.run_command('stand', dict(status='accepted'))[1:], (2, 'accepted'))
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(cloud_commands.split_tag(['hello', '#1', 'there']), (['hello', '#1', 'there'], None, None))
        self.assertEqual(cloud_commands.split_tag(['hi', '#abcdef12@1766089000123']),
                         (['hi'], 'abcdef12', 1766089000.123))
        long_say = 'say ' + 'quack ' * 30 + '#saytag12@1766089000500'
        name, *args = long_say.split()
        msg = SimpleNamespace(command_name=name, command_args=args, command_raw=long_say, ack_id=None)
        self.link._finish(msg, True, 'spoken')  # what the media worker calls
        self.assertEqual(len(self.link.last_command), 100)
        self.assertTrue(self.link.last_command.endswith(' #saytag12@1766089000500'))

    def test_version_names_the_kit_and_tagged_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'version.txt').write_text('0.3.6\n')
            with patch.object(cloud_process, 'ROOT', root):
                self.assertEqual(cloud_process.app_version(), '0.3.6 (tagged commands)')
                (root / 'release.yaml').write_text('name: XGO-Duck AI\nrelease_label: 1.1.0\n')
                self.assertEqual(cloud_process.app_version(), '1.1.0 (runtime 0.3.6, tagged commands)')
        # The dashboard looks for this exact text before it tags commands.
        self.assertIn('/tagged commands/.test(', (ROOT / 'cloud/dashboard/dashboard.html').read_text())

    def test_quack_does_not_block_the_command_loop(self):
        with patch.object(cloud_process.threading, 'Thread') as thread:
            self.assertEqual(self.run_command('quack greet', {})[1:], (2, 'playing greet'))
        thread.return_value.start.assert_called_once()


class MediaTelemetryTest(unittest.TestCase):
    STATUS = dict(camera=dict(available=True, running=True, ready=True, frames=40, fps=9.8,
                              light=dict(supported=True, enabled=False, error='')),
                  audio=dict(available=True, volume=65, state='idle'))

    def test_summary(self):
        self.assertEqual(cloud_media.summarize(self.STATUS),
                         dict(camera_ok=1, camera_on=1, camera_fps=9.8, camera_light=0, audio_ok=1, volume=65,
                              audio_state='idle'))
        # No camera light control, no sound card: those readings are left out.
        bare = dict(camera=dict(available=False, light=dict(supported=False)), audio=dict(available=False))
        self.assertEqual(cloud_media.summarize(bare), dict(camera_ok=0, camera_on=0, audio_ok=0, audio_state=''))

    def test_media_fields_are_left_out_when_the_service_is_down(self):
        values = cloud_telemetry.build(TelemetryTest.motion(None), {}, {}, {}, last_command='', uptime_s=0,
                                       version='', media=None)
        self.assertFalse({'camera_ok', 'audio_ok', 'snapshot', 'video'} & set(values))


class FakeMedia(cloud_media.Media):
    """Media with scripted /api replies instead of HTTP."""
    def __init__(self, statuses, frame=b'\xff\xd8jpeg'):
        super().__init__('http://media', clock=self.tick, sleep=lambda s: None)
        self.now, self.statuses, self.jpeg, self.calls = 0., list(statuses), frame, []

    def tick(self):
        self.now += .5
        return self.now

    def _call(self, method, path, body=None, timeout=None):
        self.calls.append((method, path, body))
        if path == 'status':
            status = self.statuses[0] if len(self.statuses) == 1 else self.statuses.pop(0)
            return json.dumps(status).encode(), 'application/json'
        if path == 'camera/frame':
            return self.jpeg, 'image/jpeg'
        return b'{}', 'application/json'


class MediaClientTest(unittest.TestCase):
    def camera(self, **camera):
        return dict(camera=dict(dict(available=True, running=False, ready=False, frames=0), **camera), audio={})

    def test_snapshot_starts_the_camera_and_waits_for_a_new_frame(self):
        media = FakeMedia([self.camera(), self.camera(running=True), self.camera(running=True, ready=True, frames=1)])
        self.assertEqual(media.snapshot(), b'\xff\xd8jpeg')
        self.assertIn(('POST', 'camera/start', {}), media.calls)
        # A running camera's current frame is stale: wait for the next one.
        media = FakeMedia([self.camera(running=True, ready=True, frames=7),
                           self.camera(running=True, ready=True, frames=7),
                           self.camera(running=True, ready=True, frames=8)])
        media.snapshot()
        self.assertNotIn(('POST', 'camera/start', {}), media.calls)
        self.assertEqual(sum(path == 'status' for _, path, _ in media.calls), 3)

    def test_snapshot_errors(self):
        with self.assertRaisesRegex(MediaError, 'no USB camera'):
            FakeMedia([self.camera(available=False)]).snapshot()
        with self.assertRaisesRegex(MediaError, 'no frame within'):
            FakeMedia([self.camera(running=True)]).snapshot()
        with self.assertRaisesRegex(MediaError, 'no JPEG'):
            FakeMedia([self.camera(running=True, ready=True, frames=1), self.camera(running=True, ready=True, frames=2)],
                      frame=b'<html>').snapshot()

    def test_light_and_volume_check_the_hardware_first(self):
        with self.assertRaisesRegex(MediaError, 'no light control'):
            FakeMedia([self.camera(light=dict(supported=False))]).set_light(True)
        media = FakeMedia([self.camera(light=dict(supported=True))])
        media.set_light(True)
        self.assertEqual(media.calls[-1], ('POST', 'camera/light', {'enabled': True}))
        with self.assertRaisesRegex(MediaError, 'no USB speaker'):
            FakeMedia([dict(camera={}, audio=dict(available=False))]).set_volume(50)


class CloudMediaCommandTest(unittest.TestCase):
    def setUp(self):
        self.media = Mock()
        self.media.status.return_value = dict(audio=dict(volume=40))
        self.link = cloud_process.CloudLink('token', 1, 2, clock=lambda: 50., media=self.media)
        self.link.session = 7
        self.link.client = Mock()

    def run_command(self, raw):
        name, *args = raw.split()
        msg = SimpleNamespace(command_name=name, command_args=args, command_raw=raw, ack_id='ack-1')
        with patch.object(cloud_process.threading, 'Thread',
                          side_effect=lambda target, args, **kw: SimpleNamespace(start=lambda: target(*args))):
            self.link.run_command(msg)
        return self.link.client.send_command_ack.call_args.args[1:]

    def test_media_commands_are_acknowledged_from_the_worker(self):
        self.assertEqual(self.run_command('say Hello there'), (2, 'speaking'))
        self.media.say.assert_called_once_with('Hello there', 40)
        self.assertEqual(self.run_command('volume 30'), (2, 'volume 30'))
        self.media.set_light.side_effect = MediaError('this camera has no light control')
        self.assertEqual(self.run_command('light on'), (1, 'this camera has no light control'))
        self.assertEqual(self.link.last_result, 'failed: this camera has no light control')
        self.assertFalse(self.link.media_lock.locked())

    def test_a_second_media_command_is_refused_while_one_runs(self):
        self.link.media_lock.acquire()
        status, text = self.run_command('say hi')
        self.assertEqual(status, 1)
        self.assertIn('busy', text)
        self.media.say.assert_not_called()

    def test_snapshot_uploads_to_telemetry_files_and_is_reported(self):
        self.media.snapshot.return_value = b'\xff\xd8' + b'x' * 4096
        uploaded = {}
        def upload(path, custom_values=None, relative_upload_path=None):
            uploaded.update(data=Path(path).read_bytes(), values=custom_values, path=relative_upload_path)
        self.link.client.s3_upload.side_effect = upload
        status, text = self.run_command('snapshot')
        self.assertEqual(status, 2)
        self.assertRegex(text, r'^uploaded snapshot-\d{8}T\d{6}Z\.jpg \(4 KB\)$')
        self.assertEqual(uploaded['data'], self.media.snapshot.return_value)
        self.assertEqual(uploaded['path'], 'snapshots/' + self.link.last_snapshot)
        self.assertEqual(uploaded['values'], {'cf': 'snapshot'})
        # Too soon after the last one, then refused while disconnected.
        self.assertIn('wait 2 s', self.run_command('snapshot')[1])
        self.link.last_snapshot_at, self.link.session = None, None
        self.assertEqual(self.run_command('snapshot'), (1, 'not connected'))

    def test_snapshot_without_file_support_says_so(self):
        from avnet.iotconnect.sdk.sdklib.error import NotSupportedError
        self.media.snapshot.return_value = b'\xff\xd8'
        self.link.client.s3_upload.side_effect = NotSupportedError('FS support is not enabled for this device.')
        status, text = self.run_command('snapshot')
        self.assertEqual(status, 1)
        self.assertTrue(text.startswith('file upload unavailable: FS support'))

    def test_telemetry_carries_media_snapshot_and_video(self):
        self.media.status.return_value = MediaTelemetryTest.STATUS
        self.link.last_snapshot = 'snapshot-1.jpg'
        state = dict(motion=TelemetryTest.motion(None), control={})
        with patch.object(cloud_process, 'request', side_effect=lambda port, *a, **k: state if port == 1 else {}):
            values = self.link.telemetry()
        self.assertEqual((values['camera_fps'], values['volume'], values['snapshot'], values['video']),
                         (9.8, 65, 'snapshot-1.jpg', 'off'))
        self.link.client.get_kvs_client.return_value = None  # No WebRTC stream resource
        self.media.status.side_effect = MediaError('down')
        with patch.object(cloud_process, 'request', side_effect=lambda port, *a, **k: state if port == 1 else {}):
            values = self.link.telemetry()
        self.assertFalse({'camera_ok', 'video'} & set(values))


class LateDeviceFeaturesTest(unittest.TestCase):
    """A device's video channel and file storage can appear after the duck has connected."""

    def setUp(self):
        from avnet.iotconnect.sdk.sdklib.mqtt import C2dMessage
        self.C2dMessage = C2dMessage
        self.now = 50.
        self.link = cloud_process.CloudLink('token', 1, 2, clock=lambda: self.now, media=Mock())
        self.link.session = 7
        self.link.client = Mock()
        self.link.client.is_connected.return_value = True
        self.link.video = Mock()

    def stream(self, kind):
        self.link._on_stream_message(SimpleNamespace(type=kind), {})

    def test_stream_messages_drive_the_video(self):
        kvs = self.link.client.get_kvs_client.return_value
        self.stream(self.C2dMessage.START_STREAM)
        self.link.video.on_stream_event.assert_called_with(kvs, True)
        self.stream(self.C2dMessage.STOP_STREAM)
        self.link.video.on_stream_event.assert_called_with(kvs, False)
        self.assertFalse(self.link.refresh_wanted)

    def test_start_without_stream_details_reconnects_then_starts(self):
        self.link.client.get_kvs_client.return_value = None
        self.stream(self.C2dMessage.START_STREAM)
        self.link.video.on_stream_event.assert_not_called()
        self.assertTrue(self.link.refresh_wanted and self.link.stream_wanted)
        with patch.object(self.link, 'connect') as connect, patch.object(self.link, '_teardown') as teardown:
            self.link.maintain_connection()  # even though the old connection is healthy
        teardown.assert_called_once()
        connect.assert_called_once()
        self.assertFalse(self.link.refresh_wanted)

    def test_reconnect_starts_a_requested_stream(self):
        client = Mock()
        client.is_connected.return_value = True
        client.get_kvs_client.return_value.is_auto_start.return_value = False
        self.link.stream_wanted = True
        config = SimpleNamespace(duid='duck')
        with patch.object(cloud_settings, 'is_provisioned', return_value=True), \
                patch('avnet.iotconnect.sdk.lite.DeviceConfig.from_iotc_device_config_json_file', return_value=config), \
                patch('avnet.iotconnect.sdk.lite.Client', return_value=client) as make:
            self.link.connect()
        callbacks = make.call_args.kwargs['callbacks']
        self.assertEqual(set(callbacks.generic_message_callbacks),
                         {self.C2dMessage.START_STREAM, self.C2dMessage.STOP_STREAM})
        self.link.video.on_stream_event.assert_called_once_with(client.get_kvs_client.return_value, True)
        self.assertFalse(self.link.stream_wanted)
        self.assertIsNone(self.link.identity_check_until)  # nothing missing, so no checks

    def identity(self, video=True, files=True):
        return SimpleNamespace(vs=SimpleNamespace(url='https://kvs') if video else None,
                               filesystem=SimpleNamespace(url='https://s3') if files else None)

    def check(self, identity):
        with patch('avnet.iotconnect.sdk.sdklib.dra.DeviceRestApi') as dra:
            dra.return_value.get_identity_data.return_value = identity
            self.link._check_identity(self.link.client, Mock())

    def test_identity_check_reconnects_only_for_new_features(self):
        self.link.client.get_kvs_client.return_value = None
        self.check(self.identity(video=False))
        self.assertFalse(self.link.refresh_wanted)
        self.check(self.identity(video=True))
        self.assertTrue(self.link.refresh_wanted)

    def test_identity_checks_are_periodic_and_stop_after_the_window(self):
        self.link.identity_check_until = self.now + cloud_process.IDENTITY_CHECK_WINDOW_S
        self.link.next_identity_check = self.now + cloud_process.IDENTITY_CHECK_S
        with patch.object(cloud_process.threading, 'Thread') as thread:
            thread.return_value.is_alive.return_value = False
            self.link.check_identity()
            thread.assert_not_called()
            self.now += cloud_process.IDENTITY_CHECK_S
            self.link.check_identity()
            self.link.check_identity()
            self.assertEqual(thread.return_value.start.call_count, 1)
            self.now += cloud_process.IDENTITY_CHECK_WINDOW_S
            self.link.check_identity()
            self.assertEqual(thread.return_value.start.call_count, 1)
        self.assertIsNone(self.link.identity_check_until)


class VideoStreamTest(unittest.TestCase):
    def test_region_comes_from_the_channel_arn(self):
        arn = 'arn:aws:kinesisvideo:eu-west-1:123456789012:channel/duck/1700000000000'
        self.assertEqual(cloud_video.region_from_arn(arn), 'eu-west-1')
        for bad in ('', None, 'arn:aws:s3:::bucket'):
            with self.subTest(arn=bad), self.assertRaises(ValueError):
                cloud_video.region_from_arn(bad)

    def test_portal_start_and_stop(self):
        video = cloud_video.VideoStream(Mock())
        kvs = Mock()
        kvs.is_streaming.return_value = True
        with patch.object(cloud_video.threading, 'Thread') as thread:
            thread.return_value.is_alive.return_value = False
            video.on_stream_event(kvs)
        thread.return_value.start.assert_called_once()
        self.assertEqual(video.describe(), 'starting')
        video.state, video.viewers = 'live', 2
        self.assertEqual(video.describe(), 'live 2')
        kvs.is_streaming.return_value = False
        video.on_stream_event(kvs)
        self.assertEqual(video.describe(), 'off')

    def test_missing_signaling_channel_is_reported(self):
        video = cloud_video.VideoStream(Mock())
        video.kvs = Mock()
        video.kvs.get_signaling_channel_arn.return_value = None
        try:
            import aiortc  # noqa: F401
        except ImportError:
            self.skipTest('aiortc is not installed')
        video._run()
        self.assertTrue(video.describe().startswith('error: ValueError: no signaling channel'))


if __name__ == '__main__':
    unittest.main()


class DashboardLambdaTest(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(ROOT / 'cloud/dashboard'))
        import lambda_function
        self.lf = lambda_function

    def test_telemetry_route_returns_latest_message_and_history(self):
        feed = [{'dTime': '2026-11-23T10:00:05.000Z', 'attr': {'posture': 'standing', 'battery_v': 8.1, 'tilt_deg': 2}},
                {'dTime': '2026-11-23T10:00:00.000Z', 'attr': {'posture': 'sitting', 'battery_v': 8.2}},
                {'dTime': '2026-11-23T10:00:07.000Z', 'attr': {'unrelated': 1}},
                {'dTime': '2026-11-23T10:00:06.000Z', 'attr': {'url': 'https://files/new.jpg', 'cf': 'snapshot'}},
                {'dTime': '2026-11-23T10:00:01.000Z', 'attr': {'url': 'https://files/old.jpg', 'cf': 'snapshot'}},
                {'dTime': '2026-11-23T10:00:08.000Z', 'attr': {'url': 'snapshots/relative.jpg'}}]
        client = Mock(urls={'telemetryBaseUrl': 'https://t'})
        client._req.return_value = {'data': feed}
        stamp, latest, history, snapshot = self.lf.telemetry_window(client, 'guid', 'duck-1')
        self.assertEqual(snapshot, 'https://files/new.jpg')  # Relative paths can't be shown
        self.assertEqual(stamp, '2026-11-23T10:00:05.000Z')
        self.assertEqual(latest['posture'], 'standing')
        blank = dict(tof_mm=None, cmd=None, cmd_result=None)
        self.assertEqual(history, [dict(blank, t='2026-11-23T10:00:00.000Z', battery_v=8.2, tilt_deg=None),
                                   dict(blank, t='2026-11-23T10:00:05.000Z', battery_v=8.1, tilt_deg=2)])
        self.assertIn('/Telemetry/attribute-history/device/duck-1/from/', client._req.call_args.args[1])

    def test_routes_need_a_session_and_point_to_the_page(self):
        event = lambda method, path, headers=None: {'requestContext': {'http': {'method': method, 'path': path}},
                                                    'headers': headers or {}, 'body': ''}
        denied = self.lf.lambda_handler(event('GET', '/api/dash/bootstrap'), None)
        self.assertEqual(denied['statusCode'], 401)
        self.assertEqual(denied['headers']['Access-Control-Allow-Origin'], '*')  # the page is on another origin
        preflight = self.lf.lambda_handler(event('OPTIONS', '/api/dash/login'), None)
        self.assertEqual(preflight['statusCode'], 200)
        self.assertIn('X-Iotc-Solution-Key', preflight['headers']['Access-Control-Allow-Headers'])
        page = self.lf.lambda_handler(event('GET', '/'), None)
        self.assertEqual(page['statusCode'], 302)
        self.assertEqual(page['headers']['Location'], 'https://avnet-iotconnect.github.io/iotc-arduino-uno-q-xgo-duck/')
        self.assertEqual(self.lf.TEMPLATE_CODE, 'xgoduck')

    def test_command_gets_a_delivery_tag_stamped_by_the_backend(self):
        def command(body):
            event = {'requestContext': {'http': {'method': 'POST', 'path': '/api/dash/command'}},
                     'headers': {'Authorization': 'Bearer t', 'X-Iotc-Solution-Key': 'k', 'X-Iotc-Env': 'poc'},
                     'body': json.dumps(body)}
            client = Mock(urls={'deviceBaseUrl': 'https://d'})
            with patch.object(self.lf, 'iotc_client', return_value=client), patch('builtins.print'), \
                    patch.object(self.lf.time, 'time', return_value=1766089000.1234):
                out = self.lf.lambda_handler(event, None)
            sent = client._req.call_args.kwargs['body']['parameterValue'] if client._req.called else None
            return out['statusCode'], sent, json.loads(out['body']).get('tagged')
        base = dict(deviceGuid='D', commandGuid='C')
        self.assertEqual(command(dict(base, value='50 2', cmdId='k3j9x2ab')), (200, '50 2 #k3j9x2ab@1766089000123', True))
        self.assertEqual(command(dict(base, value='', cmdId='k3j9x2ab')), (200, '#k3j9x2ab@1766089000123', True))
        self.assertEqual(command(dict(base, value='50 2')), (200, '50 2', False))  # older pages and ducks: no tag
        self.assertEqual(command(dict(base, value='', cmdId='bad id!'))[0], 400)
        # The tag the backend writes is exactly what the duck strips.
        self.assertEqual(cloud_commands.split_tag('50 2 #k3j9x2ab@1766089000123'.split()),
                         (['50', '2'], 'k3j9x2ab', 1766089000.123))

    def test_page_calls_the_deployed_api(self):
        page = (ROOT / 'cloud/dashboard/dashboard.html').read_text()
        self.assertRegex(page, r'const API_BASE="https://[a-z0-9]+\.execute-api\.[a-z0-9-]+\.amazonaws\.com/";')
        self.assertIn('fetch(API_BASE+"api/dash/"+p,o)', page)
        self.assertNotIn('fetch("api/', page)
