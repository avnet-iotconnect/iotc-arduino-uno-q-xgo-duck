# Bluetooth Control

Drive a duck near you from Chrome or Edge on an Android phone or a computer, over Bluetooth. Commands go directly to
the duck, not through /IOTCONNECT.

| Works | Doesn't work |
| --- | --- |
| Chrome or Edge on Android, Windows, macOS, ChromeOS and Linux | iPhone and iPad (no browser there supports Web Bluetooth), Firefox |

> [!WARNING]
> Duck can walk off a table. Keep it in sight, and within reach, whenever you drive it.

## Turn It On

Bluetooth control is **off** until you turn it on. Nobody nearby can drive Duck until you have turned it on and
paired their phone or PC.

1. Open Duck's control page, `http://<duck-ip>:9527/`, from a computer or phone on the same network.
2. In the **Bluetooth control** panel, turn on **Allow Bluetooth control**. This also opens a **2-minute pairing
   window**.
3. On the phone or PC, sign in to the [XGO-Duck /IOTCONNECT Solution](https://duck.app.iotconnect.io/) and press
   **Connect locally via Bluetooth** under **My ducks**.
4. Press **Connect**, pick **XGO-Duck** followed by four characters, then accept the pairing request the phone or
   PC shows. On a Linux PC, open **Settings → Bluetooth** first and keep it open: Ubuntu shows the pairing request
   only while that panel is open.

The device is now paired and saved on Duck. It can connect again any time while **Allow Bluetooth control** is on,
without opening a pairing window.

To pair another phone or PC later, press **Pair a phone or PC** on the control page and connect from the new device
within 2 minutes.

## Driving

| Control | What it does |
| --- | --- |
| **Walk** pad | Press and hold a direction. Duck stops as soon as you let go, or 0.4 s after the Bluetooth link drops. Stand Duck up first |
| **Speed %** | Scales the pad. Full speed is 0.15 m/s forward and back, 0.3 m/s sideways and 1 rad/s turning, the same as the cockpit joystick |
| **Stop** | Stops travel and keeps Duck balancing |
| **Torque off** | Releases every servo. Duck may fall over |
| **Posture**, **Tricks**, **Head** | Stand, Sit, Default pose, Pick, Tumble, kicks, head and beak presets |

Bluetooth control acts like the cockpit joystick (`/mobile.html` on port 80): Duck reports its controller as `cockpit` (the dashboard
shows *joystick*). A gamepad, calibration or servo setup takes priority, and only one browser can hold a direction at
a time. **Stop** and **Torque off** always go through.

## Turning It Off and Forgetting Devices

- Turning off **Allow Bluetooth control** stops a duck that is walking, disconnects the browsers and stops
  advertising. The paired devices stay saved for next time.
- **Forget paired devices** removes every saved phone and PC, so each has to pair again in a pairing window. Also
  remove Duck from the phone's or PC's own Bluetooth settings before pairing it again.
- Stopping the App, or rebooting, turns Bluetooth control off until the App is running again. The switch's setting is
  kept.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| The browser says it can't use Bluetooth | Use Chrome or Edge on Android or a computer, with Bluetooth turned on. If Chrome on Linux still says so, turn on `chrome://flags/#enable-experimental-web-platform-features` and restart Chrome |
| No duck in the list | Check that **Allow Bluetooth control** is on and the panel says **ready** or **pairing**, and that Duck is within a few metres. After Duck starts up, allow about a minute before it appears. On Android, Location must also be on for Bluetooth scanning |
| `This device isn't paired for Bluetooth control` | The device paired outside a pairing window. Press **Pair a phone or PC**, remove Duck from the device's Bluetooth settings, then connect again within 2 minutes |
| Pairing fails, or connecting fails with `GATT Server is disconnected` | The phone or PC still remembers an old pairing with Duck that Duck no longer has (or the other way round), for example after **Forget paired devices**, an earlier failed attempt or Luwu's own Bluetooth setup. Remove Duck (**XGO-Duck** and four characters) from the phone's or PC's Bluetooth settings, press **Pair a phone or PC**, then connect again within 2 minutes |
| On a Linux PC, connecting fails with `GATT Server is disconnected` and no pairing request appears | Linux shows the pairing request only while **Settings → Bluetooth** is open. Open it, press **Pair a phone or PC**, then connect again within 2 minutes. Once paired, you don't need Settings open to connect |
| A computer with two Bluetooth adapters can't find Duck, or pairing doesn't stick | Chrome uses only one adapter, usually the first. Turn the other one off while you use Bluetooth control |
| The panel says **Re-run the installer to update the host hardware service** | Bluetooth control runs in the host service that the installer sets up. Run the installer for this release again |
| A direction is refused with a reason, e.g. `Gamepad, calibration or servo setup owns motion` | Do what the reason says: release the gamepad, leave calibration or servo setup, or stand Duck up |

## How It Works

The host hardware service (`xgoduck-ai-hardware.service`), which already runs Wi-Fi provisioning, adds a Bluetooth
Low Energy GATT service while the switch is on (`tools/ai-support/ble_control.py`). It forwards each command to the
App's local joystick API on `127.0.0.1:9527`, so all of the App's motion safety rules apply.

| | UUID | Flags |
| --- | --- | --- |
| Service | `d3020001-88c3-470f-bc32-c86edc3752f7` | |
| Command | `d3020002-88c3-470f-bc32-c86edc3752f7` | write, write without response, encrypted |
| Status | `d3020003-88c3-470f-bc32-c86edc3752f7` | read, notify, encrypted |

Commands are short ASCII text, one per write: `hi`, `d <vx> <vy> <yaw>` (repeat at least every 0.3 s while held),
`r` (let go), `stop`, `torque_off`, `stand`, `sit`, `default_pose`, `pick`, `roulade`, `left_kick`, `right_kick`,
`head_left`, `head_center`, `head_right`, `mouth_open` and `mouth_close`. The status characteristic notifies each
command's outcome, `{"c":"stand","ok":1}` or `{"c":"stand","e":"<reason>"}`, and a status line every second,
`{"s":{"bat":8.12,"low":0,"mode":"policy","own":"cockpit","hz":100}}`.

Security:

- **Off by default.** The App keeps the switch in `data/bluetooth-control.json` and posts it to the host service every
  second. When the posts stop, the service closes.
- **Encrypted, paired links only.** Both characteristics need an encrypted link, so the browser has to pair first.
- **Pairing window.** Duck accepts a pairing request only during the 2 minutes after the switch is turned on or
  **Pair a phone or PC** is pressed. The paired devices are saved in `data/bluetooth-control-devices.json`, and a
  device paired any other way is refused.
