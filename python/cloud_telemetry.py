# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.

"""Flattens the motion process state into /IOTCONNECT telemetry (cloud/templates/xgoduck-template.json)."""
from pathlib import Path

from cloud_media import summarize as media_values

SERVO_COUNT = 15
THERMAL_ZONE = Path('/sys/class/thermal/thermal_zone0/temp')


def posture(motion, control):
    mode = motion.get('mode')
    recovery = (motion.get('recovery') or {}).get('phase')
    action = control.get('action') or {}
    if mode in ('calibrate', 'servo_debug'):
        return 'setup'
    if mode in ('off', 'shadow') or motion.get('enabled') is False:
        return 'torque-off'
    if mode == 'hold':
        return 'default-pose'
    if recovery and recovery != 'walk':
        return 'recovering'
    if (motion.get('sitstand') or {}).get('phase') == 'sit':
        return 'sitting'
    if action.get('state') == 'running' and action.get('kind') in ('move', 'turn') or any(motion.get('command') or ()):
        return 'walking'
    return 'standing'


def cpu_temperature_c(path=THERMAL_ZONE):
    try:
        return round(int(path.read_text().strip()) / 1000, 1)
    except (OSError, ValueError):
        return None


def _rounded(value, digits):
    return round(value, digits) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def build(motion, control, front, voice, *, last_command, uptime_s, version, last_result='', cpu_temp_c=None,
          media=None, snapshot=None, video=None):
    """motion/control are the /state IPC halves, front is the /tof 'front' half, voice is voice /status.

    media is the media service's /api/status, or None when it doesn't answer (its fields are then left out).
    snapshot is the newest uploaded snapshot's file name, video the live stream state.
    """
    missing = list(motion.get('missing_joint_ids') or [])
    has_feedback = motion.get('feedback_age_ms') is not None
    action = control.get('action') or {}
    owner = motion.get('input_source')
    if owner == 'voice':
        owner = control.get('queue_origin') or 'voice'
    distance = front.get('front_distance_mm') if front.get('available') else None
    values = dict(
        posture=posture(motion, control),
        mode=motion.get('mode') or '',
        action=f"{action.get('kind')} {action.get('state')}" if action else '',
        owner=owner or '',
        cmd=last_command,
        cmd_result=last_result,
        battery_v=_rounded((motion.get('battery') or {}).get('voltage_v'), 2),
        battery_low=1 if (motion.get('battery') or {}).get('low') else 0,
        tilt_deg=_rounded((motion.get('recovery') or {}).get('angle_deg'), 1),
        servos_online=SERVO_COUNT - len(missing) if has_feedback else 0,
        missing_ids=','.join(str(i) for i in missing),
        feedback_hz=_rounded(motion.get('feedback_hz'), 1),
        imu_ok=1 if motion.get('imu_ok') else 0,
        tof_mm=int(distance) if isinstance(distance, (int, float)) else None,
        roller=1 if (motion.get('roller') or {}).get('enabled') else 0,
        cloud_motion=1 if control.get('cloud_motion_enabled') else 0,
        voice=str(voice.get('state') or ''),
        cpu_temp_c=cpu_temp_c,
        version=version or '',
        up=int(uptime_s),
        snapshot=snapshot,
        video=video,
    )
    if media is not None:
        values.update(media_values(media))
    # Unknown readings are left out rather than sent as zero.
    return {key: value for key, value in values.items() if value is not None}
