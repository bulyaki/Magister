"""Package an already-built target. Run from a checkout with a locked Cargo graph."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import zipfile

TARGETS = {
    'macos-arm64': 'aarch64-apple-darwin',
    'windows-x64': 'x86_64-pc-windows-msvc',
    'linux-arm64': 'aarch64-unknown-linux-gnu',
    'linux-x64': 'x86_64-unknown-linux-gnu',
}


def notices(target, out):
    data = json.loads(subprocess.check_output([
        'cargo', 'metadata', '--locked', '--format-version', '1', '--filter-platform', target]))
    # Some monorepos omit the upstream MIT license in individual crate archives.
    fallback = {'jsonschema-graph': 'jsonschema', 'jsonschema-regex': 'jsonschema',
                'jsonschema-value': 'jsonschema', 'vsimd': 'simd', 'uuid-simd': 'simd'}
    for pkg in data['packages']:
        if not pkg['source']:
            continue
        directory = Path(pkg['manifest_path']).parent
        files = sorted(p for p in directory.iterdir() if p.is_file() and
                       p.name.lower().startswith(('license', 'notice', 'copying')))
        if not files and pkg['name'] in fallback:
            files = [Path('docs/licenses')/(fallback[pkg['name']]+'-MIT.txt')]
        if not files:
            raise ValueError('Missing license for '+pkg['name'])
        print(pkg['name'], pkg['version'], pkg['license'], file=out)
        for path in files:
            print(path.read_text(encoding='utf-8'), file=out)


def package(platform, binaries, output):
    windows = platform == 'windows-x64'
    name = 'magister-'+platform
    output.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output) as tmp:
        root = Path(tmp)/name
        root.mkdir()
        for item in ['LICENSE', 'docs/Notices.md', 'requirements.txt', 'scripts/models.py',
                     'scripts/client.py', 'demo/preview.py', 'sdk/python/magister_sdk.py',
                     'platform/third_party/onnxruntime/LICENSE']:
            path = root/item
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(item, path)
        shutil.copyfile('docs/Preview.md', root/'START-HERE.md')
        for filename in (['magister.exe', 'windows_capture.dll'] if windows else ['magister']):
            shutil.copyfile(binaries/filename, root/filename)
            (root/filename).chmod(0o755)
        with (root/'THIRD-PARTY.txt').open('w', encoding='utf-8') as out:
            notices(TARGETS[platform], out)
        if windows:
            dest = output/(name+'.zip')
            with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as archive:
                for file in sorted(root.rglob('*')):
                    if file.is_file():
                        archive.write(file, file.relative_to(tmp))
        else:
            dest = output/(name+'.tar.gz')
            def normalize(item):
                item.uid = item.gid = 0
                item.uname = item.gname = ''
                item.mode = 0o755 if item.isdir() or item.name.endswith('/magister') else 0o644
                return item
            with tarfile.open(dest, 'w:gz') as archive:
                archive.add(root, arcname=name, filter=normalize)
        print(dest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=TARGETS)
    parser.add_argument('binaries', type=Path)
    parser.add_argument('output', type=Path)
    package(**vars(parser.parse_args()))
