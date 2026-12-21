#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
"""Build the XGO-Duck /IOTCONNECT install ZIP on a PC. No UNO Q is needed.

Starts from Luwu Dynamics' 0.3.6 offline bundle and keeps its Docker image, Debian packages, upload tools and
compiled STM32 firmware. The App source is replaced with this repository's. The /IOTCONNECT SDK, its file-upload
and video-streaming dependencies, and the Piper text-to-speech engine are added to the bundled Python environment,
and the Piper voice to the App. Stops if the sketch no longer matches the firmware, or if requirements.txt needs a
package that isn't bundled.

    python3 installer/build.py [--base xgoduck-ai-unoq-full.zip]

The base bundle, wheels and voice are downloaded to dist/cache/ if needed. Writes dist/xgoduck-iotconnect-<version>.zip
and its .sha256.
"""
import argparse
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

VERSION = '1.2.0'

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = ROOT / 'dist/cache'
BASE_URL = 'https://github.com/LuwuDynamics/xgoduck_runtime_arduino/releases/download/v0.3.6/xgoduck-ai-unoq-full.zip'
BASE_SHA256 = 'da76986c0de9f1150103ee1e226ac663602c36947431ef22add971462cae99ed'
BASE_STEM = 'xgoduck-ai-0-3-6-unoq'
# Wheels added to the base environment, for Linux ARM64 and Python 3.13. With the base environment's packages they
# are the complete dependency set (resolved with the base versions as constraints).
WHEELS = {
    # /IOTCONNECT SDK
    'iotconnect-lib==2.1.0': '60389561237607339666c67be37ca55b21f1d4f88a1d5a2e7e8bc7d190894547',
    'iotconnect-sdk-lite==1.3.0': 'd2fc4914bd210fa48d6eef82bc4c39a640c135f841ac640c3825bbdf90bfaab5',
    # Snapshot upload to Telemetry Files (the SDK's aws-s3 extra) and Kinesis Video signaling
    'boto3==1.44.23': 'f26832f5e8cc798122c6933390256bf08c741e3b28ec58054dad1947b0d2364f',
    'botocore==1.44.23': '881ae605df66fd9e45da8c8147ca20807a553bdf253da7432321db5c51b4bac8',
    's3transfer==0.19.3': '24eb7535804306355e31c952a90022bf5b2f9d760f9a11062c7493a217c08553',
    'jmespath==1.1.0': 'a5663118de4908c91729bea0acadca56526eb2698e83de10cd116ae0f4e97c64',
    'python-dateutil==2.9.0.post0': 'a8b2bc7bffae282281c8140a97d3aa9c14da0b136dfe83f850eea9a5f7470427',
    'six==1.17.0': '4721f391ed90541fddacab5acf947aa0d3dc7d27b2e1e8eda2be8970586c3274',
    # Live video (WebRTC)
    'aiortc==1.17.2': '905a300c98cd03b3f4c3996c8f00a1c0311df552a060a3caf08b87f935ecaa22',
    'aioice==0.15.1': 'f1830fde71051f2cd91405c8a306a263be55967c65da248495380f53c56aca55',
    'av==19.1.0': 'b12898d1d6179ebd544e9b10b857396f9656cb654c3c2ae0056772c06c10ddf0',
    'cryptography==51.0.1': 'ebbced27e4707c8871ba65533b3375a2686592f14a5e928d8006ecce8d548c95',
    'dnspython==2.9.2': 'af15f7d385a6ae2fb35a796fde2138004c8c42c7389090e2addc83e3b3340fd8',
    'google-crc32c==1.9.1': '0384ff7a0ffe14efc6d11f69e0e793f35ab0932a4dc424f5ed25b0e0a324fc68',
    'ifaddr==0.2.0': '085e0305cfe6f16ab12d72e2024030f5d52674afad6911bb1eee207177b8a748',
    'pyee==16.1.0': '45aaa35313906a780c539bd640ffba106d86dd63d3fd46b76d718bd611682995',
    'pylibsrtp==1.1.0': '5fc8b2ae5b5c3de52b2d96c295c27eac5e0c071be121da5622ee58c3434d925c',
    'pyopenssl==26.5.1': '4bac4bdf7c4a8004318afbf6291b0a67da0ac5c83c70a277215cd7a846f5df1c',
    'websockets==17.4': 'c74954409ea5789f7a60daa5f94580c00ad0b60b20751c47b35c4784877b5057',
    # Offline text to speech (GPL-3.0; bundles espeak-ng)
    'piper-tts==1.9.1': '3e836518b8d8d2567d639399b974a99f97c9d0e990c3ca79470c837e21201224',
    'pathvalidate==3.3.1': '5263baab691f8e1af96092fa5137ee17df5bdfbd6cff1fcac4d6ef4bc2e1735f',
}
WHEEL_PLATFORM = ['--platform', 'manylinux_2_28_aarch64', '--platform', 'manylinux_2_26_aarch64',
                  '--platform', 'manylinux_2_17_aarch64', '--platform', 'manylinux2014_aarch64',
                  '--python-version', '3.13', '--implementation', 'cp']
