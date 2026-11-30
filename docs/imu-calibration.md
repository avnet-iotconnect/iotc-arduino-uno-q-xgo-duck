# Standing IMU Calibration

Open `http://<board-ip>:9527/calibrate.html` and find **IMU calibration** after the servo-center step. Click **Unload all** if any servo is still holding. Support Duck with the battery connector pointing up and the bottom edge of the board against a level tabletop. Click **Calibrate IMU** and keep the board still for about 1.5 seconds until the page reports that it saved the result.

<img src="../assets/imu-calibration-pose.png" alt="IMU calibration posture with the battery connector pointing up" width="420">

The App needs at least 90 unique IMU samples. Motion, interrupted feedback or a board tilted more than 45° from upright rejects the run. Keep the page in the foreground during sampling. Click **Exit** to cancel. Failed or cancelled runs preserve the previous result. You can also use **Control → IMU and servos**. Click **Torque off** before **Calibrate IMU** there.

Accelerometer correction adds the fixed offset `[0, 0, -9.8] - mean(raw_acc)` in m/s². Gyro correction subtracts the stationary mean. Use `acc_corrected` and `gyro_corrected` in `/api/status` to check the result. The raw readings are available as `acc` and `gyro`.

The AI App saves version 2 records in `data/imu-calibration.json`, applies them immediately and reloads them on restart. Successful recalibration saves the previous file as `imu-calibration.previous.json`. **Reset IMU calibration** moves the active file to `imu-calibration.disabled.json`. Recalibrate after upgrading from a rotation-based record, changing the board or changing its mounting orientation.
