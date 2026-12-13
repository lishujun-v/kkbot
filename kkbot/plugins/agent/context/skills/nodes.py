"""Discover skill definitions without loading their instructions."""
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

import yaml

from ....observability.logging import get_logger
from ....plugin_manager.packages import enabled_skills
from ...task_modes import TASK_MODES

log = get_logger(__name__)

PROJECT_SKILLS = Path(__file__).resolve().parents[5] / 'data' / 'skills'
MODE_LABELS = dict(zip(TASK_MODES, ('常规', '调研', '代码')))
LABEL_MODES = {label: mode for mode, label in MODE_LABELS.items()}
_HEADER_LIMIT = 16 * 1024


def skill_metadata(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        return {}
    try:
        end = lines.index('---', 1)
        value = yaml.safe_load('\n'.join(lines[1:end]))
        return value if isinstance(value, dict) else {}
    except (ValueError, yaml.YAMLError, RecursionError):
        return {}


def skill_options(metadata):
    value = metadata.get('metadata', {})
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = {}
    if not isinstance(value, dict):
        return {}
    value = value.get('nanobot', value.get('openclaw', {}))
    return value if isinstance(value, dict) else {}


def skill_available(metadata):
    requirements = skill_options(metadata).get('requires', {})
    if not isinstance(requirements, dict):
        return True
    bins, env = requirements.get('bins', []), requirements.get('env', [])
    bins = bins if isinstance(bins, list) else []
    env = env if isinstance(env, list) else []
    return (all(shutil.which(x) for x in bins if isinstance(x, str) and x.strip()) and
            all(os.environ.get(x) for x in env if isinstance(x, str) and x.strip()))


def read_frontmatter(path):
    with path.open('rb') as stream:
        first_line = stream.readline(32)
        if first_line.strip() != b'---':
            return {}
        remaining = _HEADER_LIMIT
        header = []
        while remaining:
            line = stream.readline(remaining)
            if not line:
                break
            if line.strip() == b'---':
                try:
                    metadata = yaml.safe_load(b''.join(header).decode('utf-8'))
                except (yaml.YAMLError, RecursionError) as error:
                    raise ValueError('Skill 文件头的 YAML 无效') from error
                if metadata is None:
                    return {}
                if not isinstance(metadata, dict):
                    raise ValueError('Skill 文件头必须是 YAML 映射')
                return metadata
            header.append(line)
            remaining -= len(line)
    raise ValueError('缺少有效的 Skill 文件头或文件头超过 16 KiB')


def skill_description(path: Path) -> str:
    description = read_frontmatter(path).get('description')
    return description.strip()[:500] if isinstance(description, str) else ''


def skill_paths(root):
    found = {}
    for path in sorted(root.glob('*/SKILL.md')):
        try:
            resolved = path.resolve(strict=True)
            if resolved.is_relative_to(root.resolve()) and resolved.is_file():
                found[path.parent.name] = resolved
        except (OSError, RuntimeError):
            continue
    return found


def discover_skills(config):
    """Discover personal skills and enabled marketplace extensions."""
    return {**skill_paths(config.data_dir / 'skills'),
            **dict(enabled_skills(config.data_dir.parent / 'plugins'))}


def project_modes(label):
    if label is None or label == '' or label == [] or isinstance(label, str) and not label.strip():
        return TASK_MODES
    labels = [label] if isinstance(label, str) else label
    if not isinstance(labels, list):
        raise ValueError('label 必须是模式名称或列表')
    modes = set()
    for item in labels:
        if not isinstance(item, str):
            raise ValueError('label 必须是模式名称或列表')
        mode = LABEL_MODES.get(item.strip(), item.strip())
        if mode not in TASK_MODES:
            raise ValueError('label 包含未知任务模式')
        modes.add(mode)
    return tuple(mode for mode in TASK_MODES if mode in modes)


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    source: str
    modes: tuple[str, ...]
    path: Path

    def definition(self):
        return {'name': self.name, 'description': self.description, 'source': self.source,
                'label': [MODE_LABELS[mode] for mode in self.modes]}


def skill_catalog(config, contributed):
    catalog = {}
    sources = (('personal', {**discover_skills(config), **contributed}),
               ('project', skill_paths(PROJECT_SKILLS)))
    for source, paths in sources:
        for folder_name, path in paths.items():
            try:
                metadata = read_frontmatter(path)
                modes = project_modes(metadata.get('label')) if source == 'project' else TASK_MODES
                if config.task_mode not in modes or not skill_available(metadata):
                    continue
                name = metadata.get('name') if source == 'project' else folder_name
                name = name.strip() if isinstance(name, str) and name.strip() else folder_name
                description = metadata.get('description')
                catalog[name] = Skill(name, description.strip()[:500] if isinstance(description, str) else '',
                                      source, modes, path)
            except (OSError, ValueError):
                log.opt(exception=True).warning('Cannot read skill definition for {}', folder_name)
    return dict(sorted(catalog.items()))
