"""Publish only static resources and explicitly selected downloads."""
import argparse
import hashlib
import re
import shutil
import tempfile
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

ROOT = Path(__file__).resolve().parents[1]
FILES = ('index.html', 'site.css', 'demo.js', 'logo.png')
PLATFORMS = {
    'windows-x64-wsl2.zip': ('Windows 11 · x64', '需要 WSL 2 和 Ubuntu，未签名'),
    'macOS-arm64.dmg': ('macOS · Apple Silicon', '临时签名，尚未公证'),
    'macOS-x64.dmg': ('macOS · Intel', '尚未实机验证'),
    'linux-amd64.deb': ('Linux · amd64', 'Debian / Ubuntu，尚未实机验证'),
    'linux-arm64.deb': ('Linux · ARM64', 'Debian / Ubuntu，尚未实机验证'),
    'linux-x86_64.AppImage': ('Linux · x64 AppImage', '尚未实机验证'),
    'linux-arm64.AppImage': ('Linux · ARM64 AppImage', '尚未实机验证'),
}


def download(package, stage, preview):
    match = re.fullmatch(r'kkbot-([0-9]+\.[0-9]+\.[0-9]+)-(.+)', package.name)
    if not match or match[2] not in PLATFORMS or package.is_symlink():
        raise ValueError(package.name)
    label, status = PLATFORMS[match[2]]
    target = stage / package.name
    shutil.copyfile(package, target)
    checksum = hashlib.sha256()
    with target.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(chunk)
    digest = checksum.hexdigest()
    (stage / (target.name + '.sha256')).write_text(f'{digest}  {target.name}\n')
    size = target.stat().st_size / 1048576
    note = f'<small>{status}</small>' if preview else ''
    return (f'<div><a href="./{target.name}" download>{label} ↓</a>'
            f'<small>v{match[1]} · {size:.1f} MB · <a href="./{target.name}.sha256">SHA256</a></small>'
            f'{note}</div>')


def build(output, packages=(), *, preview=False):
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        stage = Path(tmp) / 'site'
        stage.mkdir(mode=0o755)
        for filename in FILES:
            source = ROOT / 'site' / filename
            if source.is_symlink():
                raise ValueError(filename)
            shutil.copyfile(source, stage / filename)
        links = [download(package, stage, preview) for package in packages]
        if links:
            index = stage / 'index.html'
            heading = '测试版下载' if preview else '下载个人版'
            section = f'<div id="releases"><strong>{heading}</strong>{"".join(links)}</div>'
            html, count = re.subn(r'<div id="releases">.*?</div>', section, index.read_text(encoding='utf-8'))
            if count != 1:
                raise ValueError('Expected one download section')
            html = html.replace('版本信息 ↓', heading + ' ↓').replace('查看版本 ↓', heading + ' ↓')
            index.write_text(html, encoding='utf-8')
        bundle = Path(tmp) / 'kkbot-site.zip'
        with ZipFile(bundle, 'w') as archive:
            for path in stage.iterdir():
                archive.write(path, path.name, ZIP_DEFLATED if path.name in FILES else ZIP_STORED)
        target = output / 'site'
        if target.exists():
            target.rename(Path(tmp) / 'previous')
        stage.rename(target)
        bundle.replace(output / bundle.name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--preview', action='store_true', help='Label unverified test installers')
    parser.add_argument('packages', type=Path, nargs='*')
    args = parser.parse_args()
    build(ROOT / 'dist', args.packages, preview=args.preview)
