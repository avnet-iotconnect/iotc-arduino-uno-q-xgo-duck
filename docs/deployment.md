# Installing, Updating and Building

To install XGO-Duck, follow [step 2 of the README](../README.md#2-install-xgo-duck-software).

## Updating and Rollback

Run the new version's installer the same way as a first install. It stops the running App, and copies the calibration,
settings, account binding and /IOTCONNECT certificate from the old one. The old App and its data stay in place.

If several XGO-Duck Apps are installed and none is the default App, the installer lists them and stops. Run it again with
`--from <app-folder>` for the one whose calibration belongs to this Duck, or `--fresh` to start without any.

To roll back, hold Duck up, stop the new App, and set up the old one from its folder. This needs internet access:

```sh
arduino-app-cli app stop /var/lib/arduino-app-cli/releases/xgoduck-iotconnect-1-2-0
cd <old-app-folder>
bash tools/install-ai-support.sh && sudo bash tools/router-2m.sh && arduino-app-cli app start "$PWD"
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| `The download is damaged` | Delete the ZIP and the extracted folder, and download again |
| `... MB free. The installer needs ... MB` | Delete the ZIP and Apps you no longer use, then run `install.sh` again |
| The install was interrupted | Run `install.sh` again |
| `not answering on port 9527` | Run `arduino-app-cli app logs /var/lib/arduino-app-cli/releases/xgoduck-iotconnect-1-2-0` |
| `Port 80 is already in use` | Stop the other web server on the board, then run `install.sh` again |

## Building the Install ZIP

On a PC with Python 3.11 or newer, commit your changes, set `VERSION` in [installer/build.py](../installer/build.py) and run:

```sh
python3 installer/build.py
```

It takes the runtime image, system packages and compiled STM32 firmware from Luwu Dynamics' 0.3.6 bundle, and adds this
repository's App, the /IOTCONNECT SDK, the file-upload, video and speech packages, and the Piper voice. Every download is
pinned by SHA-256. The first build downloads the bundle (about 470 MB), the wheels (about 85 MB) and the voice (63 MB).
It writes `dist/xgoduck-iotconnect-<version>.zip`.

The build stops if the sketch has changed, because the bundled firmware would no longer match it, or if
`python/requirements.txt` needs a package that isn't bundled.

Install the ZIP on a UNO Q, upload it to `s3://avnetpublicaccess/`, and update the version in the README and on this page.
Use a new version number for every upload.

The ZIP redistributes unmodified GPL packages from PyPI: `piper-tts` (GPL-3.0-or-later, with espeak-ng) and the x264
encoder bundled in `av` (GPL-2.0-or-later). Their licence texts are in the App's Python environment, under each
package's `.dist-info` folder. The Piper voice is trained on the public-domain LJ Speech dataset.
