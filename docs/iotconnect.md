# /IOTCONNECT Cloud Control

XGO Duck connects to [Avnet /IOTCONNECT](https://www.iotconnect.io/) with the
[/IOTCONNECT Python Lite SDK](https://github.com/avnet-iotconnect/iotc-python-lite-sdk).
It takes motion commands from a web dashboard hosted on AWS (or the /IOTCONNECT console) and publishes its status
every 5 seconds.

The Bluetooth gamepad, the browser cockpit and voice chat keep working.
When the gamepad or cockpit is driving, cloud motion commands are refused until it lets go.
**Stop** and **Torque off** from the cloud always work.

<img src="images/iotconnect-dashboard.png" alt="XGO Duck /IOTCONNECT dashboard" width="800">

## Table of Contents

1. [Prerequisites](#1-prerequisites)
2. [Cloud Account Setup](#2-cloud-account-setup)
3. [Import the Device Template](#3-import-the-device-template)
4. [Generate the Device Certificate](#4-generate-the-device-certificate)
5. [Create the Device in /IOTCONNECT](#5-create-the-device-in-iotconnect)
6. [Install the Device Configuration](#6-install-the-device-configuration)
7. [Drive Duck From the Dashboard](#7-drive-duck-from-the-dashboard)
8. [Local Cloud Switch](#8-local-cloud-switch)
9. [Commands](#9-commands)
10. [Telemetry](#10-telemetry)
11. [Troubleshooting](#11-troubleshooting)

## 1. Prerequisites

1. An XGO Duck that finished steps 1–7 of the [main README](../README.md), running an XGO Duck AI App built from
   this repository. The App's local control page at `http://<board-ip>:9527/` shows a **Cloud control** panel.
2. Internet access for the board
3. A PC on the same network as the board, with `ssh` and `scp`
   (built into Linux, macOS and Windows 10/11)
4. This repository on the PC

The first start after installing the App downloads the /IOTCONNECT SDK into the App's Python environment.

## 2. Cloud Account Setup

An /IOTCONNECT account with an **AWS backend** is required.
A free trial subscription is available, no credit card required:

- Sign up: [https://subscription.iotconnect.io/subscribe?cloud=aws](https://subscription.iotconnect.io/subscribe?cloud=aws)
- Log in: [https://console.iotconnect.io/login](https://console.iotconnect.io/login)

> [!NOTE]
> Check your spam folder for the temporary password if it doesn't arrive within a few minutes.

## 3. Import the Device Template

1. Log in at [console.iotconnect.io](https://console.iotconnect.io) and open the **Device** module.
2. At the bottom of the page, click **Templates**, then **Create Template**.
3. Click **Import**, and select [`cloud/templates/xgoduck-template.json`](../cloud/templates/xgoduck-template.json).

## 4. Generate the Device Certificate

Duck authenticates with its own certificate. The key is created on the board and never leaves it.

Replace `MYUNIQUEID` with a Unique ID for this duck, e.g. `xgoduck-lab`.
It can contain letters, numbers and hyphens.
Replace `arduino.local` with the board's IP address if the name doesn't resolve.
Enter the board's `arduino` password when asked.

**Linux/macOS:**
```bash
bash cloud/tools/setup-iotconnect.sh cert --duid MYUNIQUEID --board arduino.local
```

**Windows (PowerShell):**
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\cloud\tools\setup-iotconnect.ps1 cert -Duid MYUNIQUEID -Board arduino.local
```

The script finds the installed XGO Duck App, writes the certificate and key to its `data/iotconnect/` folder,
and prints the certificate from `-----BEGIN CERTIFICATE-----` to `-----END CERTIFICATE-----`.
Running it again prints the same certificate.
If several XGO Duck Apps are installed and none is the default App, the script lists them.
Pass the right one with `--app-dir` (`-AppDir` on Windows).

## 5. Create the Device in /IOTCONNECT

1. In the **Device** module, click **Create Device**.
2. Set **Unique ID** to the exact `MYUNIQUEID` from step 4, and **Device Name** to any display name.
3. Select your **Entity**, and the `xgoduck` template.
4. Under **Device Certificate**, choose **Use my certificate** and paste the certificate the script printed,
   including the `BEGIN` and `END` lines.
5. Click **Save & View**.
6. Click the paper-and-cog icon above **Connection Info** to download the device configuration file.
   Save it as `iotcDeviceConfig.json`.

## 6. Install the Device Configuration

**Linux/macOS:**
```bash
bash cloud/tools/setup-iotconnect.sh install --config iotcDeviceConfig.json --board arduino.local
```

**Windows (PowerShell):**
```powershell
.\cloud\tools\setup-iotconnect.ps1 install -Config iotcDeviceConfig.json -Board arduino.local
```

The running App picks up the file within 10 seconds, with no restart.
The script waits for the connection and prints:

```
Installed the configuration for MYUNIQUEID. Waiting for the App to connect...
/IOTCONNECT connected.
```

The **Cloud control** panel on `http://<board-ip>:9527/` then shows **connected**.
Telemetry appears on the device's **Live Data** tab in the /IOTCONNECT console.

To check the connection later, run the same script with `status`.

> [!IMPORTANT]
> The certificate and configuration live in the App's `data/` folder with the calibration.
> When updating the App, migrate the whole `data/` folder as described in
> [deployment.md](deployment.md#updating-and-rollback), or repeat steps 4–6.

## 7. Drive Duck From the Dashboard

Open the hosted dashboard at
[https://g8k0vqrnqf.execute-api.us-east-1.amazonaws.com](https://g8k0vqrnqf.execute-api.us-east-1.amazonaws.com)
and sign in with your /IOTCONNECT solution key, environment, email and password.
The environment is shown under **Settings → Key Vault** in the console.
To host your own copy, see [cloud/dashboard/README.md](../cloud/dashboard/README.md).

| Panel | Contents |
|---|---|
| Status | Posture, battery, tilt, servos, and who is in control |
| Safety | **Stop** cancels every queued move and keeps Duck balancing. **Torque off** releases every servo |
| Walk | Forward, back, sidestep and turn, each with a speed (%) and a time (seconds) |
| Posture | Stand, sit, default pose, kicks, pick, place and tumble |
| Charts | Battery voltage and tilt over the last 10 minutes |
| Activity | Every command sent, and the result Duck reported for it |

Duck stands up by itself before a walk command if it's sitting or its torque is off.
Every move stops at the end of its time. Commands sent while one is running queue up, up to 4 moves or 30 seconds.

> [!WARNING]
> Duck can walk off a table. Keep someone next to it whenever it is driven from the cloud.

## 8. Local Cloud Switch

The **Allow cloud motion** switch in the **Cloud control** panel on `http://<board-ip>:9527/` blocks every cloud
command except **Stop** and **Torque off**. Turning it off also cancels the cloud's running and queued moves.
The setting is kept across restarts. It is on by default.

The dashboard's Status panel shows a warning while the switch is off.

## 9. Commands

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
| `status` | | Returns a status summary in the acknowledgement |

Whenever the beak is told to close and stops short on something it's holding, Duck holds it there instead of
squeezing harder. This applies to every command, including `stand`, `stop` and `mouth`.

Every command is acknowledged. The acknowledgement and the `cmd_result` telemetry field carry the outcome, e.g.
`failed: Local control owns motion (gamepad or cockpit)`.

## 10. Telemetry

Sent every 5 seconds, and about 1.5 seconds after each command.

| Field | Type | Meaning |
|---|---|---|
| `posture` | STRING | `standing`, `walking`, `sitting`, `default-pose`, `recovering`, `torque-off` or `setup` |
| `mode` | STRING | Controller mode, `off`, `shadow`, `hold`, `policy`, `calibrate` or `servo_debug` |
| `action` | STRING | The current queued action and its state, e.g. `move running` |
| `owner` | STRING | Who controls motion, `web` (nobody), `cockpit`, `gamepad`, `voice` or `cloud` |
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
| `version` | STRING | App version |
| `up` | INTEGER | Seconds since the cloud link started |

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| Cloud control panel says **not set up** | Run steps 4–6. The panel reads the files in the App's `data/iotconnect/` folder |
| **connection error** with `DeviceConfigError` | The device in the console doesn't match the certificate. Repeat steps 5–6 with the same Unique ID |
| `failed: Motion not ready` | Duck isn't standing steadily, or feedback is missing. Check the Servos tile, then send `stand` |
| `failed: Local control owns motion` | Release the gamepad (turn off **Gamepad control**) or close the cockpit joystick |
| `failed: Cloud motion is turned off` | Turn on **Allow cloud motion** on the local control page |
| `blocked: ...` on a forward move | The ToF sensor sees an obstacle. Move back or turn |
| Dashboard shows **offline** | Check the board's internet access and the App log (`arduino-app-cli app logs <app>`), lines starting with `[cloud]` |
