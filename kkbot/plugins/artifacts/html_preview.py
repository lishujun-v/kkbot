"""Embed a bounded set of workspace assets in an isolated HTML preview."""
import base64
from html import escape
from html.parser import HTMLParser
from posixpath import dirname, join, normpath
from urllib.parse import unquote, urlsplit


class HTMLPreview(HTMLParser):
    def __init__(self, path, read):
        super().__init__(convert_charrefs=False)
        self.path = path
        self.read = read
        self.remaining = 2 * 1024 * 1024
        self.assets = {}
        self.edits = []
        self.source_line = 1
        self.line_start = 0

    def asset(self, value, stylesheet):
        try:
            parsed = urlsplit(value)
        except ValueError:
            return None
        relative = unquote(parsed.path)
        if parsed.scheme or parsed.netloc or not relative or relative.startswith('/'):
            return None
        path = normpath(join(dirname(self.path), relative))
        key = path, stylesheet
        if key not in self.assets and len(self.assets) < 24 and self.remaining:
            self.assets[key] = None
            try:
                data, mime, status = self.read(path, self.remaining)
            except (OSError, ValueError):
                return None
            if status != 200 or len(data) > self.remaining:
                return None
            if stylesheet and path.lower().endswith('.css') and mime == 'text/plain':
                mime = 'text/css;charset=utf-8'
            elif stylesheet or not mime.startswith('image/'):
                return None
            encoded = base64.b64encode(data).decode('ascii')
            self.assets[key] = f'data:{mime};base64,{encoded}'
        url = self.assets.get(key)
        if url and len(url) <= self.remaining:
            self.remaining -= len(url)
            return url
        return None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        stylesheet = tag == 'link' and 'stylesheet' in (attributes.get('rel') or '').lower().split()
        if not stylesheet and tag != 'img':
            return
        attr = 'href' if stylesheet else 'src'
        if not (value := attributes.get(attr)):
            return
        if not (url := self.asset(value, stylesheet)):
            return
        original = self.get_starttag_text()
        rendered = [f'<{tag} {attr}="{url}"']
        for name, value in attrs:
            if name not in (attr, 'srcset'):
                rendered.append(f' {name}' if value is None else f' {name}="{escape(value, quote=True)}"')
        rendered.append(' />' if original.endswith('/>') else '>')
        line, col = self.getpos()
        while self.source_line < line:
            self.line_start = self.text.index('\n', self.line_start) + 1
            self.source_line += 1
        offset = self.line_start + col
        self.edits.append((offset, offset + len(original), ''.join(rendered)))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def render(self, text):
        self.text = text
        try:
            self.feed(text)
            self.close()
        except (AssertionError, ValueError):
            return text
        result, start = [], 0
        for begin, end, replacement in self.edits:
            result.extend((text[start:begin], replacement))
            start = end
        result.append(text[start:])
        return ''.join(result)
