# LuwuDynamics XGO-Duck Robot Powered by Arduino Uno Q and /IOTCONNECT

[XGO-Duck Wiki](https://wiki.xgorobot.com/kb/the-xgo-series-robot/models/duck) · [FAQ](https://wiki.xgorobot.com/kb/the-xgo-series-robot/duck-troubleshooting?model=duck) · [Changelog](docs/CHANGELOG.md)

<div align="center">

<img src="docs/images/xgo-duck-somersault.webp" alt="A duck-shaped biped robot performing a somersault in a looping animation" width="540">

*A clean somersault · CyberBionic Maker*

<img src="docs/images/xgo-duck-hero.jpg" alt="XGO-Duck standing on a workbench, with a white printed body, yellow beak and feet, and exposed leg joints" width="960">

*XGO-Duck prototype: printed parts, articulated legs, and a movable head and beak. Photos: Luwu Dynamics*

</div>

<table>
  <tr>
    <td align="center" width="62%"><img src="docs/images/xgo-duck-open-beak.jpg" alt="Front view of XGO-Duck with its beak open" width="600"><br><strong>A movable head and beak</strong><br>Four neck/head joints and a separate mouth servo.</td>
    <td align="center" width="38%"><img src="docs/images/xgo-duck-rear.jpg" alt="Rear prototype view showing the blue expansion board and servo wiring" width="280"><br><strong>Electronics you can inspect</strong><br>Rear-mounted controller stack and accessible wiring.</td>
  </tr>
</table>

XGO-Duck's core robotics hardware and software are designed by **[Luwu Dynamics](https://github.com/LuwuDynamics)**,
in the [xgoduck_hardware](https://github.com/LuwuDynamics/xgoduck_hardware/tree/master) and
[xgoduck_runtime_arduino](https://github.com/LuwuDynamics/xgoduck_runtime_arduino) repositories.
This demo builds on their work and adds [Avnet /IOTCONNECT](https://www.iotconnect.io/) telemetry, cloud commands and
a web dashboard.

Luwu Dynamics' software also has its own local controls, including a Bluetooth gamepad and a phone app with voice chat.
This demo is driven from the /IOTCONNECT dashboard and doesn't cover them. For those, see the
[xgoduck_runtime_arduino](https://github.com/LuwuDynamics/xgoduck_runtime_arduino) repository.

The robot kit is sold by Luwu Dynamics: **[buy the XGO-Duck electronics kit with audio/video](https://shop.xgorobot.com/products/xgo-duck-biped-robot-electronics-kit-with-audio-video-arduino-uno-q-not-included#xgo-duck-template--28091914223867__xgo_duck_editable_H3YmfW-build)**.
The Arduino UNO Q is not included in the kit.

> [!NOTE]
> When ordering, choose the **A/V version** of the kit and 3D-print the [V5 AUDIO VIDEO parts](https://github.com/LuwuDynamics/xgoduck_hardware/tree/master/structure/V5_AUDIO_VIDEO_).
> Its camera, speaker and microphones are part of this demo: from /IOTCONNECT, Duck takes camera snapshots, streams
> live video, speaks typed text and plays sounds. A duck without the A/V parts still runs everything else.

## Powered by the Arduino UNO Q

This demo shows what one [Arduino UNO Q](https://www.arduino.cc/product-uno-q) can do.
The robot has no other computer: a single UNO Q balances and walks it, runs its neural networks, serves its web pages
and connects it to the cloud.

The UNO Q puts two processors on one UNO-sized board, and Duck uses both.

| | Linux processor | Real-time microcontroller |
| --- | --- | --- |
| Chip | Qualcomm Dragonwing QRB2210, quad-core Arm Cortex-A53 at 2.0 GHz | STM32U585, Arm Cortex-M33 at up to 160 MHz |
| Software | Debian Linux, running Python in an Arduino App | Arduino sketch on Zephyr OS |
| Job in this demo | Motion AI, web interface, /IOTCONNECT, camera, speech and video | Servo bus, IMU and distance sensor |
| Timing | A new movement decision 50 times a second | Servo and IMU loop 100 times a second |

The two sides exchange sensor readings and joint targets over Arduino's **Bridge**.
Linux can be busy with the cloud or web pages without holding up the microcontroller's servo loop.

| UNO Q capability | How Duck uses it |
| --- | --- |
| AI on the board | Eight neural network policies (walk, sit and stand, get up, pick, kick left and right, tumble and roller) run on the Linux CPU with ONNX Runtime. Walking and balancing need no cloud connection. A neural text-to-speech voice runs on the same CPU, also without the cloud |
| Real-time control | The sketch drives 15 serial bus servos and reads the 6-axis IMU |
| Wi-Fi | /IOTCONNECT telemetry, commands, snapshot uploads and live WebRTC video, and the local setup and calibration pages |
| USB host | Connects the A/V kit's USB microphone, speaker and camera |
| Qwiic connector | VL53L5CX distance sensor, plugged straight into the board (optional) |
| Full Linux | The motion and /IOTCONNECT software run as separate processes, so a cloud crash doesn't take down motion |
| Arduino App Lab | The Python code, the sketch and the web pages install and start as one App |

Duck is controlled from the /IOTCONNECT dashboard. It does not need a display.

Prepare an Arduino UNO Q running official Debian 13, a carrier board, a USB data cable, a battery and servos. A VL53L5CX ToF sensor on the onboard Qwiic port is optional. The A/V kit's USB microphone, speaker and camera are optional; without them, the camera and speaker commands report that the device is missing.

The first seven steps follow the official developer guide, with this repository’s installer.

## Repository Layout

| Path | Contents |
| --- | --- |
| `app.yaml`, [python/](python/), [sketch/](sketch/), [assets/](assets/) | The XGO-Duck AI App: Linux motion and voice processes, STM32 sketch and web pages |
| [cloud/](cloud/README.md) | /IOTCONNECT device template, provisioning scripts and the web control dashboard |
| [installer/](installer/) | Builds the install ZIP |
| [tools/](tools/), [tests/](tests/), [docs/](docs/) | Setup tools, tests and reference documents |

The printable parts, carrier board files, BOM and build guides are in Luwu Dynamics' [xgoduck_hardware](https://github.com/LuwuDynamics/xgoduck_hardware/tree/master) repository.
To build a Duck from parts, start there, then return to step 1.
To drive Duck from the cloud, finish steps 1–7 and continue with [step 8](#8-connect-to-iotconnect).

## 1. Set up Wi-Fi

Connect the UNO Q to your computer with a USB data cable. In Arduino App Lab, choose the keyboard layout, name the board, join Wi-Fi and set the board’s Linux password. Let the update check finish. Disconnect USB, fit the carrier as shown in the guide, then reopen App Lab and reconnect. [Illustrated guide](https://www.xgorobot.com/duck-developer-guide/index.html)

## 2. Find the board’s IP address

In Arduino App Lab, click the Wi-Fi icon in the lower-right corner, open **Network Info**, and note the board’s IP address. Connect your computer and the board to the same local network for installation.

## 3. Install XGO-Duck

Connect to the board over Wi-Fi SSH, not USB, because the install restarts the board's USB connection:

```sh
ssh arduino@<board-ip>
```

Then download and run the installer on the board. It needs about 3.3 GB of free space.

```sh
curl -fLO https://avnetpublicaccess.s3.us-east-1.amazonaws.com/xgoduck-iotconnect-1.2.0.zip
python3 -m zipfile -e xgoduck-iotconnect-1.2.0.zip .
bash xgoduck-iotconnect-1.2.0/install.sh
```

Enter the board's password when asked. The ZIP (608 MB) contains everything the board needs: the App with /IOTCONNECT,
the STM32 firmware, the offline speech voice and all dependencies. The installer also sets Duck to start by itself at power-on.

**Already have an XGO-Duck App installed?** Run the same commands, and hold Duck up when the installer asks.
Calibration, settings and the /IOTCONNECT certificate are kept. See [Updating and rollback](docs/deployment.md).

## 4. Check the installation

1. Open the address the installer prints, `http://<board-ip>:9527/`. The page shows a **Cloud control** panel.
2. Run `sudo reboot` on the board, wait about two minutes, and check that the page opens again.

Servo and IMU warnings are normal until Duck is assembled and calibrated. If something fails, see
[Troubleshooting](docs/deployment.md#troubleshooting).

Once the page opens after the reboot, you can delete the ZIP. Keep the extracted folder for [step 8](#8-connect-to-iotconnect).

## 5. Configure and number the servos

[Follow the official guide to configure and number the servos](https://www.xgorobot.com/duck-developer-guide/05-servo-setup.html)

## 6. Assemble XGO-Duck

[Follow the official illustrated assembly guide](https://www.xgorobot.com/duck-developer-guide/06-assembly.html)

To print the parts and prepare the carrier board, follow [xgoduck_hardware](https://github.com/LuwuDynamics/xgoduck_hardware/tree/master).

[Audio/video installation guide (PDF)](docs/xgo-duck-av-installation.pdf) · [Download the bilingual assembly PPTX (about 69 MB)](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/raw/ai-chat-audio-video-tof/assembly/xgo-duck-assembly-zh-en-20261016.pptx)

## 7. IMU and servo calibration

Open `http://<board-ip>:9527/` and check that all **15/15** servos are online. Support Duck before opening **Calibration**. Wait for the page to confirm that the servos are unloaded.

1. **Calibrate all 15 servos.** Position Duck as shown in the four photos, keeping cables clear of the joints. Click **Calibrate all 15 servos**, wait for confirmation, then click **Unload all**.
2. **Calibrate the neck (ID 30).** Position the neck parallel to the torso, as in the diagram, and click **Calibrate ID 30**. When it's saved, click **Unload all**.
3. **Calibrate the IMU.** With the servos unloaded, hold the UNO Q upright with its battery connector pointing up and its bottom edge against a level table. Click **Calibrate IMU** and hold still for about **1.5 seconds**. [IMU calibration details](docs/imu-calibration.md)
4. **Check the default pose.** Support Duck on a level surface and click **Default pose** at the bottom of **Calibration**. Once the servos engage, compare its neck, legs and feet with the photo. If the pose differs, support Duck and click **Unload all** before rechecking its placement and servo calibration.

<img src="docs/images/default-pose-reference.jpg" alt="Default standing pose with roller feet on the left and standard feet on the right" width="900">

[Calibration controls and status messages](docs/calibration-guide.md)

## 8. Connect to /IOTCONNECT

Duck takes commands from [Avnet /IOTCONNECT](https://www.iotconnect.io/) and publishes its status as telemetry.
A [web dashboard](https://avnet-iotconnect.github.io/iotc-arduino-uno-q-xgo-duck/) drives it from anywhere: stand, sit, walk, turn, kick, pick, place and tumble, with live
battery and tilt readings. With the A/V kit it also takes camera snapshots, speaks what you type, plays duck calls and
streams live video to the /IOTCONNECT portal.

Follow [docs/iotconnect.md](docs/iotconnect.md) to create the device, install its certificate and open the dashboard.

## Everyday use

- **Interface language:** Opening or refreshing follows the accessing browser’s system language: Chinese for Chinese locales, English otherwise. The language button changes only the current page.
- **Audio and camera on the local page:** under Live audio, Test speaker plays about three seconds of synthesized duck calls; tap again to stop. Listen live plays Duck’s microphone on your phone/computer. The cockpit also starts or stops the camera, controls its light and saves photos. From the cloud, use the dashboard's Camera and Speaker panels instead.
- Duck starts by itself at power-on. Once it has a Wi-Fi IP address, the UNO Q LED matrix shows the last part of the address for about one minute. For example, `192.168.31.20` appears as `20`.
- On power-up, Duck tries USB Host for up to 5 seconds of device detection. It keeps Host if a USB camera or audio device is detected and switches to Device otherwise. For accessories plugged in after boot, use the **USB Host** switch at the top of the cockpit over Wi-Fi after stopping Duck. Switching interrupts the current USB connection.
- The cockpit displays an 8×8 distance map with a working ToF sensor. Forward travel slows within 15 cm and stops at 10 cm by default. If ToF is absent or offline, you can issue a new forward command without distance-based avoidance. Stale or invalid readings while the sensor reports ranging still pause forward travel. [Avoidance settings](docs/forward-avoidance.md)

## Resources

- Luwu Dynamics, designers of XGO-Duck's core robotics hardware and software:
  - [XGO-Duck electronics kit with audio/video](https://shop.xgorobot.com/products/xgo-duck-biped-robot-electronics-kit-with-audio-video-arduino-uno-q-not-included#xgo-duck-template--28091914223867__xgo_duck_editable_H3YmfW-build), to purchase (Arduino UNO Q not included)
  - [xgoduck_hardware](https://github.com/LuwuDynamics/xgoduck_hardware/tree/master), the printable parts, carrier board files, BOM and build guides
  - [xgoduck_runtime_arduino](https://github.com/LuwuDynamics/xgoduck_runtime_arduino), the robot software this demo is built on, including its Bluetooth gamepad, phone app and voice chat controls
  - [xgoduck_rl](https://github.com/LuwuDynamics/xgoduck_rl), the motion policy training code
- [Microduck](https://github.com/pollen-robotics/microduck) by Pollen Robotics, the project XGO-Duck is based on
- [Arduino UNO Q](https://docs.arduino.cc/hardware/uno-q/) and [Arduino App Lab](https://docs.arduino.cc/software/app-lab/)
- [/IOTCONNECT Python Lite SDK](https://github.com/avnet-iotconnect/iotc-python-lite-sdk)
- [docs/iotconnect.md](docs/iotconnect.md), the /IOTCONNECT setup, commands and telemetry
- [cloud/README.md](cloud/README.md), developer notes for the /IOTCONNECT integration
