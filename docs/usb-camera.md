# USB Camera and Audio Pages

The **XGO-Duck AI** App has the audio and video interfaces built into its chat process. At installation and boot, USB Host is turned on before the App container is created. It stays on if a camera or USB audio device is detected, and otherwise switches back to Device. The separate `duck-device-test.service` and manual Host switch below are for the original Duck App. [AI App installation](ai-chat-en.md)

Duck's main control page (port 9527) has a USB camera panel. Turning it on shows a continuous MJPEG stream and lets you save JPEG photos. The camera is requested at 640×480 / 30 fps. The web preview sends the newest image at up to 15 frames per second, and photos use the full original JPEG frame. The cockpit shows the preview limit, and the diagnostics page shows the measured camera capture rate. The page disconnects its preview in the background, and the camera is released after 20 seconds with no viewers.

The **Audio** tab at the top opens `/audio.html`, a settings page in English. It has a 0–100% USB speaker volume (Apply volume takes effect immediately), a speaker test melody, 5/10/30-second USB microphone recording, playback and download. The Doubao XGO-Duck voice test is in a collapsed section. The camera buttons and messages on the main control page are also in English. Music upload stays on the port 9528 diagnostics page. Audio capture and speaker playback happen on the board; the page's audio player plays on the current phone or computer.

## Service Structure

- `assets/media-camera.js`: video stream and photos on the main control page.
- `assets/audio.html`, `assets/media-audio.js`, `assets/media.css`: the audio tab and its styles.
- `python/media_proxy.py`: the `/api/media/*` async proxy on port 9527, which forwards to the separate audio/video service on the board. Inside Docker it finds the default gateway automatically and does not depend on the Wi-Fi IP. `DUCK_MEDIA_URL` overrides the address.
- `tools/device-test/`: the separate audio/video backend, run as the user service `duck-device-test.service` on port 9528. The original test page is kept as a diagnostics entry. The main firmware's audio/video features depend on this service.

Capture and speech synthesis do not run in the policy control thread. The camera is selected by `/dev/v4l/by-id/*-video-index0`, and the USB sound card is found through `/proc/asound/card*/usbid`, with no fixed device numbers.

## Deployment

On the board, copy the contents of `tools/device-test/` to `~/duck-device-test/`, copy its systemd unit to `~/.config/systemd/user/`, and run:

```sh
systemctl --user daemon-reload
systemctl --user enable --now duck-device-test
```

After syncing `assets/`, `python/main.py`, `python/media_proxy.py` and the Python dependencies to the main firmware, restart the Linux App. The STM32 does not need reflashing. Keep the `data/zero_pos.json` calibration file and the other existing code.

The Doubao key is stored only in `~/.config/duck-device-test/doubao.json` in the board user's home directory, with mode 0600. Its fields are `api_key`, `speaker`, `resource_id` and `model`. Do not commit a real configuration. The current voice is `S_LxgNAbAM1`, the resource `seed-icl-2.0` and the model `seed-tts-2.0-standard`. Restart the audio/video service after changing it.

The USB camera and audio need the **USB Host** switch turned on (Audio, Gamepad, or the mobile Settings → General). Turning it off restores Device mode. The board boots in Device mode. Starting the Duck App does not change the USB mode, and Host is not saved as a boot setting. Switch over Wi-Fi, because switching disconnects the current USB devices or USB computer connection.

Install or migrate:

```sh
sudo systemctl disable --now duck-usb-host.service
sudo install -m 0755 tools/device-test/usb-role.sh /usr/local/sbin/duck-usb-role
sudo install -m 0644 tools/device-test/duck-usb-device.service /etc/systemd/system/
sudo install -m 0644 tools/gamepad/duck-gamepad.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now duck-usb-device.service
sudo systemctl restart duck-gamepad.service
```

The existing local Unix socket worker accepts only a boolean switch for the fixed USB mode node, and coordinates the fixed ADB/USB serial services. Before Host it stops the monitor and proxy, unbinds and stops the ADB gadget. After Device it restores the services that were enabled or running. The web page accepts only same-origin boolean values with a dedicated request header. No TCP service is added, and servos, policies and the Bridge rate are unchanged. Check the actual mode with `sudo cat /sys/kernel/debug/usb/4e00000.usb/mode`.

On the current UNO Q system, switching the USB mode can cause kernel warnings and disturb the UART. Switch only while Duck is stopped. The AI App's boot service pauses the router before the container is created, selects the USB role and restores communication. The App itself only checks the role at startup. [AI App installation](ai-chat-en.md)

## Verification

```sh
# In an App environment with FastAPI and httpx
PYTHONPATH=python python3 tools/test-media-proxy.py
python3 -m unittest discover -s tools/device-test -p 'test_*.py'
```

The proxy tests cover allowed paths, same-origin operations, request size limits, binary uploads and video stream forwarding. On hardware, also confirm that feedback and policy rates in `/api/status` keep updating while the camera is on, and that recording, music and TTS work on the audio page. Ordinary GET requests do not turn on the camera, recording or servos.

## Reduced Resolution and Wrong Colors

Check the actual USB speed with `lsusb -t`. Then find the USB camera with `v4l2-ctl --list-devices`, and run `v4l2-ctl -d <USB-video-device> --list-formats-ext` to see the supported resolutions. Requesting 640×480 does not mean the device returns that size.

On the tested hardware, the hub and camera once dropped to 12 Mbps after a disconnect and reported only 160×120 at 5 fps. The original MJPG, uncompressed YUYV and OpenCV paths all showed a red tint or grid. After a restart it returned to 480 Mbps, and the same code got normal 640×480 color images. Scaling in the web page cannot restore lost detail. Stop Duck and release torque first, then check the hub's uplink cable, the connectors and the power, or try another hub. Do not reset or replug USB during motion. The physical cause of the slowdown on that unit has not been confirmed.
