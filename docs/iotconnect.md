# /IOTCONNECT Cloud Control

XGO-Duck connects to [Avnet /IOTCONNECT](https://www.iotconnect.io/) with the
[/IOTCONNECT Python Lite SDK](https://github.com/avnet-iotconnect/iotc-python-lite-sdk).
It takes motion commands from the [XGO-Duck /IOTCONNECT Solution](https://duck.app.iotconnect.io/)
(or the /IOTCONNECT console) and publishes its status every 5 seconds. With the A/V kit, it also uploads camera
snapshots, speaks typed text, plays duck calls and streams live video.

If one of Luwu Dynamics' local controls (gamepad or browser cockpit) is driving, cloud motion commands are refused until
it lets go.
**Stop** and **Torque off** from the cloud always work.

<img src="images/iotconnect-dashboard.png" alt="XGO-Duck /IOTCONNECT dashboard" width="800">

## Table of Contents

1. [Prerequisites](#1-prerequisites)
2. [Create Your Account](#2-create-your-account)
3. [Add Your Duck](#3-add-your-duck)
4. [Install the Device Configuration](#4-install-the-device-configuration)
5. [Drive Duck From the Dashboard](#5-drive-duck-from-the-dashboard)
6. [Camera, Speech and Live Video](#6-camera-speech-and-live-video)
7. [Local Cloud Switch](#7-local-cloud-switch)
8. [Commands](#8-commands)
9. [Telemetry](#9-telemetry)
10. [Troubleshooting](#10-troubleshooting)
11. [Using Your Own /IOTCONNECT Account](#using-your-own-iotconnect-account)
12. [Upgrading a Duck Set Up With 1.0.0](#upgrading-a-duck-set-up-with-100)

## 1. Prerequisites

1. An XGO-Duck that finished steps 1–5 of the [main README](../README.md).
   Its local control page at `http://<board-ip>:9527/` shows a **Cloud control** panel.
2. The `xgoduck-iotconnect-1.2.1` folder the installer was extracted to, still on the board. The installer links it
   as `~/xgoduck-iotconnect`, which the commands below use
3. Internet access for the board
4. A PC on the same network as the board, with `ssh` (built into Linux, macOS and Windows 10/11)

## 2. Create Your Account

Open the [XGO-Duck /IOTCONNECT Solution](https://duck.app.iotconnect.io/) and click
**Sign up**. Enter your name, work email, company and a password, and complete the CAPTCHA check.

The Solution creates your own private space (an entity) in Avnet's /IOTCONNECT account, and a user for you in it.
You're signed in straight away. Only you can see and drive the ducks you add.

## 3. Add Your Duck

Duck authenticates with its own certificate. The key is created on the board and never leaves it.

1. In the Solution, click **Add a duck**.
2. Choose a Unique ID for the duck: 3–40 letters, numbers and hyphens. It must be unique across every user of the
   Solution, so include your name, for example `duck-ann-1`.
3. Connect to the board with `ssh arduino@<board-ip>`, and run, with your Unique ID:

   ```sh
   bash ~/xgoduck-iotconnect/iotconnect.sh cert MYUNIQUEID
   ```

   The script prints the certificate from `-----BEGIN CERTIFICATE-----` to `-----END CERTIFICATE-----`.
   Running it again with the same Unique ID prints the same certificate.
4. Paste the Unique ID and the whole certificate, including the `BEGIN` and `END` lines, into the form. Optionally give
   the duck a name. Click **Add duck**.

The Solution creates the device from the `xgoduck` template, with live video turned on, and shows the command that
installs its configuration. Each account can have up to 3 ducks. To see the command again later, click
**Configuration** next to the duck under **My ducks**.

## 4. Install the Device Configuration

In the Solution, click **Copy command**, paste it into the SSH window on the board and press **Enter**.
The command looks like this, with your duck's `iotcDeviceConfig.json` built into it:

```sh
bash ~/xgoduck-iotconnect/iotconnect.sh config <(echo 'eyJ2ZXIiOiIyLjEi...' | base64 -d)
```

The configuration holds only IDs, no keys. The script checks that it's for the same Unique ID as the board's
certificate before installing it.

To install from the file instead, click **Download iotcDeviceConfig.json** under the command, and run
`bash ~/xgoduck-iotconnect/iotconnect.sh config` on the board. Open the file in a text editor, copy all of it,
paste it into the SSH window, then press **Enter** and **Ctrl+D**. Ctrl+D tells the script the paste is finished.

The running App picks up the file within 10 seconds, with no restart.
The script waits for the connection and prints:

```
Installed the configuration for MYUNIQUEID. Waiting for the App to connect...
/IOTCONNECT connected.
```

The **Cloud control** panel on `http://<board-ip>:9527/` then shows **connected**.

To check the connection later, run `iotconnect.sh status`.

The installer keeps the certificate and configuration when you update.

## 5. Drive Duck From the Dashboard

In the Solution, click **Open the dashboard** (or **My ducks**, then **Open dashboard** next to the duck).

| Panel | Contents |
|---|---|
| Status | Posture, battery, tilt, servos, and who is in control |
| Safety | **Stop** cancels every queued move and keeps Duck balancing. **Torque off** releases every servo |
| Walk | Forward, back, sidestep and turn, each with a speed (%) and a time (seconds) |
| Posture | Stand, sit, default pose, kicks, pick, place and tumble |
| Camera | **Start video** to watch Duck's camera live, **Snapshot**, the camera light, the camera and live-video state, and the newest snapshot |
| Speaker | Speaker state and volume, **Say** with typed text, and duck calls |
| Charts | Battery voltage and tilt over the last 10 minutes |
| Activity | Every command sent, and the result Duck reported for it |

Duck stands up by itself before a walk command if it's sitting or its torque is off.
Every move stops at the end of its time. Commands sent while one is running queue up, up to 4 moves or 30 seconds.
If /IOTCONNECT is slow to deliver a command, the dashboard sends it again after 3 seconds, and Duck runs it only once.

> [!WARNING]
> Duck can walk off a table. Keep someone next to it whenever it is driven from the cloud.

## 6. Camera, Speech and Live Video

These need the A/V kit's USB camera and speaker. They don't move Duck, so they work even while the local cloud switch
is off or a local control is driving. One camera or speaker command runs at a time.

**Snapshots.** `snapshot` takes one photo and uploads it to the device's **Telemetry Files** in the /IOTCONNECT console,
named `snapshot-<UTC time>.jpg`. The `snapshot` telemetry field and the dashboard's Camera panel show the newest name.
Allow 2 seconds between snapshots.

**Speech.** `say <text>` speaks up to 200 characters of English through Duck's speaker, at the current volume.
The voice is generated on the board with [Piper](https://github.com/OHF-Voice/piper1-gpl), with no cloud service.
The first sentence after a restart takes a few seconds longer while the voice loads.
`volume 0-100` sets the speaker volume, and `quack` plays a duck call.

**Live video.** Click **Start video** in the dashboard's Camera panel. The picture appears in a few seconds and
plays in the dashboard. It stops when you click **Stop video**, pick another duck or leave the page.
You can also start the stream from the duck's device page in the /IOTCONNECT console.
Duck sends the camera at 640×480 and 10 frames per second over WebRTC (Amazon Kinesis Video Streams), and stops when
/IOTCONNECT stops the stream. Stopping it stops it for every viewer. The `video` telemetry field shows `waiting`, `live <viewers>` or the error.
Video encoding runs at a lower priority than motion, so walking and balance are unaffected.
The device must have been created with WebRTC as its stream resource. The Solution always does this.

The camera page on `http://<board-ip>:9527/` keeps working while the cloud uses the camera.

## 7. Local Cloud Switch

The **Allow cloud motion** switch in the **Cloud control** panel on `http://<board-ip>:9527/` blocks every cloud
command except **Stop** and **Torque off**. Turning it off also cancels the cloud's running and queued moves.
The setting is kept across restarts. It is on by default.

The dashboard's Status panel shows a warning while the switch is off.

## 8. Commands

The dashboard sends these commands. They can also be sent from the device's **Commands** tab in the console.
Select the command and put its arguments in the parameter field, e.g. `forward` with `60 3`.

| Command | Arguments | Action |
|---|---|---|
| `stop` | | Stops travel and cancels queued moves. Always allowed |
| `torque-off` | | Releases every servo. Always allowed |
| `stand` | | Stands up and balances |
| `sit` | | Sits down |
| `default-pose` | | Static hold at the home pose, with no balance |
| `forward` / `backward` | `[speed 0-100] [seconds 0.1-10]` | Walks. Defaults to 50% for 2 s. 100% is 0.2 m/s forward, 0.18 m/s back |
| `left` / `right` | `[speed 0-100] [seconds 0.1-10]` | Sidesteps. 100% is 0.3 m/s |
| `turn-left` / `turn-right` | `[speed 0-100] [seconds 0.1-10]` | Turns in place. 100% is 1 rad/s, 0.25 rad/s on roller feet |
| `move` | `vx vy yaw [seconds]` | Any mix, in m/s and rad/s |
| `kick` | `left` or `right` | Kicks a ball |
| `pick` | | Bends down and grabs with the beak, about 4 s |
| `place` | | Bends down, opens the beak gently to set the object down, and stands back up, about 4 s |
| `tumble` | | Rolls over once |
| `head` | `neck nod turn tilt` | Head angles in degrees, -28 to 28. `_` keeps an axis |
| `look` | `left`, `right` or `center` | Turns the head |
| `mouth` | `degrees 0-30` | Opens the beak |
| `walking-mode` | `walk` or `roller` | Selects the feet. Stops travel |
| `quack` | `greet`, `inquire`, `alarm`, `peck`, `chirp`, `coo` or `wheee` | Plays a duck call on the USB speaker |
| `say` | `text`, 1–200 characters | Speaks English text on the USB speaker |
| `volume` | `0-100` | Sets the speaker volume |
| `light` | `on` or `off` | Switches the camera light, on cameras that have one |
| `snapshot` | | Uploads a camera photo to Telemetry Files |
| `status` | | Returns a status summary in the acknowledgement |

Whenever the beak is told to close and stops short on something it's holding, Duck holds it there instead of
squeezing harder. This applies to every command, including `stand`, `stop` and `mouth`.

Every command is acknowledged. The acknowledgement and the `cmd_result` telemetry field carry the outcome, e.g.
`failed: Local control owns motion (gamepad or cockpit)`.

## 9. Telemetry

Sent every 5 seconds, and about 1.5 seconds after each command.

| Field | Type | Meaning |
|---|---|---|
| `posture` | STRING | `standing`, `walking`, `sitting`, `default-pose`, `recovering`, `torque-off` or `setup` |
| `mode` | STRING | Controller mode, `off`, `shadow`, `hold`, `policy`, `calibrate` or `servo_debug` |
| `action` | STRING | The current queued action and its state, e.g. `move running` |
| `owner` | STRING | Who controls motion, `web` (nobody), `cockpit` (the control page's joystick or [Bluetooth control](bluetooth.md)), `gamepad`, `voice` or `cloud` |
| `cmd` / `cmd_result` | STRING | The last cloud command and its outcome |
| `battery_v` | DECIMAL | Battery voltage. A full 2S pack is about 8.2 V |
| `battery_low` | INTEGER | `1` while low-battery protection is active |
| `tilt_deg` | DECIMAL | Body tilt from upright |
| `servos_online` / `missing_ids` | INTEGER / STRING | Servos answering on the bus, and the IDs of any that aren't |
| `feedback_hz` | DECIMAL | MCU feedback rate, about 100 when healthy |
| `imu_ok` | INTEGER | `1` while the IMU reports |
| `tof_mm` | INTEGER | Nearest valid forward ToF distance. Left out without a sensor |
| `roller` | INTEGER | `1` with roller feet selected |
| `cloud_motion` | INTEGER | State of the local cloud switch |
| `voice` | STRING | Voice assistant state |
| `cpu_temp_c` | DECIMAL | UNO Q CPU temperature |
| `version` | STRING | App version: the kit release and the runtime version, e.g. `1.2.1 (runtime 0.3.6, tagged commands)`. "tagged commands" tells the dashboard it can tag commands for re-sending |
| `up` | INTEGER | Seconds since the cloud link started |
| `camera_ok` / `camera_on` | INTEGER | `1` when a USB camera is found, and while it's capturing |
| `camera_fps` | DECIMAL | Measured camera capture rate |
| `camera_light` | INTEGER | Camera light state. Left out if the camera has no light |
| `audio_ok` | INTEGER | `1` when the USB speaker and microphone are found |
| `volume` | INTEGER | Speaker volume, % |
| `audio_state` | STRING | `idle`, `playing`, `recording`, `listening` or `synthesizing` |
| `snapshot` | STRING | File name of the newest snapshot in Telemetry Files |
| `video` | STRING | `off`, `starting`, `waiting`, `live <viewers>` or `error: ...`. Left out on a device without WebRTC |

The camera and speaker fields are left out if the board's media service isn't answering.

## 10. Troubleshooting

| Symptom | Fix |
|---|---|
| Cloud control panel says **not set up** | Run steps 3–4. The panel reads the files in the App's `data/iotconnect/` folder |
| **connection error** with `DeviceConfigError` | The device doesn't match the certificate. Repeat steps 3–4 with the same Unique ID |
| **That Unique ID is taken** when adding a duck | Another user has it. Choose another, run `iotconnect.sh cert` again with it, and paste the new certificate |
| `failed: Motion not ready` | Duck isn't standing steadily, or feedback is missing. Check the Servos tile, then send `stand` |
| `failed: Local control owns motion` | Release the gamepad (turn off **Gamepad control**), close the cockpit joystick or let go of the Bluetooth pad |
| `failed: Cloud motion is turned off` | Turn on **Allow cloud motion** on the local control page |
| `blocked: ...` on a forward move | The ToF sensor sees an obstacle. Move back or turn |
| Dashboard shows **offline** | Check the board's internet access and the App log (`arduino-app-cli app logs <app>`), lines starting with `[cloud]` |
| `failed: no USB camera found` / `no USB speaker found` | Check the A/V kit's USB cable and hub, then restart Duck. The board picks USB Host mode at power-on only when it detects a camera or audio device |
| `failed: file upload unavailable` | If the device was just created, wait a minute and try again: /IOTCONNECT sets up file storage shortly after creating a device, and Duck reconnects to pick it up. Otherwise the device was created from a template without File Support. See [Upgrading a Duck Set Up With 1.0.0](#upgrading-a-duck-set-up-with-100) |
| Video doesn't start on a newly created device | /IOTCONNECT sets up the video channel shortly after creating a device. Duck checks for it each minute for 15 minutes after connecting, and reconnects as soon as you press **Start video**. If no picture appears within a minute, press **Stop video**, then **Start video** again |
| **This duck was created without live video** | Early versions of the Solution created ducks without a video channel, and /IOTCONNECT can't add one later. In **My ducks**, remove the duck and add it again under a **new** Unique ID (the old ID's video channel can be left behind), with a new certificate from `iotconnect.sh cert <new id>`, then run the new install command |
| **live video: the duck didn't answer** | Check that Duck is online and the **Camera** tile shows its camera, then try again. On some company networks WebRTC is blocked; try another network |
| `video` shows `error: ... no signaling channel` | The device was created without WebRTC as its stream resource. See [Upgrading a Duck Set Up With 1.0.0](#upgrading-a-duck-set-up-with-100) |
| `failed: busy: the previous camera or speaker command is still running` | Wait a few seconds for it to finish. A snapshot waits up to 6 seconds for the camera, then uploads |
| `say` succeeds but nothing is heard | Raise the volume with `volume`, and check that `audio_state` goes to `synthesizing`, then `playing` |

## Using Your Own /IOTCONNECT Account

The Solution uses Avnet's /IOTCONNECT account. To connect Duck to an /IOTCONNECT account of your own instead, set up
the device in the /IOTCONNECT console, then drive it from the console or your own copy of the dashboard.

1. **Get an account.** An /IOTCONNECT account with an **AWS backend** is required. A free trial subscription is
   available, no credit card required: [sign up](https://subscription.iotconnect.io/subscribe?cloud=aws), then
   [log in](https://console.iotconnect.io/login). Check your spam folder for the temporary password if it doesn't
   arrive within a few minutes.
2. **Import the device template.** In the **Device** module, click **Templates** at the bottom of the page, then
   **Create Template**. Download [`xgoduck-template.json`](../cloud/templates/xgoduck-template.json) (use GitHub's
   **Download raw file** button), click **Import** and select it. The template has **File Support** turned on for
   snapshots, and **WebRTC** as its video stream resource for live video.
3. **Print the certificate** on the board, as in [step 3](#3-add-your-duck):
   `bash ~/xgoduck-iotconnect/iotconnect.sh cert MYUNIQUEID`
4. **Create the device.** In the **Device** module, click **Create Device**. Set **Unique ID** to the exact
   `MYUNIQUEID`, **Device Name** to any display name, and select your **Entity** and the `xgoduck` template.
   If the form asks for a **Stream Resource**, choose **WebRTC**, and choose **USB-based** for the camera type. These
   can't be changed after the device is created. Under **Device Certificate**, choose **Use my certificate** and paste
   the certificate. Click **Save & View**.
5. **Download the configuration.** Click the paper-and-cog icon above **Connection Info**, save the file as
   `iotcDeviceConfig.json`. On the board, run `bash ~/xgoduck-iotconnect/iotconnect.sh config`, paste the
   file's contents, then press **Enter** and **Ctrl+D**. Or copy the file to the board and pass its path:
   `iotconnect.sh config iotcDeviceConfig.json`.
6. **Drive Duck** from the device's **Commands** tab in the console ([Commands](#8-commands)), or host your own copy
   of the dashboard, which signs in with your solution key: see [cloud/dashboard/README.md](../cloud/dashboard/README.md).

## Upgrading a Duck Set Up With 1.0.0

Install 1.2.1 as in [step 2 of the README](../README.md#2-install-xgo-duck-software). The certificate and configuration carry
over, and the motion commands keep working with the old device.

The camera and speaker commands need the new template, and snapshots and live video need a device created from it,
because File Support and the stream resource are fixed when a device is created:

1. In the console, delete the duck's device, then the old `xgoduck` template.
2. Import the new template ([Using Your Own /IOTCONNECT Account](#using-your-own-iotconnect-account), step 2).
3. Print the certificate again with the **same** Unique ID. It's unchanged:
   `bash ~/xgoduck-iotconnect/iotconnect.sh cert MYUNIQUEID`
4. Create the device again (same section, step 4), choosing **WebRTC** as the stream resource.
5. Download its configuration and install it (same section, step 5).
