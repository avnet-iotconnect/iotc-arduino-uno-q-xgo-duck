# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
# Authors: Zackary Andraka <zackary.andraka@avnet.com> et al.

"""Live camera video to the /IOTCONNECT portal over Amazon Kinesis Video Streams WebRTC.

Based on the iotc-arduino-ventuno-q-robotic-arm demo's core/app_webrtc.py. The portal's live view starts and stops
the stream; the SDK reports that through Callbacks.vs_cb with a KvsClient. This module is the signaling MASTER:
each portal viewer gets its own peer connection fed from one shared camera track.

Frames come from the media service (cloud_media.py) as JPEG at VIDEO_FPS, so the local camera page keeps working.
The stream runs on its own thread at a lower priority; aiortc's encoder threads inherit it, so video can't take the
motion policy's core. The device needs the template's WebRTC stream resource (docs/iotconnect.md).
"""
import asyncio
import json
import os
import threading
import time
from base64 import b64decode, b64encode

VIDEO_FPS = 10
NICE = 10
CREDENTIAL_MARGIN_S = 60
SIGNALING_URL_LIFETIME_S = 299
RECONNECT_DELAY_S = 3.
CAMERA_RETRY_S = 5.


def region_from_arn(arn):
    # arn:aws:kinesisvideo:<region>:<account>:channel/<name>/<id>
    parts = (arn or '').split(':')
    if len(parts) < 6 or parts[2] != 'kinesisvideo' or not parts[3]:
        raise ValueError('not a Kinesis Video signaling channel ARN')
    return parts[3]


class VideoStream:
    """Owns the stream thread. start() and stop() may be called from any thread."""

    def __init__(self, media):
        self.media = media
        self.lock = threading.Lock()
        self.thread = None
        self.loop = None
        self.stop_event = None
        self.kvs = None
        self.state = 'off'
        self.viewers = 0
        self.error = ''

    def describe(self):
        """Short state for telemetry: off, starting, waiting, live, or error."""
        if self.state == 'live':
            return f'live {self.viewers}'
        if self.state == 'error' and self.error:
            return f'error: {self.error}'[:80]
        return self.state

    def on_stream_event(self, kvs, streaming=None):
        """The portal asked to start or stop. streaming defaults to the KVS client's own flag."""
        self.kvs = kvs
        if kvs.is_streaming() if streaming is None else streaming:
            self.start()
        else:
            self.stop()

    def start(self):
        with self.lock:
            thread = self.thread
            stopping = self.stop_event is not None and self.stop_event.is_set()
        if thread is not None and thread.is_alive():
            if not stopping:
                return
            thread.join(timeout=5)  # A stop is still closing the previous stream.
        with self.lock:
            if self.thread is not None and self.thread.is_alive():
                return
            self.state, self.error, self.viewers = 'starting', '', 0
            self.thread = threading.Thread(target=self._run, name='cloud-video', daemon=True)
            self.thread.start()

    def stop(self):
        with self.lock:
            loop, event, thread = self.loop, self.stop_event, self.thread
        # Called on the MQTT thread, so only signal the stream thread; it closes the peers itself.
        if loop is not None and event is not None:
            loop.call_soon_threadsafe(event.set)
        with self.lock:
            if self.state != 'error':
                self.state = 'off'
            self.viewers = 0

    def _run(self):
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), NICE)
        except (AttributeError, OSError):
            pass
        try:
            asyncio.run(self._main())
            with self.lock:
                self.state = 'off'
        except Exception as exc:
            print('[cloud] video stream failed:', type(exc).__name__, exc, flush=True)
            with self.lock:
                self.state, self.error = 'error', f'{type(exc).__name__}: {exc}'[:120]
        finally:
            with self.lock:
                self.loop = self.stop_event = None
                self.viewers = 0

    # -- stream ---------------------------------------------------------------
    def _credentials(self):
        kvs = self.kvs
        if kvs.get_credentials() is None or kvs.get_secs_to_expiry() < CREDENTIAL_MARGIN_S:
            kvs.obtain_credentials()
        return kvs.get_credentials()

    def _session(self, region):
        import boto3
        creds = self._credentials()
        return creds, boto3.session.Session(aws_access_key_id=creds.access_key_id,
                                            aws_secret_access_key=creds.secret_access_key,
                                            aws_session_token=creds.session_token, region_name=region)

    async def _main(self):
        from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription
        from aiortc.sdp import candidate_from_sdp
        from botocore.auth import SigV4QueryAuth
        from botocore.awsrequest import AWSRequest
        from botocore.credentials import Credentials
        import websockets

        arn = self.kvs.get_signaling_channel_arn()
        if not arn:
            raise ValueError('no signaling channel; create the device with WebRTC as its stream resource')
        region = region_from_arn(arn)
        stop = asyncio.Event()
        with self.lock:
            self.loop, self.stop_event = asyncio.get_running_loop(), stop
        await asyncio.to_thread(self.media.start_camera)
        track = CameraTrack(self.media)
        peers = {}

        def update_viewers():
            with self.lock:
                self.viewers = sum(pc.connectionState == 'connected' for pc in peers.values())
                self.state = 'live' if self.viewers else 'waiting'

        async def close_peer(client_id):
            pc = peers.pop(client_id, None)
            if pc is not None:
                await pc.close()
            update_viewers()

        try:
            while not stop.is_set():
                creds, session = await asyncio.to_thread(self._session, region)
                endpoints = (await asyncio.to_thread(
                    session.client('kinesisvideo').get_signaling_channel_endpoint, ChannelARN=arn,
                    SingleMasterChannelEndpointConfiguration={'Protocols': ['HTTPS', 'WSS'], 'Role': 'MASTER'}
                ))['ResourceEndpointList']
                https = next(e['ResourceEndpoint'] for e in endpoints if e['Protocol'] == 'HTTPS')
                wss = next(e['ResourceEndpoint'] for e in endpoints if e['Protocol'] == 'WSS')
                signaling = session.client('kinesis-video-signaling', endpoint_url=https)
                ice = (await asyncio.to_thread(signaling.get_ice_server_config, ChannelARN=arn, ClientId='MASTER'))
                ice_servers = [RTCIceServer(urls=f'stun:stun.kinesisvideo.{region}.amazonaws.com:443')]
                ice_servers += [RTCIceServer(urls=s['Uris'], username=s['Username'], credential=s['Password'])
                                for s in ice['IceServerList']]

                signer = SigV4QueryAuth(Credentials(creds.access_key_id, creds.secret_access_key,
                                                    creds.session_token), 'kinesisvideo', region,
                                        SIGNALING_URL_LIFETIME_S)
                request = AWSRequest(method='GET', url=wss,
                                     params={'X-Amz-ChannelARN': arn, 'X-Amz-ClientId': 'MASTER'})
                signer.add_auth(request)
                with self.lock:
                    self.state = 'waiting' if not peers else self.state

                async def answer(payload, client_id, websocket):
                    await close_peer(client_id)
                    pc = RTCPeerConnection(RTCConfiguration(iceServers=ice_servers))
                    peers[client_id] = pc

                    @pc.on('connectionstatechange')
                    async def on_state():
                        if pc.connectionState in ('failed', 'closed'):
                            if peers.get(client_id) is pc:
                                await close_peer(client_id)
                        else:
                            update_viewers()

                    pc.addTrack(track)
                    await pc.setRemoteDescription(RTCSessionDescription(sdp=payload['sdp'], type=payload['type']))
                    await pc.setLocalDescription(await pc.createAnswer())
                    local = pc.localDescription
                    body = b64encode(json.dumps({'type': local.type, 'sdp': local.sdp}).encode()).decode()
                    await websocket.send(json.dumps({'action': 'SDP_ANSWER', 'messagePayload': body,
                                                     'recipientClientId': client_id}))

                async def candidate(payload, client_id):
                    pc = peers.get(client_id)
                    text = payload.get('candidate') or ''
                    if pc is not None and text:
                        found = candidate_from_sdp(text[len('candidate:'):] if text.startswith('candidate:') else text)
                        found.sdpMid, found.sdpMLineIndex = payload.get('sdpMid'), payload.get('sdpMLineIndex')
                        await pc.addIceCandidate(found)

                try:
                    async with websockets.connect(request.prepare().url) as websocket:
                        reader = asyncio.ensure_future(websocket.recv())
                        stopper = asyncio.ensure_future(stop.wait())
                        while True:
                            done, _ = await asyncio.wait({reader, stopper}, return_when=asyncio.FIRST_COMPLETED)
                            if stopper in done:
                                reader.cancel()
                                break
                            message = reader.result()
                            reader = asyncio.ensure_future(websocket.recv())
                            try:
                                data = json.loads(message)
                                payload = json.loads(b64decode(data['messagePayload']))
                            except (ValueError, KeyError, TypeError):
                                continue
                            sender = data.get('senderClientId')
                            if data.get('messageType') == 'SDP_OFFER':
                                await answer(payload, sender, websocket)
                            elif data.get('messageType') == 'ICE_CANDIDATE':
                                await candidate(payload, sender)
                        stopper.cancel()
                except websockets.ConnectionClosed:
                    # The signed URL lasts five minutes. Reconnect with fresh credentials; viewers stay connected.
                    pass
                except OSError as exc:
                    print('[cloud] video signaling:', type(exc).__name__, exc, flush=True)
                    try:
                        await asyncio.wait_for(stop.wait(), RECONNECT_DELAY_S)
                    except asyncio.TimeoutError:
                        pass
        finally:
            for client_id in list(peers):
                await close_peer(client_id)
            track.stop()


