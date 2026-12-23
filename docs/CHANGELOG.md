# XGO-Duck AI Changelog

## Kit, unreleased

### Control page

- The port 9527 control page keeps only Cloud control, Bluetooth control, Action settings, IMU filtering, and IMU and
  servos (with IMU calibration). The status strip and the Mode, Motion, Head and mouth, and Walk and recovery blocks
  were removed, along with the W/A/S/D/Q/E driving keys. Drive Duck from the /IOTCONNECT Solution. Space and
  **Torque off** still release torque, and the page no longer overrides head positions set from the cloud or Bluetooth.

## Kit 1.3.0 (XGO-Duck /IOTCONNECT, runtime 0.3.6)

Kit releases add /IOTCONNECT and local features to Luwu Dynamics' runtime. The runtime is unchanged from 0.3.6.

### Bluetooth control

- Drive Duck from Chrome or Edge on Android or a computer over Bluetooth, without the cloud. Sign in to the
  [XGO-Duck /IOTCONNECT Solution](https://duck.app.iotconnect.io/) and press **Connect locally via Bluetooth** under
  **My ducks**. The page offers Stop, Torque off, hold-to-walk directions with a speed setting, posture, tricks and
  head controls. iPhone and iPad browsers don't support Web Bluetooth. [Bluetooth guide](bluetooth.md)
- Bluetooth control is off by default. Turn it on in the new **Bluetooth control** panel on the port 9527 control
  page. Only paired devices can drive Duck, over an encrypted link, and Duck accepts new pairings only during a
  2-minute window. **Forget paired devices** removes every saved phone and PC.
- Commands go through the same motion lease as the cockpit, so Duck stops when the page is closed, hidden or loses
  the link, and the gamepad, calibration and servo setup still take priority.
- Bluetooth control runs in the host hardware service. On a board with an earlier kit, run this release's installer
  to update the service.

### Control page

- The port 9527 header shows only Control, Calibration and Servo setup. The Cockpit, GitHub, Wiki and FAQ links
  were removed.

### Installation

- The installer and its instructions point to the /IOTCONNECT Solution at https://duck.app.iotconnect.io/.

## 0.3.6

### Remote control and gamepads

- Both portrait and landscape phone layouts keep the two joysticks on screen. The left stick drives and strafes, and the right stick turns. Rotating the phone releases the current input. The cockpit adds a Roller switch and lets Duck sit directly from Hold when upright.
- The View menu offers all controls, driving controls only, or a camera-only view. Small screens can open the ToF depth grid and device tools separately. Once a supported camera is streaming, the tools let you switch its light on or off and see the state reported by the camera.
- Gamepad buttons can now be assigned to Sit, Roller mode, left kick, right kick, and each of the seven duck calls. Walk / get up also stands Duck up from sitting. Existing bindings carry over, and the setup panel follows the cockpit language.
- The cockpit and port 9527 controls show a rear-cover reminder before the first driving action. After acknowledging it, issue the command again. Both pages share the acknowledgement when opened at the same board address.

### Voice, Wi-Fi and binding

- Say “Hey Ducky” or “小鸭小鸭” again to interrupt a spoken reply. Duck stops local playback, plays its acknowledgement cue and listens for the next sentence. Wake detection and chat share one microphone. Buffering starts after the cue to keep the wake-word tail and cue out of the audio sent to the voice service.
- After Wi-Fi connects, the UNO Q LED matrix displays the last part of its IP address for about one minute. When binding is required, Duck can read the full address digit by digit three times in English or Chinese. Wi-Fi setup also displays Chinese network names correctly.

### Calibration and motion control

- The calibration page guides you through three steps. Position Duck using four reference photos, calibrate all 15 unloaded servos together (including neck servo 30), then calibrate the IMU and check Default pose against a photo. Each servo write stage waits for STM32 confirmation. A failed stage is retried on its own. [Calibration guide](calibration-guide.md)
- The default-pose check releases torque when you leave or hide the page, or within two seconds if the heartbeat stops. In the single-servo installation check, Stop interrupts a pending angle request and reports success only after the servo confirms torque is off.
- Motion control tolerates brief gaps in one servo’s feedback, up to 15 frames and 150 ms. Bridge recovery distinguishes missing state feedback from stalled command acknowledgements. On reconnection it checks the MCU’s retained target. Duck stays unloaded if torque was released, and travel requires a fresh command.
- The cockpit reports live voltage separately from the low-voltage motion lock. When the supply recovers, the voltage readout returns to its normal color while any active motion lock stays visible.

### Installation and updates

- All three packages have a matching SHA-256 checksum file. The full ZIP bundles the runtime image, system dependencies and upload tools for a new board. The precompiled `.ard` includes STM32 firmware and the Python environment. Use the App Lab source ZIP to edit the source and build on the board.
- The precompiled release checks its STM32 firmware and build inputs at startup. If the firmware is missing, damaged or out of date, it attempts a rebuild on the board. The installer also fixes native audio library directory permissions so the app user can load `libopus`.
- The installation guide covers identifying an existing installation, migrating calibration and binding data for the same Duck, and verifying autostart after a board reboot. On a first install, you can check motion control before binding a voice account or connecting USB audio. Both READMEs link to the official Wiki. [Deployment guide](deployment.md)

## 0.3.5

- The port 9527 control page checks live KP/KD when all 15 servos are online and unloaded, listing values that differ from 5 / 10. It flags missing or invalid calibration when the IMU is online. While unloaded, it recommends 2 A for servos with overcurrent protection enabled and a reported threshold above 0 A and below 1.6 A.
- IMU calibration checks motion and gyroscope bias separately so a steady bias can be calibrated while Duck is stationary. An excessive zero offset has its own message.
- Servo setup adds an illustrated single-joint test with ±30° travel from the starting position. It releases torque after 10 seconds without a new target angle, on exit or disconnect, or after more than 10 consecutive missing position feedback frames.
- Servo setup provides separate voltage and overcurrent protection switches and shows the saved protection settings and current threshold for each servo. The current input starts at 2 A.
- With no service region saved, Duck checks account bindings after connecting to Wi-Fi and gives priority to China when a binding exists there. A saved region or custom service takes precedence.
- The cockpit opens the AI binding region picker automatically when it detects a camera and the region is unset. The port 9527 header links to GitHub and the Wiki, and the walking-help panel collapses fully.

## 0.3.4

- Holding a direction on the phone remote can stand Duck up before it moves. Duck can turn its head while seated and accept voice motion commands directly.
- The servos hold their last targets during a brief STM32 feedback gap. When feedback returns and torque is still enabled, Duck resumes the previous control mode. Travel requires a fresh command.
- The cockpit and port 9527 control page link to each other and offer walking help for servo installation, loose servo horns, calibration, and KP/KD. The calibration page labels left and right from Duck's perspective.
- The cockpit adds a speaker volume shortcut, saves volume adjustments automatically, and aligns the audio upload button. Web video previews send up to 15 frames per second. Photos retain the original resolution.
- The installer uses two compile jobs. The README records a successful AI-assisted installation with Cursor.
