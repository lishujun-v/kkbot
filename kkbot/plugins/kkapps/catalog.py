"""Validate and discover local KKApps packages."""
import os
import re
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import yaml
from yaml.events import AliasEvent

_CONTENT = '/kkapps-content'
APP_ID = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*(?:\.[a-z0-9]+(?:-[a-z0-9]+)*)+')
_NUMBER = r'(?:0|[1-9][0-9]*)'
_PRERELEASE = rf'(?:{_NUMBER}|[0-9]*[a-zA-Z-][0-9a-zA-Z-]*)'
_VERSION = re.compile(
    rf'{_NUMBER}\.{_NUMBER}\.{_NUMBER}'
    rf'(?:-{_PRERELEASE}(?:\.{_PRERELEASE})*)?(?:\+[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*)?'
)
ICON_TYPES = {'.png': 'image/png', '.webp': 'image/webp'}
_MANIFEST_LIMIT = 32 * 1024
_DIR_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY


class ManifestError(ValueError):
    """A package fails the KKApps manifest contract."""


class ManifestLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(AliasEvent):
            raise ManifestError('app.yaml 不支持 YAML 别名')
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        fields = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in fields:
                raise ManifestError('app.yaml 的键必须是唯一的字符串')
            fields[key] = self.construct_object(value_node, deep=deep)
        return fields


def path_parts(value):
    if not isinstance(value, str) or not value or '\\' in value or any(
        ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF for char in value
    ):
        raise ManifestError('路径必须为包内相对路径')
    parts = value.split('/')
    if any(not part or part.startswith('.') for part in parts):
        raise ManifestError('路径不能含绝对路径、空段、点段或隐藏文件')
    return tuple(parts)


