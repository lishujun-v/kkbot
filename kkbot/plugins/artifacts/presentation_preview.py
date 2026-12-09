"""Render a local PowerPoint file to a bounded, static PDF preview."""
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore

PRESENTATION_TYPES = {'.ppt', '.pptx'}
PRESENTATION_LIMIT = 16 * 1024 * 1024
_CONVERSIONS = BoundedSemaphore(2)
_PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry">
 <item oor:path="/org.openoffice.Office.Common/Security/Scripting">
  <prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop>
  <prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop>
  <prop oor:name="DisableActiveContent" oor:op="fuse"><value>true</value></prop>
 </item>
</oor:items>
"""


class PresentationPreviewError(ValueError):
    def __init__(self, message, status=415):
        self.status = status
        super().__init__(message)


def presentation_pdf(data, suffix):
    signature = b'PK\x03\x04' if suffix == '.pptx' else bytes.fromhex('D0 CF 11 E0 A1 B1 1A E1')
    if not data.startswith(signature):
        raise PresentationPreviewError('文件内容与 PowerPoint 格式不符。')
    converter = shutil.which('soffice') or shutil.which('libreoffice')
    if not converter:
        macos = Path('/Applications/LibreOffice.app/Contents/MacOS/soffice')
        if macos.is_file():
            converter = str(macos)
    if not converter:
        raise PresentationPreviewError('预览演示文稿需要在 kkbot 运行环境中安装 LibreOffice。', 503)
    try:
        with _CONVERSIONS, TemporaryDirectory(prefix='kkbot-slides-') as temporary:
            directory = Path(temporary).resolve()
            profile = directory / 'profile'
            (profile / 'user').mkdir(parents=True)
            (profile / 'user' / 'registrymodifications.xcu').write_text(_PROFILE, encoding='utf-8')
            deck = directory / f'slides{suffix}'
            deck.write_bytes(data)
            subprocess.run(
                [converter, f'-env:UserInstallation={profile.as_uri()}', '--headless',
                 '--convert-to', 'pdf:impress_pdf_Export', '--outdir', str(directory), str(deck)],
                cwd=directory, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=25, check=True,
            )
            with (directory / 'slides.pdf').open('rb') as output:
                pdf = output.read(PRESENTATION_LIMIT + 1)
    except subprocess.TimeoutExpired:
        raise PresentationPreviewError('演示文稿预览生成超时，请重试。', 504) from None
    except (OSError, subprocess.CalledProcessError):
        raise PresentationPreviewError('无法生成演示文稿预览，文件可能已损坏或受密码保护。') from None
    if len(pdf) > PRESENTATION_LIMIT:
        raise PresentationPreviewError('演示文稿生成的 PDF 超过 16 MB 预览上限。', 413)
    if not pdf.startswith(b'%PDF-'):
        raise PresentationPreviewError('无法生成有效的演示文稿预览。')
    return pdf
