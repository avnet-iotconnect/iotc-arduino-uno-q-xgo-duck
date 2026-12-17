# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.

"""Camera, speaker and camera light for the /IOTCONNECT child.

Talks to the media service that the chat process hosts on DUCK_MEDIA_PORT (tools/device-test/server.py routes),
the same one the local Audio and camera pages use through media_proxy.py. Standard library only.
"""
import json
import time
import urllib.error
import urllib.request

SNAPSHOT_TIMEOUT_S = 6.
FRAME_POLL_S = .1


class MediaError(Exception):
    pass


class Media:
    def __init__(self, url, timeout=1.5, clock=time.monotonic, sleep=time.sleep):
        self.url = url.rstrip('/')
        self.timeout, self.clock, self.sleep = timeout, clock, sleep

    def _call(self, method, path, body=None, timeout=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(f'{self.url}/api/{path}', data=data, method=method,
                                         headers={'Content-Type': 'application/json', 'X-Device-Test': '1'})
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                return response.read(), response.headers.get('Content-Type', '')
        except urllib.error.HTTPError as error:
            try:
                message = json.loads(error.read()).get('error')
            except (ValueError, AttributeError, OSError):
                message = None
            raise MediaError(message or f'media service HTTP {error.code}') from None
        except (OSError, ValueError) as error:
            raise MediaError(f'media service unavailable ({type(error).__name__})') from None

    def _json(self, method, path, body=None):
        content, _ = self._call(method, path, body)
        try:
            return json.loads(content)
        except ValueError:
            raise MediaError('media service sent an invalid reply') from None

    def status(self):
        return self._json('GET', 'status')

    def set_light(self, enabled):
        light = (self.status().get('camera') or {}).get('light') or {}
        if not light.get('supported'):
            raise MediaError('this camera has no light control')
        try:
            self._json('POST', 'camera/light', {'enabled': bool(enabled)})
        except MediaError:
            # The media service words its light errors in Chinese.
            raise MediaError('could not switch the camera light') from None

    def set_volume(self, volume):
        if not (self.status().get('audio') or {}).get('available'):
            raise MediaError('no USB speaker found')
        self._json('POST', 'audio/volume', {'volume': int(volume)})

    def say(self, text, volume):
        self._json('POST', 'tts/speak', {'text': text, 'volume': int(volume)})

    def start_camera(self):
        camera = self.status().get('camera') or {}
        if not camera.get('available'):
            raise MediaError('no USB camera found')
        if not camera.get('running'):
            self._json('POST', 'camera/start', {})

    def frame(self):
        """The newest JPEG frame. Reading it also keeps the camera from stopping for lack of viewers."""
        content, mime = self._call('GET', 'camera/frame')
        if not mime.startswith('image/jpeg') or content[:2] != b'\xff\xd8':
            raise MediaError('camera sent no JPEG frame')
        return content

    def snapshot(self):
        """Returns one fresh JPEG frame, starting the camera if needed.

        A camera nobody watches stops by itself after 20 seconds (the media service's watchdog).
        """
        camera = self.status().get('camera') or {}
        if not camera.get('available'):
            raise MediaError('no USB camera found')
        before = camera.get('frames', 0) if camera.get('running') else -1
        if not camera.get('running'):
            self._json('POST', 'camera/start', {})
        deadline = self.clock() + SNAPSHOT_TIMEOUT_S
        while True:
            camera = self.status().get('camera') or {}
            if camera.get('error') and not camera.get('running'):
                raise MediaError('camera error: ' + str(camera['error'])[:150])
            if camera.get('ready') and camera.get('frames', 0) > before:
                return self.frame()
            if self.clock() >= deadline:
                raise MediaError('camera gave no frame within 6 s')
            self.sleep(FRAME_POLL_S)


def summarize(status):
    """Flattens the media service's /api/status into telemetry values. Unknown values are left out."""
    camera, audio = status.get('camera') or {}, status.get('audio') or {}
    light = camera.get('light') or {}
    values = dict(
        camera_ok=1 if camera.get('available') else 0,
        camera_on=1 if camera.get('running') else 0,
        camera_fps=float(camera['fps']) if isinstance(camera.get('fps'), (int, float)) else None,
        camera_light=None if not light.get('supported') or light.get('enabled') is None else int(bool(light['enabled'])),
        audio_ok=1 if audio.get('available') else 0,
        volume=int(audio['volume']) if isinstance(audio.get('volume'), (int, float)) else None,
        audio_state=str(audio.get('state') or ''),
    )
    return {key: value for key, value in values.items() if value is not None}
