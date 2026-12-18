# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.

"""Turns /IOTCONNECT commands into MotionAccess actions. No IPC or SDK imports, so it runs on a PC."""
import math
import re

# Full-speed values match the local control page limits (vx +0.2/-0.18 m/s, vy 0.3 m/s, yaw 1 rad/s).
FORWARD_MPS = .2
BACKWARD_MPS = .18
SIDESTEP_MPS = .3
TURN_RADPS = 1.
DEFAULT_SPEED_PCT = 50
DEFAULT_SECONDS = 2.
MAX_SECONDS = 10.
HEAD_LIMIT_DEG = 28.  # MotionAccess allows 0.5 rad per head axis
MOUTH_LIMIT_DEG = 30.
LOOK_TURN_DEG = 17.  # Same 0.3 rad as the cockpit's head presets
QUACK_KINDS = ('alarm', 'greet', 'inquire', 'peck', 'chirp', 'coo', 'wheee')
SAY_MAX_CHARS = 200  # The media service's speech limit

# (twist axis, sign, full-speed value) for each timed travel command.
TRAVEL = {
    'forward': (0, 1, FORWARD_MPS),
    'backward': (0, -1, BACKWARD_MPS),
    'left': (1, 1, SIDESTEP_MPS),
    'right': (1, -1, SIDESTEP_MPS),
    'turn-left': (2, 1, TURN_RADPS),
    'turn-right': (2, -1, TURN_RADPS),
}
SIMPLE_ACTIONS = {
    'stop': 'stop',
    'torque-off': 'torque_off',
    'stand': 'stand',
    'sit': 'sit',
    'default-pose': 'default_pose',
    'pick': 'pick',
    'place': 'place',
    'tumble': 'roulade',
}
USAGE = {
    **{name: f'{name} [speed 0-100, default 50] [seconds 0.1-10, default 2]' for name in TRAVEL},
    **{name: name for name in SIMPLE_ACTIONS},
    'move': 'move vx vy yaw [seconds], vx -0.18-0.2 m/s, vy -0.3-0.3 m/s, yaw -1-1 rad/s',
    'kick': 'kick left|right',
    'head': 'head neck nod turn tilt, each -28-28 degrees or _ to keep',
    'look': 'look left|right|center',
    'mouth': 'mouth degrees 0-30',
    'walking-mode': 'walking-mode walk|roller',
    'quack': 'quack ' + '|'.join(QUACK_KINDS),
    'say': f'say text, 1-{SAY_MAX_CHARS} characters',
    'volume': 'volume 0-100',
    'light': 'light on|off',
    'snapshot': 'snapshot',
    'status': 'status',
}


class CommandError(ValueError):
    pass


# The dashboard ends each command with a delivery tag, "#<id>@<sent, Unix ms>", e.g. "forward 50 2 #k3j9x2ab@1766089000123".
# /IOTCONNECT sometimes delivers a command seconds late, so the dashboard re-sends one the duck hasn't
# confirmed, with the same id. The id lets the duck run only the first copy that arrives, and the
# time lets it skip a copy that arrives too late to still be wanted. Commands without a tag (the
# /IOTCONNECT console) run as before.
TAG_RE = re.compile(r'^#([A-Za-z0-9]{6,16})@(\d{10,13})$')


def split_tag(args):
    """Returns (args without the tag, id or None, sent time in Unix seconds or None)."""
    args = list(args or [])
    match = TAG_RE.match(args[-1]) if args else None
    if not match:
        return args, None, None
    return args[:-1], match.group(1), int(match.group(2)) / 1000


def _number(text, low, high, what):
    try:
        value = float(text)
    except ValueError:
        raise CommandError(f'{what} must be a number') from None
    if not math.isfinite(value) or not low <= value <= high:
        raise CommandError(f'{what} must be {low:g}-{high:g}')
    return value


def _seconds(args, index):
    return _number(args[index], .1, MAX_SECONDS, 'seconds') if len(args) > index else DEFAULT_SECONDS


