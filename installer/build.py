#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (C) 2026 Avnet
"""Build the XGO-Duck /IOTCONNECT install ZIP on a PC. No UNO Q is needed.

Starts from Luwu Dynamics' 0.3.6 offline bundle and keeps its Docker image, Debian packages, upload tools and
compiled STM32 firmware. The App source is replaced with this repository's, and the /IOTCONNECT SDK is added to the
bundled Python environment. Stops if the sketch no longer matches the firmware, or if requirements.txt needs a
package that isn't bundled.

    python3 installer/build.py [--base xgoduck-ai-unoq-full.zip]

The base bundle and SDK wheels are downloaded to dist/cache/ if needed. Writes dist/xgoduck-iotconnect-<version>.zip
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

VERSION = '1.0.0'

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = ROOT / 'dist/cache'
BASE_URL = 'https://github.com/LuwuDynamics/xgoduck_runtime_arduino/releases/download/v0.3.6/xgoduck-ai-unoq-full.zip'
BASE_SHA256 = 'da76986c0de9f1150103ee1e226ac663602c36947431ef22add971462cae99ed'
BASE_STEM = 'xgoduck-ai-0-3-6-unoq'
# Pure Python wheels added to the base environment. Their dependencies are already in it.
WHEELS = {
    'iotconnect-lib==2.1.0': '60389561237607339666c67be37ca55b21f1d4f88a1d5a2e7e8bc7d190894547',
    'iotconnect-sdk-lite==1.3.0': 'd2fc4914bd210fa48d6eef82bc4c39a640c135f841ac640c3825bbdf90bfaab5',
}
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
            print('Downloading', BASE_URL, flush=True)
            path.parent.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix('.part')
            with urllib.request.urlopen(BASE_URL) as source, partial.open('wb') as target:
                shutil.copyfileobj(source, target)
            partial.replace(path)
    if digest(path) != BASE_SHA256:
        raise ValueError(f"{path} is not Luwu Dynamics' 0.3.6 full bundle.")
    return path


def get_wheels():
    folder = CACHE / 'wheels'
    folder.mkdir(parents=True, exist_ok=True)
    pins = folder / 'pins.txt'
    pins.write_text(''.join(f'{pin} --hash=sha256:{value}\n' for pin, value in WHEELS.items()))
    subprocess.run([sys.executable, '-m', 'pip', 'download', '-q', '--no-deps', '--only-binary=:all:',
                    '--require-hashes', '-r', str(pins), '-d', str(folder)], check=True)
    wheels = [path for path in sorted(folder.glob('*.whl')) if digest(path) in WHEELS.values()]
    if len(wheels) != len(WHEELS):
        raise ValueError('Could not get every pinned wheel.')
    return wheels


def check_requirements(base):
    def pins(text):
        return {line.strip() for line in text.splitlines() if line.strip()}
    wanted, have = pins((ROOT / 'python/requirements.txt').read_text()), pins(base) | set(WHEELS)
    if wanted != have:
        raise ValueError(f'python/requirements.txt differs from the bundled packages: {sorted(wanted ^ have)}')


def wheel_files(wheel):
    """Yield (path, content) as an installer would leave them in site-packages."""
    with zipfile.ZipFile(wheel) as archive:
        files = {name: archive.read(name) for name in archive.namelist() if not name.endswith('/')}
    if any('.data/' in name or name.endswith('entry_points.txt') for name in files):
        raise ValueError(f'{wheel.name} is not a plain pure Python wheel.')
    record = next(name for name in files if name.endswith('.dist-info/RECORD'))
    info = record.rsplit('/', 1)[0]
    for name, content in ((f'{info}/INSTALLER', b'uv'), (f'{info}/REQUESTED', b'')):
        files[name] = content
        files[record] += f'{name},,\n'.encode()
    return sorted(files.items())


def build_ard(base_ard, output, wheels):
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
            for name, content in wheel_files(wheel):
                if f'{SITE}/{name}' in kept:
                    raise ValueError(f'{name} is already in the base environment.')
                add(f'{SITE}/{name}', content)

        hashes = {}
        for path in packager.selected(ROOT):
            name, content = path.relative_to(ROOT).as_posix(), path.read_bytes()
            if name == MANIFEST.as_posix():
                continue
            hashes[name] = hashlib.sha256(content).hexdigest()
            add(f'src/{name}', content, 0o755 if path.stat().st_mode & 0o100 else 0o644)
        add(f'src/{MANIFEST.as_posix()}', firmware_json)
        add('src/build-manifest.json', (json.dumps(dict(
            app='XGO-Duck AI', version=(ROOT / 'version.txt').read_text().strip(), installer_version=VERSION,
            source_commit=git('rev-parse', 'HEAD'), local_changes=bool(git('status', '--porcelain')),
            base_bundle_sha256=BASE_SHA256, sha256=hashes), indent=2) + '\n').encode())


def build(base, output):
    wheels = get_wheels()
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
        build_ard(base_ard, stage / f"xgoduck-iotconnect-{VERSION.replace('.', '-')}.ard", wheels)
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
