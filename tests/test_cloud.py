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
import cloud_process
import cloud_settings
import cloud_telemetry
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
                           ('kick', []), ('stand', ['now']), ('mouth', ['nan']), ('quack', ['moo'])):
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
                                       last_command='x', uptime_s=1, version='1', cpu_temp_c=1.)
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

    def test_quack_does_not_block_the_command_loop(self):
        with patch.object(cloud_process.threading, 'Thread') as thread:
            self.assertEqual(self.run_command('quack greet', {})[1:], (2, 'playing greet'))
        thread.return_value.start.assert_called_once()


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
                {'dTime': '2026-11-23T10:00:07.000Z', 'attr': {'unrelated': 1}}]
        client = Mock(urls={'telemetryBaseUrl': 'https://t'})
        client._req.return_value = {'data': feed}
        stamp, latest, history = self.lf.telemetry_window(client, 'guid', 'duck-1')
        self.assertEqual(stamp, '2026-11-23T10:00:05.000Z')
        self.assertEqual(latest['posture'], 'standing')
        self.assertEqual(history, [dict(t='2026-11-23T10:00:00.000Z', battery_v=8.2, tilt_deg=None, tof_mm=None),
                                   dict(t='2026-11-23T10:00:05.000Z', battery_v=8.1, tilt_deg=2, tof_mm=None)])
        self.assertIn('/Telemetry/attribute-history/device/duck-1/from/', client._req.call_args.args[1])

    def test_routes_need_a_session_and_serve_the_page(self):
        event = lambda method, path, headers=None: {'requestContext': {'http': {'method': method, 'path': path}},
                                                    'headers': headers or {}, 'body': ''}
        self.assertEqual(self.lf.lambda_handler(event('GET', '/api/dash/bootstrap'), None)['statusCode'], 401)
        page = self.lf.lambda_handler(event('GET', '/'), None)
        self.assertEqual(page['statusCode'], 200)
        self.assertIn('XGO-Duck Dashboard', page['body'])
        self.assertEqual(self.lf.TEMPLATE_CODE, 'xgoduck')
