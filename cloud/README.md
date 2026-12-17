# /IOTCONNECT Cloud Control — Developer Notes

This covers how XGO-Duck's /IOTCONNECT support is built and how to change it.
To set up a duck, follow [docs/iotconnect.md](../docs/iotconnect.md) instead.

## Architecture

```
 dashboard          /IOTCONNECT     UNO Q Linux, inside the App's container                        STM32
 cloud/dashboard -> REST API  ->    cloud_process.py  --loopback IPC-->  main.py (motion process) --Bridge--> sketch/
                    MQTT/TLS  <->   (SDK, own process)  /cloud/action     MotionAccess, controller        servos, IMU
                                                        /cloud/heartbeat
                                                        /state
```

The motion process (`python/main.py`) owns the Bridge and the 50 Hz policy loop.
It supervises two children with the same `VoiceSupervisor` class, `voice_process.py` and `cloud_process.py`.
A crashed child restarts with backoff, and its actions are cancelled.
The cloud child has no Bridge access. It reaches motion only through the token-authenticated loopback IPC
on `DUCK_MOTION_PORT` (9531), the same one the voice child uses.

| File | Contents |
|---|---|
| `python/cloud_process.py` | SDK connection, command queue and acknowledgements, heartbeat, telemetry, `/status` IPC on `DUCK_CLOUD_PORT` (9532) |
| `python/cloud_commands.py` | Command parsing and limits. No IPC or SDK imports, so it runs on a PC |
| `python/cloud_telemetry.py` | Flattens the motion state into the template's telemetry fields |
| `python/cloud_settings.py` | Credential paths in `data/iotconnect/`, and the persisted **Allow cloud motion** switch |
| `python/cloud_media.py` | Camera, light, volume, speech and snapshots through the media service's HTTP API (port 9528) |
| `python/cloud_video.py` | Live WebRTC video to Kinesis Video Streams, started and stopped by the portal |
| `python/local_tts.py` | Offline Piper speech, used by the media service when no Doubao key is set |
| `python/motion_access.py` | Action queue shared by voice and cloud, with per-origin sessions (see below) |
| `assets/cloud.js` | **Cloud control** panel on the local control page |
| `cloud/templates/xgoduck-template.json` | Device template (code `xgoduck`) |
| `cloud/tools/` | Certificate and configuration setup on the board (`board-iotconnect.sh`, run by the installer's `iotconnect.sh`) or over SSH from a PC (`setup-iotconnect.*`) |
| `cloud/dashboard/` | Dashboard page (GitHub Pages) and its backend (AWS Lambda + HTTP API). See [dashboard/README.md](dashboard/README.md) |
| `tests/test_cloud.py` | Unit tests for all of the above. `tests/main_harness.py` checks the cloud child in the real App |

## Motion Arbitration

Cloud commands become bounded, timed actions in `MotionAccess`, the same queue the voice assistant uses.
Each action stops at the end of its time, waits for Duck to stand first when needed, and respects ToF blocking.

Rules, in the order `MotionAccess.start_action` applies them:

- The request must carry the cloud process's current session. The session is a number per MQTT connection,
  renewed by a heartbeat every 0.25 s. No session (disconnected) or a heartbeat older than 0.8 s cancels the
  cloud's running and queued actions.
- `stop` and `torque-off` always run. `stop` also releases cockpit and gamepad travel.
- Every other action needs the local switch on (`cloud_settings.CloudSettings`) and no local driver.
  That means the gamepad isn't enabled and there is no live cockpit lease.
- The queue belongs to one origin at a time (`MotionAccess.queue_origin`). A command from the other origin
  cancels it and takes over. A voice session change doesn't cancel cloud actions, and the other way round.
- The gamepad or cockpit taking control cancels the queue, as it always did for voice.

`provenance/motion.json` pins the motion files by SHA-256.
The `iotconnect_overlay` entry records the hashes before this change.
Update both when changing a pinned file, or `tests/test_motion_baseline.py` fails.

## Telemetry and Acknowledgements

`cloud_process.py` sends telemetry every 5 seconds, and about 1.5 seconds after each command.
Every command is acknowledged with `CMD_SUCCESS_WITH_ACK` or `CMD_FAILED` and a one-line reason.
The same outcome goes out as the `cmd_result` telemetry field, which is how the dashboard shows it.

`TemplateTest` in `tests/test_cloud.py` checks that the template's commands match `cloud_commands.USAGE` and
its attributes match the fields `cloud_telemetry.build()` sends. Change all three together.

## Camera, Speaker and Video

The cloud child never opens USB devices itself. The chat process hosts the media service (`tools/device-test/server.py`
through `python/voice_media.py`) on `DUCK_MEDIA_PORT`, and `cloud_media.Media` calls its `/api/` routes, as the local
camera and Audio pages do. Camera and speaker commands run on one worker thread (`CloudLink.media_lock`), and
acknowledge themselves when they finish, so a `stop` behind them is never delayed.

`snapshot` uses the SDK's `Client.s3_upload`, which needs boto3 (the `aws-s3` extra) and a device created from a
template with File Support. Files go to `device-uploads/<duid>/snapshots/` and show under Telemetry Files.

Video follows the SDK's `Callbacks.vs_cb`: the portal's start and stop arrive as a `KvsClient`, and
`cloud_video.VideoStream` runs the Kinesis Video signaling MASTER on its own thread at nice 10. Each viewer gets a
peer connection sharing one track, which reads JPEG frames from the media service at 10 fps. The region comes from the
signaling channel ARN. It was adapted from the robotic-arm demo's `core/app_webrtc.py`.

Speech without a Doubao key goes through `local_tts.synthesize`, with two ONNX Runtime threads at nice 10.
The voice model isn't in the repository: `installer/build.py` adds it to the install ZIP under `models/tts/`.
For a development board, copy `en_US-ljspeech-medium.onnx` and its `.onnx.json` there from `dist/cache/voice/`.

## Connection Handling

paho reconnects by itself after a network drop, but the SDK subscribes to the command topic only once,
in `Client.connect()`. `CloudLink._on_connect` resubscribes on every connection and starts a new session.
After 30 seconds disconnected, the client is torn down and rebuilt, which also covers a failed first connection.
Without credentials the process idles and checks for them every 10 seconds, so provisioning needs no restart.

## Running the Tests

```bash
python3 -m venv .venv && .venv/bin/pip install -r python/requirements.txt fastapi uvicorn dbus-next
.venv/bin/python -m unittest discover -s tests
```

## Deploying a Change to a Board

To build a new install ZIP, see [docs/deployment.md](../docs/deployment.md#building-the-install-zip).

Python and web changes need only an App restart, so during development copy the changed files into the installed App.
Back up `data/` first, and support Duck before the restart.

```bash
APP=/var/lib/arduino-app-cli/releases/xgoduck-iotconnect-1-1-0
rsync -av --exclude __pycache__ python/ arduino@<board-ip>:"$APP/python/"
rsync -av assets/ arduino@<board-ip>:"$APP/assets/"
ssh arduino@<board-ip> "arduino-app-cli app stop $APP && arduino-app-cli app start $APP"
```

`app start` without `--no-prepare` installs new Python requirements, which needs internet access on the board.