@contextmanager
def directory(path, *, parent=None):
    fd = os.open(path, _DIR_FLAGS, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def open_file(package, parts):
    """Open relative to the package fd so path checks survive concurrent renames."""
    parent = os.dup(package)
    try:
        for part in parts[:-1]:
            child = os.open(part, _DIR_FLAGS, dir_fd=parent)
            os.close(parent)
            parent = child
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    finally:
        os.close(parent)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ManifestError('资源必须为普通文件')
        return os.fdopen(fd, 'rb')
    except BaseException:
        os.close(fd)
        raise


def ensure_file(package, parts, field):
    try:
        with open_file(package, parts):
            pass
    except (OSError, ManifestError) as error:
        raise ManifestError(f'{field} 必须指向可读的包内普通文件，不能使用符号链接') from error


def read_fields(value, keys, required, label):
    if not isinstance(value, dict):
        raise ManifestError(f'{label} 必须是映射')
    missing = required - value.keys()
    unknown = value.keys() - keys
    if missing:
        raise ManifestError(f'{label} 缺少字段：{", ".join(sorted(missing))}')
    if unknown:
        raise ManifestError(f'{label} 有未知字段：{", ".join(sorted(unknown))}')
    return value


def read_text(value, key, limit):
    text = value[key]
    if not isinstance(text, str) or not text.strip() or len(text) > limit:
        raise ManifestError(f'{key} 必须是 1–{limit} 字符的非空文本')
    return text.strip()


@dataclass(frozen=True)
class App:
    id: str
    name: str
    version: str
    description: str
    category: str
    web_root: tuple[str, ...]
    entry: tuple[str, ...]
    icon: tuple[str, ...] | None

    def summary(self):
        return {
            'id': self.id, 'name': self.name, 'version': self.version,
            'description': self.description, 'category': self.category,
            'entry_url': f'{_CONTENT}/{self.id}/web/{quote("/".join(self.entry))}',
            'icon_url': f'{_CONTENT}/{self.id}/icon' if self.icon else None,
        }


def read_app(package, dirname):
    try:
        with open_file(package, ('app.yaml',)) as stream:
            raw = stream.read(_MANIFEST_LIMIT + 1)
    except OSError as error:
        raise ManifestError('缺少可读的 app.yaml，不能使用符号链接') from error
    if len(raw) > _MANIFEST_LIMIT:
        raise ManifestError('app.yaml 不能超过 32 KiB')
    try:
        data = yaml.load(raw.decode('utf-8'), Loader=ManifestLoader)
    except ManifestError:
        raise
    except (ValueError, yaml.YAMLError, RecursionError) as error:
        raise ManifestError('app.yaml 必须是有效的 UTF-8 YAML') from error
    required = {'manifest_version', 'id', 'name', 'version', 'runtime', 'web'}
    data = read_fields(data, required | {'description', 'category', 'icon', 'agent'}, required, 'app.yaml')
    if type(data['manifest_version']) is not int or data['manifest_version'] != 1:
        raise ManifestError('manifest_version 必须为整数 1')
    app_id = read_text(data, 'id', 128)
    if app_id != data['id'] or not APP_ID.fullmatch(app_id) or app_id != dirname:
        raise ManifestError('id 必须形如 local.focus-timer，且与应用目录同名')
    version = read_text(data, 'version', 128)
    if version != data['version'] or not _VERSION.fullmatch(version):
        raise ManifestError('version 必须使用 SemVer，例如 1.0.0')
    if data['runtime'] != 'web-static':
        raise ManifestError('runtime 必须为 web-static')
    web = read_fields(data['web'], {'root', 'entry'}, {'root', 'entry'}, 'web')
    web_root, entry = path_parts(web['root']), path_parts(web['entry'])
    if Path(entry[-1]).suffix.lower() != '.html':
        raise ManifestError('web.entry 必须为 .html 文件')
    ensure_file(package, web_root + entry, 'web.entry')
    icon = path_parts(data['icon']) if 'icon' in data else None
    if icon:
        if Path(icon[-1]).suffix.lower() not in ICON_TYPES:
            raise ManifestError('icon 必须为 PNG 或 WebP 文件')
        ensure_file(package, icon, 'icon')
    return App(
        app_id, read_text(data, 'name', 100), version,
        read_text(data, 'description', 500) if 'description' in data else '',
        read_text(data, 'category', 50) if 'category' in data else '其他',
        web_root, entry, icon,
    )


def validate_app(path):
    path = Path(os.path.abspath(path))
    with directory(path) as package:
        return read_app(package, path.name)


class AppCatalog:
    def __init__(self, root):
        self.root = root

    def scan(self):
        apps, issues = [], []
        try:
            with directory(self.root) as root:
                with os.scandir(root) as entries:
                    names = sorted(entry.name for entry in entries if not entry.name.startswith('.')
                                   and (entry.is_dir(follow_symlinks=False) or entry.is_symlink()))
                for name in names:
                    try:
                        with directory(name, parent=root) as package:
                            apps.append(read_app(package, name).summary())
                    except ManifestError as error:
                        issues.append({'directory': name, 'message': str(error)})
                    except OSError:
                        issues.append({'directory': name, 'message': '应用目录不可读或使用了符号链接'})
        except OSError:
            issues.append({'directory': 'apps', 'message': '应用根目录不可读或使用了符号链接'})
        return {'apps': apps, 'issues': issues}

    def describe(self, app_id):
        if len(app_id) > 128 or not APP_ID.fullmatch(app_id):
            raise ManifestError('无效的应用 ID')
        with directory(self.root) as root, directory(app_id, parent=root) as package:
            return read_app(package, app_id).summary()

    def open_asset(self, app_id, resource, *, preview=False):
        if not APP_ID.fullmatch(app_id) or len(app_id) > 128:
            raise ManifestError('无效的应用 ID')
        with directory(self.root) as root, directory(app_id, parent=root) as package:
            app = read_app(package, app_id)
            if resource is None:
                if not app.icon:
                    raise ManifestError('应用没有图标')
                return open_file(package, app.icon), ICON_TYPES[Path(app.icon[-1]).suffix.lower()]
            parts = path_parts(resource)
            if preview and parts != app.entry:
                raise ManifestError('浏览器验收只允许从应用入口启动')
            return open_file(package, app.web_root + parts), None
