# /IOTCONNECT Cloud Control — Developer Notes

This covers how XGO Duck's /IOTCONNECT support is built and how to change it.
To set up a duck, follow [docs/iotconnect.md](../docs/iotconnect.md) instead.

## Architecture

```
 dashboard (AWS)    /IOTCONNECT     UNO Q Linux, inside the App's container                        STM32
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
| `python/motion_access.py` | Action queue shared by voice and cloud, with per-origin sessions (see below) |
| `assets/cloud.js` | **Cloud control** panel on the local control page |
| `cloud/templates/xgoduck-template.json` | Device template (code `xgoduck`) |
| `cloud/tools/` | Certificate and configuration setup over SSH, from the PC (`setup-iotconnect.*`) and on the board (`board-iotconnect.sh`) |
| `cloud/dashboard/` | AWS Lambda + HTTP API dashboard. See [dashboard/README.md](dashboard/README.md) |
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

Python and web changes need only an App restart. Build an App Lab source ZIP and import it as a new App:

```bash
python3 tools/package-ai-app.py
```

On a board already running a release, copy the changed files into the installed App instead, then restart it.
Back up `data/` first, and support Duck before the restart.

```bash
APP=/var/lib/arduino-app-cli/releases/xgoduck-ai-0-3-6-unoq
rsync -av --exclude __pycache__ python/ arduino@<board-ip>:"$APP/python/"
rsync -av assets/ arduino@<board-ip>:"$APP/assets/"
ssh arduino@<board-ip> "arduino-app-cli app stop $APP && arduino-app-cli app start $APP"
```

`app start` without `--no-prepare` installs the new Python requirements (`iotconnect-sdk-lite`), which needs
internet access on the board.
