# Unified Calibration

Open `http://<board-ip>:9527/calibrate.html` to use unified calibration.

1. Support Duck. Wait for the page to confirm that the servos are unloaded and make sure all 15 servos are online. Match the four reference photos and move loose cables clear of the joints. Click **Calibrate all 15 servos** and wait for confirmation, then click **Unload all**.
2. Position the neck parallel to the torso, as in the step 2 diagram, and click **Calibrate ID 30**. When the center is saved, click **Unload all**. The all-servo step sets the neck from the photo pose, which is hard to match exactly. A neck that is even a few degrees off moves the head's weight and can make Duck lean or fall backwards.
3. Position Duck according to the [IMU posture guide](imu-calibration.md). Keep the servos unloaded, click **Calibrate IMU**, and hold still for about 1.5 seconds until the page confirms the result.
4. Support Duck on a level surface and click **Default pose** at the bottom of the page. Wait for the servos to engage and compare the pose with the photo. Support Duck and click **Unload all** or **Exit** if the pose looks wrong or when you finish.

Servo centers stay saved in the servos. If a write fails, some settings may already have changed. Keep the calibration pose, check the error message, and retry unified calibration. Leaving or hiding the page ends the test and releases torque. A disconnected default-pose test expires after two seconds.

Use the **Single-servo installation check** under **Servo setup** to verify individual joint locations. The reference photos come from the XGO-Duck master branch; see [calibration-guide.json](../provenance/calibration-guide.json).

## Local Verification

The following checks use local files and a loopback simulator only.

```sh
python3 -m unittest discover -s tests -p 'test_calibration_page.py' -v
node --test tests/calibration-page.test.cjs
```

The browser check needs the `playwright` Node package and uses the local Chrome by default. Set `PLAYWRIGHT_CHANNEL=chromium` to use a downloaded Playwright Chromium. This is a development dependency, not a board/runtime dependency.

```sh
node tests/calibration-mock.cjs
```

The simulator prints its local preview URL; its results are not physical calibration acceptance.
