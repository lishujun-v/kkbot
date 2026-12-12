"""Read-only planning with bounded materials from the pinned Git tree."""
import asyncio
import json
from importlib.resources import files
from pathlib import PurePosixPath

from .git import git


def instructions(stage):
    content = files(__package__).joinpath('planning.md').read_text(encoding='utf-8')
    intro, *sections = content.split('\n## ')
    return intro + '\n' + next(section for section in sections if section.startswith(stage + '\n'))


async def ask(model, stage, data):
    reply = await model.complete([{'role': 'system', 'content': instructions(stage)},
                                  {'role': 'user', 'content': json.dumps(data, ensure_ascii=False)}], [])
    raw = (reply.get('content') or '').strip()
    if raw.startswith('```') and raw.endswith('```'):
        raw = raw.partition('\n')[2][:-3]
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError('规划结果格式无效')
    return result


async def plan(model, task, revision, stage):
    repo = task['directory']
    listing = await asyncio.to_thread(git, repo, 'ls-tree', '-r', '--name-only', revision)
    paths = [p for p in listing.splitlines() if p.endswith(('.py', '.js', '.md', '.css', '.html', '.yaml'))]
    request = {key: task.get(key) for key in ('title', 'prompt', 'criteria', 'feedback')}
    chosen = await ask(model, '选择材料', {**request, 'paths': paths[:2500]})
    selection = chosen.get('paths')
    if not isinstance(selection, list) or any(path not in paths for path in selection[:8]):
        raise ValueError('模型选择了无效的源码路径')
    materials = {}
    for path in selection[:8]:
        materials[path] = (await asyncio.to_thread(git, repo, 'show', revision + ':' + path))[:4500]
    return await ask(model, stage, {**request, 'materials': materials})


def validate_design(result):
    design, tests, steps = (result.get(key) for key in ('design', 'tests', 'steps'))
    if not isinstance(design, str) or not design.strip() or len(design) > 32000:
        raise ValueError('设计方案缺少有效正文')
    if not isinstance(tests, list) or not 1 <= len(tests) <= 20:
        raise ValueError('方案需要指定相关 pytest 测试')
    for test in tests:
        if not isinstance(test, str) or len(test) > 500:
            raise ValueError('测试路径无效')
        path = PurePosixPath(test.split('::')[0])
        if path.parts[:1] != ('tests',) or '..' in path.parts or path.suffix != '.py':
            raise ValueError('测试必须位于 tests 目录')
    if not isinstance(steps, list) or not 1 <= len(steps) <= 12:
        raise ValueError('设计方案缺少浏览器测试步骤')
    actions = set()
    for step in steps:
        if not isinstance(step, dict) or step.get('action') not in ('click','fill','press','expect_visible','expect_text'):
            raise ValueError('浏览器步骤无效')
        action = step['action']
        for key in ('selector', 'value') if action in ('fill','press','expect_text') else ('selector',):
            if not isinstance(step.get(key), str) or not 1 <= len(step[key]) <= 1200:
                raise ValueError('浏览器步骤参数无效')
        actions.add(action)
    if not actions.intersection(('click','fill','press')) or not actions.intersection(('expect_text','expect_visible')):
        raise ValueError('浏览器测试需要实际操作及结果断言')
    return design, tests, steps