def translate(name, args):
    """Returns ('action', body) for MotionAccess.start_action, ('quack', kind), ('media', (operation, value)),
    ('snapshot', None) or ('status', None).

    Raises CommandError with the usage text when the command or its arguments are invalid.
    """
    name = (name or '').lower()
    if name not in USAGE:
        raise CommandError('unknown command, expected one of: ' + ', '.join(USAGE))
    try:
        return _translate(name, list(args or []))
    except CommandError as e:
        raise CommandError(f'{e}. Usage: {USAGE[name]}') from None


def _translate(name, args):
    if name in SIMPLE_ACTIONS:
        if args:
            raise CommandError('takes no arguments')
        return 'action', dict(kind=SIMPLE_ACTIONS[name])
    if name in TRAVEL:
        if len(args) > 2:
            raise CommandError('too many arguments')
        axis, sign, full = TRAVEL[name]
        speed = _number(args[0], 0, 100, 'speed') if args else DEFAULT_SPEED_PCT
        twist = [0., 0., 0.]
        twist[axis] = round(sign * full * speed / 100, 4)
        return 'action', dict(kind='turn' if axis == 2 else 'move', twist=twist, duration=_seconds(args, 1))
    if name == 'move':
        if len(args) not in (3, 4):
            raise CommandError('expected 3 or 4 values')
        twist = [_number(args[0], -BACKWARD_MPS, FORWARD_MPS, 'vx'),
                 _number(args[1], -SIDESTEP_MPS, SIDESTEP_MPS, 'vy'),
                 _number(args[2], -TURN_RADPS, TURN_RADPS, 'yaw')]
        return 'action', dict(kind='move', twist=twist, duration=_seconds(args, 3))
    if name == 'kick':
        if args not in (['left'], ['right']):
            raise CommandError('expected left or right')
        return 'action', dict(kind=args[0] + '_kick')
    if name == 'head':
        if len(args) != 4:
            raise CommandError('expected 4 values')
        head = [None if arg in ('_', '-') else math.radians(_number(arg, -HEAD_LIMIT_DEG, HEAD_LIMIT_DEG, 'head angle'))
                for arg in args]
        if all(value is None for value in head):
            raise CommandError('set at least one axis')
        return 'action', dict(kind='head', head=head)
    if name == 'look':
        turns = dict(left=LOOK_TURN_DEG, right=-LOOK_TURN_DEG, center=0.)
        if len(args) != 1 or args[0] not in turns:
            raise CommandError('expected left, right or center')
        return 'action', dict(kind='head', head=[None, None, math.radians(turns[args[0]]), None])
    if name == 'mouth':
        if len(args) != 1:
            raise CommandError('expected 1 value')
        return 'action', dict(kind='mouth', mouth=_number(args[0], 0, MOUTH_LIMIT_DEG, 'mouth'))
    if name == 'walking-mode':
        if args not in (['walk'], ['roller']):
            raise CommandError('expected walk or roller')
        return 'action', dict(kind='walking_mode', walking_mode=args[0])
    if name == 'quack':
        if len(args) != 1 or args[0] not in QUACK_KINDS:
            raise CommandError('unknown sound')
        return 'quack', args[0]
    if name == 'say':
        text = ' '.join(args).strip()
        if not 1 <= len(text) <= SAY_MAX_CHARS:
            raise CommandError(f'expected 1-{SAY_MAX_CHARS} characters')
        return 'media', ('say', text)
    if name == 'volume':
        if len(args) != 1:
            raise CommandError('expected 1 value')
        return 'media', ('volume', int(_number(args[0], 0, 100, 'volume')))
    if name == 'light':
        if args not in (['on'], ['off']):
            raise CommandError('expected on or off')
        return 'media', ('light', args[0] == 'on')
    if args:
        raise CommandError('takes no arguments')
    return name, None


def describe_result(result):
    """One-line command acknowledgement from a MotionAccess.start_action reply."""
    status = result.get('status', 'accepted')
    reason = result.get('reason') or result.get('message') or ''
    if status == 'queued':
        text = f"queued at position {result.get('queue_position', 1)}"
    else:
        text = status
    return f'{text}: {reason}' if reason else text