def _camera_track_base():
    from aiortc import MediaStreamTrack
    return MediaStreamTrack


class CameraTrack:
    """aiortc video track built lazily, so this module imports on a PC without aiortc."""

    def __new__(cls, media):
        base = _camera_track_base()

        class _Track(base):
            kind = 'video'

            def __init__(self):
                super().__init__()
                self.started = None
                self.next_at = None
                self.last = None
                self.restart_at = 0.

            async def recv(self):
                import av
                from fractions import Fraction
                from io import BytesIO
                from PIL import Image
                now = time.monotonic()
                if self.next_at is not None and self.next_at > now:
                    await asyncio.sleep(self.next_at - now)
                self.next_at = max(now, self.next_at or now) + 1 / VIDEO_FPS
                try:
                    jpeg = await asyncio.to_thread(media.frame)
                    image = Image.open(BytesIO(jpeg)).convert('RGB')
                    self.last = av.VideoFrame.from_image(image)
                except Exception:
                    # The media service stops a camera that gave no frame for 10 s; try to start it again.
                    if time.monotonic() >= self.restart_at:
                        self.restart_at = time.monotonic() + CAMERA_RETRY_S
                        try:
                            await asyncio.to_thread(media.start_camera)
                        except Exception:
                            pass
                    if self.last is None:
                        self.last = av.VideoFrame(640, 480, 'rgb24')
                frame = self.last.reformat(format='yuv420p')
                if self.started is None:
                    self.started = time.monotonic()
                frame.pts = int((time.monotonic() - self.started) * 90000)
                frame.time_base = Fraction(1, 90000)
                return frame

        return _Track()