# Piper voice: LJ Speech, trained on a public-domain dataset (see its MODEL_CARD).
VOICE_URL = 'https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/ljspeech/medium/'
VOICE_FILES = {
    'en_US-ljspeech-medium.onnx': '6f52a751e2349abe7a76735eb09dc1875298c77ea2342ffd2fef79ff81b87f22',
    'en_US-ljspeech-medium.onnx.json': '141d612cc0a95ed7efc1ca936b845c2364967f2e9217c5dbfcf69fc4d6c65860',
    'MODEL_CARD': None,
}
VOICE_DIR = 'models/tts'
SITE = 'prebuild/.venv/lib/python3.13/site-packages'
BUNDLE_FILES = {
    'install.sh': HERE / 'install.sh',
    'iotconnect.sh': HERE / 'iotconnect.sh',
    'INSTALL.txt': HERE / 'INSTALL.txt',
    'board-iotconnect.sh': ROOT / 'cloud/tools/board-iotconnect.sh',
    'xgoduck-template.json': ROOT / 'cloud/templates/xgoduck-template.json',
}

sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tools/ai-support'))
from full_bundle import debian_index
from release_firmware import MANIFEST, firmware_manifest


def load_packager():
    spec = importlib.util.spec_from_file_location('package_ai_app', ROOT / 'tools/package-ai-app.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def digest(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def get_base(path):
    if path is None:
        path = CACHE / 'xgoduck-ai-unoq-full-0.3.6.zip'
        if not path.is_file():
            download(BASE_URL, path)
    if digest(path) != BASE_SHA256:
        raise ValueError(f"{path} is not Luwu Dynamics' 0.3.6 full bundle.")
    return path


def get_wheels():
    folder = CACHE / 'wheels'
    folder.mkdir(parents=True, exist_ok=True)
    pins = folder / 'pins.txt'
    pins.write_text(''.join(f'{pin} --hash=sha256:{value}\n' for pin, value in WHEELS.items()))
    subprocess.run([sys.executable, '-m', 'pip', 'download', '-q', '--no-deps', '--only-binary=:all:', *WHEEL_PLATFORM,
                    '--require-hashes', '-r', str(pins), '-d', str(folder)], check=True)
    wheels = [path for path in sorted(folder.glob('*.whl')) if digest(path) in WHEELS.values()]
    if len(wheels) != len(WHEELS):
        raise ValueError('Could not get every pinned wheel.')
    return wheels


def download(url, path):
    print('Downloading', url, flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + '.part')
    with urllib.request.urlopen(url) as source, partial.open('wb') as target:
        shutil.copyfileobj(source, target)
    partial.replace(path)


def get_voice():
    folder = CACHE / 'voice'
    files = {}
    for name, value in VOICE_FILES.items():
        path = folder / name
        if not path.is_file():
            download(VOICE_URL + name, path)
        if value is not None and digest(path) != value:
            raise ValueError(f'{path} does not match its pinned SHA-256.')
        files[name] = path.read_bytes()
    if b'public domain' not in files['MODEL_CARD']:
        raise ValueError('The Piper voice is no longer marked as trained on public-domain data.')
    return files


def check_requirements(base):
    def pins(text):
        return {line.strip() for line in text.splitlines() if line.strip()}
    wanted, have = pins((ROOT / 'python/requirements.txt').read_text()), pins(base) | set(WHEELS)
    if wanted != have:
        raise ValueError(f'python/requirements.txt differs from the bundled packages: {sorted(wanted ^ have)}')


def wheel_files(wheel):
    """Yield (path, content, mode) as an installer would leave them in site-packages.

    Console scripts and .data/data files (Piper's build files) aren't needed, so they're left out.
    Any other .data/ folder would install outside site-packages, so it stops the build.
    """
    with zipfile.ZipFile(wheel) as archive:
        files = {info.filename: (archive.read(info), 0o755 if (info.external_attr >> 16) & 0o111 else 0o644)
                 for info in archive.infolist() if not info.filename.endswith('/')}
    dropped = {name for name in files if '.data/data/' in name or '.data/scripts/' in name}
    if any('.data/' in name for name in set(files) - dropped):
        raise ValueError(f'{wheel.name} installs files outside site-packages.')
    for name in dropped:
        del files[name]
    record = next(name for name in files if name.endswith('.dist-info/RECORD'))
    info = record.rsplit('/', 1)[0]
    lines = [line for line in files[record][0].decode().splitlines(True) if line.split(',', 1)[0] not in dropped]
    files[record] = (''.join(lines).encode(), 0o644)
    for name, content in ((f'{info}/INSTALLER', b'uv'), (f'{info}/REQUESTED', b'')):
        files[name] = (content, 0o644)
        files[record] = (files[record][0] + f'{name},,\n'.encode(), 0o644)
    return sorted((name, content, mode) for name, (content, mode) in files.items())


def build_ard(base_ard, output, wheels, voice):
    stem = output.stem
    packager = load_packager()
    with tarfile.open(base_ard, 'r:gz') as base, tarfile.open(output, 'w:gz', compresslevel=6) as target:
        def read(name):
            return base.extractfile(f'{BASE_STEM}/{name}').read()

        check_requirements(read('src/python/requirements.txt').decode())
        firmware_json = read(f'src/{MANIFEST.as_posix()}')
        if json.loads(firmware_json) != firmware_manifest(
                ROOT, hashlib.sha256(read('prebuild/sketch.fw')).hexdigest()):
            raise ValueError('The sketch or its build tools changed, so the bundled STM32 firmware is out of date. '
                             'Build a new .ard on a UNO Q (tools/package-ai-app.py --release).')

        def add(name, content, mode=0o644):
            member = tarfile.TarInfo(f'{stem}/{name}')
            member.size, member.mode = len(content), mode
            # A clean checkout always gives the same archive.
            member.mtime = commit_time
            target.addfile(member, io.BytesIO(content))

        def git(*args):
            return subprocess.check_output(['git', '-C', str(ROOT), *args], text=True).strip()
        commit_time = int(git('log', '-1', '--format=%ct'))

        requirements = (ROOT / 'python/requirements.txt').read_bytes()
        release = read('release.yaml').decode().replace('release_label: 0.3.6\n', f'release_label: {VERSION}\n')
        release = release.replace('name: XGO Duck AI\n', 'name: XGO-Duck AI\n')
        if f'release_label: {VERSION}\n' not in release or 'name: XGO-Duck AI\n' not in release:
            raise ValueError('Unexpected release.yaml in the base bundle.')
        replaced = {'release.yaml': release.encode(), 'prebuild/installed_requirements.txt': requirements}

        kept = set()
        for member in base.getmembers():
            if member.name.split('/', 1)[0] != BASE_STEM or '..' in Path(member.name).parts:
                raise ValueError(f'Unexpected path in the base release: {member.name}')
            name = member.name[len(BASE_STEM) + 1:]
            if name == 'src' or name.startswith('src/'):
                continue
            if name in replaced:
                add(name, replaced[name])
                continue
            content = base.extractfile(member) if member.isfile() else None
            member.name = f'{stem}/{name}'.rstrip('/')
            if member.islnk():
                raise ValueError(f'Unexpected hard link in the base release: {name}')
            # Drop the long-path header, which would restore the old name.
            member.pax_headers = {}
            target.addfile(member, content)
            kept.add(name)

        for wheel in wheels:
            for name, content, mode in wheel_files(wheel):
                if f'{SITE}/{name}' in kept:
                    raise ValueError(f'{name} is already in the base environment.')
                add(f'{SITE}/{name}', content, mode)

        hashes = {}
        for path in packager.selected(ROOT):
            name, content = path.relative_to(ROOT).as_posix(), path.read_bytes()
            if name == MANIFEST.as_posix():
                continue
            hashes[name] = hashlib.sha256(content).hexdigest()
            add(f'src/{name}', content, 0o755 if path.stat().st_mode & 0o100 else 0o644)
        for name, content in voice.items():
            hashes[f'{VOICE_DIR}/{name}'] = hashlib.sha256(content).hexdigest()
            add(f'src/{VOICE_DIR}/{name}', content)
        add(f'src/{MANIFEST.as_posix()}', firmware_json)
        add('src/build-manifest.json', (json.dumps(dict(
            app='XGO-Duck AI', version=(ROOT / 'version.txt').read_text().strip(), installer_version=VERSION,
            source_commit=git('rev-parse', 'HEAD'), local_changes=bool(git('status', '--porcelain')),
            base_bundle_sha256=BASE_SHA256, sha256=hashes), indent=2) + '\n').encode())


def build(base, output):
    wheels, voice = get_wheels(), get_voice()
    stem = output.stem
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.xgoduck-', dir=output.parent) as temporary:
        work = Path(temporary)
        stage = work / 'stage'
        with zipfile.ZipFile(base) as archive:
            archive.extractall(stage)
        for name in ('install.sh', 'INSTALL.txt', 'SHA256SUMS'):
            (stage / name).unlink()
        # The installer finds the App folder from this name. App CLI doesn't accept dots in it.
        base_ard = stage / f'{BASE_STEM}.ard'
        build_ard(base_ard, stage / f"xgoduck-iotconnect-{VERSION.replace('.', '-')}.ard", wheels, voice)
        base_ard.unlink()
        for name, source in BUNDLE_FILES.items():
            shutil.copyfile(source, stage / name)
        for name, (size, value) in debian_index(stage).items():
            deb = stage / 'debs' / name
            if deb.stat().st_size != size or digest(deb) != value:
                raise ValueError(f'Debian package does not match its index: {name}')

        files = sorted(path for path in stage.rglob('*') if path.is_file())
        sums = ''.join(f'{digest(path)}  {path.relative_to(stage).as_posix()}\n' for path in files)
        (stage / 'SHA256SUMS').write_text(sums)
        packed = work / output.name
        with zipfile.ZipFile(packed, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for path in [*files, stage / 'SHA256SUMS']:
                info = zipfile.ZipInfo(f'{stem}/{path.relative_to(stage).as_posix()}')
                info.external_attr = (0o755 if path.suffix == '.sh' else 0o644) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                with path.open('rb') as source, archive.open(info, 'w') as target:
                    shutil.copyfileobj(source, target, 1024 * 1024)
        packed.replace(output)
    value = digest(output)
    output.with_name(output.name + '.sha256').write_text(f'{value}  {output.name}\n')
    print(output)
    print(output.stat().st_size, 'bytes; SHA256', value)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--base', type=Path, help="Luwu Dynamics' 0.3.6 full bundle, if already downloaded")
    args = parser.parse_args()
    try:
        build(get_base(args.base), ROOT / f'dist/xgoduck-iotconnect-{VERSION}.zip')
    except (OSError, ValueError, KeyError, tarfile.TarError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        sys.exit(f'Build failed: {error}')
