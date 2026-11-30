# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.

"""Beak guard, pick grip hold and the place action: beak targets, latching, and MotionAccess wiring."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'python'))
sys.path.insert(0, str(ROOT / 'tests'))
import controller as ctl
from rl_core import MOUTH_INDEX, MOUTH_MAX_DEG
import test_voice_motion as voice_tests


def beak(angle, velocity=0.):
    angles, velocities = [0.] * 15, [0.] * 15
    angles[MOUTH_INDEX], velocities[MOUTH_INDEX] = angle, velocity
    return SimpleNamespace(angles=angles, velocities=velocities)


class GripTest(unittest.TestCase):
    def setUp(self):
        setup = voice_tests.fixture.WebControlTest()
        setup.setUp()
        self.c = setup.c
        self.c.pick_kind, self.c.grip_deg = 'pick', None
        self.settled = ctl.PICK_MOUTH_CLOSE_PHI + ctl.GRIP_SETTLE_PHI

    def test_pick_opens_then_closes_toward_zero_until_it_settles(self):
        self.assertEqual(self.c._pick_mouth_locked(.2, beak(30)), MOUTH_MAX_DEG)
        self.assertEqual(self.c._pick_mouth_locked(ctl.PICK_MOUTH_CLOSE_PHI + .01, beak(15)), 0.)
        self.assertIsNone(self.c.grip_deg)

    def test_object_in_beak_is_held_a_few_degrees_tighter_than_where_it_stopped(self):
        self.assertEqual(self.c._pick_mouth_locked(self.settled, beak(15)), 15 - ctl.GRIP_SQUEEZE_DEG)
        # Latched once: the beak creeping closer must not ratchet the target down.
        self.assertEqual(self.c._pick_mouth_locked(.9, beak(11)), 15 - ctl.GRIP_SQUEEZE_DEG)

    def test_empty_or_moving_beak_keeps_closing(self):
        self.assertEqual(self.c._pick_mouth_locked(self.settled, beak(1.)), 0.)
        self.assertEqual(self.c._pick_mouth_locked(self.settled, beak(15, velocity=-80)), 0.)
        self.assertIsNone(self.c.grip_deg)

    def test_finishing_a_pick_eases_off_an_object_even_if_still_moving(self):
        self.c.pick_active = True
        self.c._finish_pick_locked(beak(12, velocity=-40))
        self.assertFalse(self.c.pick_active)
        self.assertEqual(self.c.mouth, 12 - ctl.GRIP_SQUEEZE_DEG)

    def test_finishing_an_empty_pick_stays_closed(self):
        self.c.mouth, self.c.pick_active = 0., True
        self.c._finish_pick_locked(beak(.5))
        self.assertEqual(self.c.mouth, 0.)
        self.assertIsNone(self.c.grip_deg)

    def test_place_holds_then_opens_gently_then_closes_when_done(self):
        self.c.pick_kind, self.c._place_from_deg = 'place', 10.
        self.assertEqual(self.c._pick_mouth_locked(.2, beak(10)), 10.)
        middle = (ctl.PLACE_OPEN_START_PHI + ctl.PLACE_OPEN_END_PHI) / 2
        self.assertAlmostEqual(self.c._pick_mouth_locked(middle, beak(10)), (10 + ctl.PLACE_OPEN_DEG) / 2)
        self.assertEqual(self.c._pick_mouth_locked(.8, beak(20)), ctl.PLACE_OPEN_DEG)
        self.c.pick_active, self.c.grip_deg = True, 5.
        self.c._finish_pick_locked(beak(20))
        self.assertEqual((self.c.mouth, self.c.grip_deg, self.c.pick_active), (0., None, False))

    def test_place_never_closes_a_beak_that_is_already_wider_than_the_open_angle(self):
        self.c.pick_kind, self.c._place_from_deg = 'place', 25.
        self.assertEqual(self.c._pick_mouth_locked(.8, beak(25)), 25.)


class PlaceActionTest(unittest.TestCase):
    setUp_voice = voice_tests.VoiceMotionTest.setUp
    with_ready_model = voice_tests.VoiceMotionTest.with_ready_model
    advance = voice_tests.VoiceMotionTest.advance

    def setUp(self):
        self.setUp_voice()
        self.c.start_place = self.with_ready_model(self.c.start_place)

    def test_place_keeps_the_grip_and_runs_the_pick_motion(self):
        self.c.mouth = 9.
        reply = self.access.start_action(kind='place', session=101)
        self.assertNotIn(reply['status'], ('failed', 'blocked'))
        self.assertTrue(self.c.pick_active)
        self.assertEqual(self.c.pick_kind, 'place')
        self.assertEqual(self.c._place_from_deg, 9.)
        self.assertEqual(self.access.action['kind'], 'place')
        self.assertEqual(self.access.action['duration_s'], 4.)



class BeakGuardTest(unittest.TestCase):
    def setUp(self):
        setup = voice_tests.fixture.WebControlTest()
        setup.setUp()
        self.c = setup.c
        self.c.beak_hold_deg = self.c._beak_hold_for = self.c._beak_blocked_since = None

    def guard(self, mouth, fb, now, mode=ctl.POLICY):
        return self.c._guard_beak_locked(mouth, fb, mode, now)

    def test_blocked_close_holds_where_the_beak_stopped(self):
        self.assertEqual(self.guard(0., beak(15), 1.), 0.)
        self.assertEqual(self.guard(0., beak(15), 1. + ctl.BEAK_BLOCKED_S / 2), 0.)
        hold = self.guard(0., beak(15), 1. + ctl.BEAK_BLOCKED_S)
        self.assertEqual(hold, 15 - ctl.GRIP_SQUEEZE_DEG)
        # Latched once for this target: a creeping beak doesn't tighten it.
        self.assertEqual(self.guard(0., beak(11), 2.), hold)

    def test_free_or_still_moving_beak_closes_normally(self):
        for fb in (beak(1.), beak(15, velocity=-90), beak(2.5)):
            with self.subTest(angle=fb.angles[MOUTH_INDEX]):
                for t in (1., 1.5, 2.):
                    self.assertEqual(self.guard(0., fb, t), 0.)
        self.assertIsNone(self.c.beak_hold_deg)

    def test_small_gap_from_a_free_beak_is_not_a_grip(self):
        for t in (1., 1.5, 2.):
            self.assertEqual(self.guard(10., beak(12), t), 10.)

    def test_opening_releases_the_hold_and_a_new_close_is_checked_again(self):
        for t in (1., 1.2):
            self.guard(0., beak(15), t)
        self.assertEqual(self.guard(20., beak(15), 2.), 20.)
        self.assertIsNone(self.c.beak_hold_deg)
        self.assertEqual(self.guard(0., beak(5.), 3.), 0.)

    def test_torque_off_clears_the_hold(self):
        for t in (1., 1.2):
            self.guard(0., beak(15), t)
        self.assertEqual(self.guard(0., beak(15), 2., mode=ctl.DISARM), 0.)
        self.assertIsNone(self.c.beak_hold_deg)


class PlaceStatusTest(unittest.TestCase):
    def test_status_reports_place_separately_from_pick(self):
        from motion_calibration import AppController
        with tempfile.TemporaryDirectory() as data:
            c = AppController(Mock(), data_dir=Path(data))
            c.pick_active, c.pick_kind, c.grip_deg = True, 'place', 6.
            c.beak_hold_deg = 9.
            status = c.status()
        self.assertTrue(status['place']['active'])
        self.assertTrue(status['pick']['active'])
        self.assertEqual((status['pick']['kind'], status['pick']['grip_deg']), ('place', 6.))
        self.assertEqual(status['beak_hold_deg'], 9.)


if __name__ == '__main__':
    unittest.main()
