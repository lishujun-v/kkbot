"""Install skill-only Claude marketplace packages without executing repository code."""
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

NAME = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9._-]*')


def installed(root):
    return sorted(p for p in root.glob('*@*') if p.is_dir() and (p / 'skills').is_dir())


def enabled_skills(root):
    for package in installed(root):
        if not (package / '.disabled').exists():
            for path in sorted(package.glob('skills/*/SKILL.md')):
                yield f'{package.name}:{path.parent.name}', path


def install(root, source, selection=None):
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.install-', dir=root) as temp:
        repo = Path(source).expanduser()
        remote = not repo.is_dir()
        if remote:
            slug = source.removeprefix('https://github.com/').removesuffix('.git')
            if not re.fullmatch(r'[\w-]+/[\w.-]+', slug):
                raise ValueError('请输入 GitHub owner/repo 或本地 marketplace 目录')
            repo = Path(temp) / 'repo'
            subprocess.run(['git', 'clone', '--quiet', '--depth', '1', '--filter=blob:none', '--sparse',
                            f'https://github.com/{slug}.git', str(repo)], check=True, timeout=300)
            subprocess.run(['git', '-C', str(repo), 'sparse-checkout', 'set', '.claude-plugin'],
                           check=True, timeout=120)
        manifest = repo / '.claude-plugin/marketplace.json'
        if not manifest.resolve().is_relative_to(repo.resolve()):
            raise ValueError('marketplace 清单超出仓库')
        data = json.loads(manifest.read_text())
        market = data['name']
        entries = data['plugins']
        names = [item['name'] for item in entries]
        if selection is None and len(names) == 1:
            selection = names[0]
        if selection not in names:
            raise ValueError('请用 --plugin 选择插件：' + ', '.join(names))
        if not all(NAME.fullmatch(n) for n in (selection, market)):
            raise ValueError('插件或 marketplace 名称无效')
        item = next(i for i in entries if i['name'] == selection)
        if not isinstance(item['source'], str):
            raise ValueError('目前支持 marketplace 仓库内的插件目录')
        base = (repo / item['source']).resolve()
        if not base.is_relative_to(repo.resolve()):
            raise ValueError('插件目录超出仓库')
        skills = base / 'skills'
        if remote:
            subprocess.run(['git', '-C', str(repo), 'sparse-checkout', 'add', '--',
                            str(skills.relative_to(repo.resolve()))], check=True, timeout=120)
        if not skills.resolve().is_relative_to(repo.resolve()) or skills.is_symlink() or not any(p.is_file() for p in skills.glob('*/SKILL.md')):
            raise ValueError('未找到可加载的 skills/*/SKILL.md')
        if any(p.is_symlink() for p in skills.rglob('*')):
            raise ValueError('技能目录包含符号链接')
        target = root / f'{selection}@{market}'
        if target.exists():
            raise ValueError(f'插件已安装：{target.name}')
        stage = Path(temp) / 'package'
        shutil.copytree(skills, stage / 'skills')
        stage.rename(target)
        return target
