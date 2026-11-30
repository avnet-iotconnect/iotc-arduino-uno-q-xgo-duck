# XGO Duck AI Deployment

For an Arduino UNO Q running the official Debian 13 ARM64 image.

| Package | When to use it | Download and install |
| --- | --- | --- |
| App Lab source ZIP (about 30 MB) | Default, or to edit the source | [This repository's ZIP](https://github.com/avnet-iotconnect/iotc-arduino-uno-q-xgo-duck/raw/main/packages/xgoduck_ai.zip), the only package with /IOTCONNECT. After importing it in App Lab, the board prepares the dependencies and compiles the STM32 sketch. |
| Full first-install ZIP (about 470 MB, Luwu Dynamics, no /IOTCONNECT) | A new or freshly flashed board | [Release asset](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/releases/latest/download/xgoduck-ai-unoq-full.zip). Verify it, transfer it to the UNO Q with SCP, extract it, and run `bash install.sh` as `arduino`, following `INSTALL.txt`. |
| Precompiled `.ard` (about 80 MB, Luwu Dynamics, no /IOTCONNECT) | Updates, or a first install on a board with the runtime environment ready | [Release asset](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/releases/latest/download/xgoduck-ai-unoq.ard). Install it with App Lab 0.11+ or over SSH with `arduino-app-cli app install`. The board needs App CLI and daemon 0.14+. |

The full package includes the dependencies missing from the reference system, the ARM64 Docker image, the Python environment, the STM32 firmware and the upload tools. Its script sets the 2 Mbps Router, enables autostart and starts the App. Once the package is on the board, installation can run over the local network. Account binding and cloud voice need internet access. After importing the `.ard` or the source ZIP, configure and start the App as in step 4 of the README.

The full package does not reflash the OS. It always installs to the `app_root` in `install.sh`; a different extraction directory does not change that. For 0.3.6 the destination is `/var/lib/arduino-app-cli/releases/xgoduck-ai-0-3-6-unoq`. An existing destination can be reused only if its `.xgoduck-full-install.sha256` exactly matches the SHA-256 of the bundled `.ard`. A separately installed `.ard` has no such receipt, and repacking the same version also changes the checksum. If there is a conflict, keep a verified working installation. For an explicitly requested reinstall, save the data to retain, stop the App and related services, then handle the old directory. Do not fabricate a receipt or overwrite the directory. [Full installation instructions](full-install.txt)

## Updating and Rollback

1. Support Duck and release torque. Stop the old App, record the default App and its directory, and back up the old App and its `data/`. Install the new `.ard` or source ZIP into a different directory.
2. With both Apps stopped, migrate this Duck's persistent data, including `data/imu-calibration.json`, the servo center records, `data/voice_config.json`, `data/voice-state/`, the gamepad mappings, and the /IOTCONNECT files in `data/iotconnect/`. Keep file permissions and ownership. Skip `.cache/`, `data/native/` and runtime sockets. Handle legacy software zeros as described in the hardware-center migration. [Calibration migration](ai-chat-en.md)
3. Configure and start the App in the new directory as in step 4 of the README. To roll back, stop the new App, restore the hardware support, shared Router and default App from the old directory using the old version's procedure, then start the old App. [Installation and startup](../README.md#4-configure-the-board-and-start-the-app)

If you used the full package and want to restore old settings, the installer starts the new App automatically. After installation, run `arduino-app-cli app stop <new-directory>`, then `sudo systemctl stop xgoduck-ai-hardware.service`. Restore the data listed above, keeping permissions, ownership and the newly generated `data/native/`. After checking it, run `sudo systemctl start xgoduck-ai-hardware.service`, then `arduino-app-cli app start --no-prepare <new-directory>`, and verify the installation.

## Verifying the Installation

Once the first startup and dependency preparation finish, keep the servos unloaded and run `sudo systemctl reboot` once. Reconnect over Wi-Fi SSH, wait for the web pages and API, and confirm that the boot ID changed, the default App started automatically and `/api/version` is correct. Existing settings and calibration should remain. Check the MCU, servos, IMU and optional ToF sensor according to what is wired.

On a first install without account binding, USB audio or internet access, voice does not have to be online. Record the missing setup as unfinished. Voice process crashes and dependency errors still need attention. Require voice cloud connectivity and audio readiness only when the account is bound, the audio hardware is complete and internet access is available. The normal reboot check does not require going offline; an offline cold boot can be tested after setup.

## Release Files

All three packages use the same source version. Keep the source ZIP at `packages/xgoduck_ai.zip` and update its `.sha256` with it. Build a versioned `.ard` on a UNO Q with `python3 tools/package-ai-app.py --release`, so each version has its own installation directory. Build the full package with the same version's `.ard`, so that its scripts, installation directory and manifest match. [Building and recovering the precompiled package](ai-chat-en.md#precompiled-uno-q-release)

Stage this version's `.ard`, installer, instructions, runtime image, upload tools and `debs/` in a dedicated directory. Keep a factory `/var/lib/dpkg/status` for each target image. Prepare the dependencies in a Debian 13 ARM64 build environment with an updated APT index, then create the final ZIP with Python 3.9+.

```bash
bash tools/prepare-full-debs.sh build/full/debs baselines/*.status
python3 tools/package-ai-app.py --full-bundle build/full
```

The repository keeps a [list of required packages](../tools/full-bundle-packages.txt) with the source, including `python3-dbus`, the Router's `socat`, `v4l-utils` and its matching `libv4l2rds0t64`. The preparation script keeps versions already selected in the staging directory, downloads missing packages from Debian, resolves dependencies against each image's status, and rebuilds `debs/Packages`. The final packaging command checks the list, the index, and each deb's size and SHA-256. It writes `dist/xgoduck-ai-unoq-full.zip` and its `.sha256` only if they pass, and regenerates `SHA256SUMS` inside the package.

Name the release assets `xgoduck-ai-unoq.ard` and `xgoduck-ai-unoq-full.zip`. Generate a `.sha256` for each of these final names, upload them together, and mark the release as latest. Use the fixed asset names only for publishing; the directory inside the `.ard` keeps its version number. Older Luwu Dynamics versions are under the matching tag in [GitHub Releases](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/releases).

If only documents change and the version stays the same, also update the source ZIP, the documents and `build-manifest.json` inside the `.ard`, and put the new `.ard` into the full package. Keep the full package's `INSTALL.txt` identical to `docs/full-install.txt`, and update its `SHA256SUMS` and the checksum files of all three packages. Keep the old checksums that earlier hardware tests refer to, and state whether the new archive was installed on hardware again. A documentation-only repack must not be described as hardware-tested.
