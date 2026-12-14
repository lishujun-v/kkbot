"""Build bounded chat context from the same root and file rules as the WebUI."""
import json
from pathlib import Path

from .files import PreviewTooLarge

GUIDANCE = Path(__file__).with_name('context.md')
TOOLS = {'home': '工作空间首页', 'files': '文件系统', 'terminal': '终端', 'board': '任务看板'}


def workspace_context(files, root, selection):
    if not isinstance(selection, dict) or not files.permitted(root):
        raise ValueError('工作空间无效')
    tool = selection.get('tool')
    if not isinstance(tool, str) or tool not in TOOLS:
        raise ValueError('工作空间工具无效')
    context = {'工作目录': str(root), '当前工具': TOOLS[tool]}
    directories = ['']
    if tool == 'files':
        path = selection.get('file', '')
        expanded = selection.get('directories', [])
        if not isinstance(path, str) or not isinstance(expanded, list) or len(expanded) > 6:
            raise ValueError('工作空间选择无效')
        if path:
            files.target(root, path)
            context['当前文件'] = path
            directories.append(path.rpartition('/')[0])
            try:
                data, mime, _ = files.preview(root, path, max_bytes=64 * 1024)
                if mime == 'text/plain':
                    text = data.decode('utf-8-sig')
                    context['文件内容'] = text[:12000]
                    context['内容已截断'] = len(text) > 12000
                else:
                    context['预览'] = '非文本文件，按需使用工具读取'
            except PreviewTooLarge:
                context['预览'] = '文件较大，按需分段读取'
            except OSError:
                context['预览'] = '文件已变化或无法访问'
        for directory in expanded:
            if not isinstance(directory, str):
                raise ValueError('工作空间目录无效')
            files.target(root, directory)
            directories.append(directory)
    elif tool == 'board':
        board = selection.get('board')
        if board is not None:
            if not isinstance(board, str) or len(board) > 12000:
                raise ValueError('看板内容无效')
            context['当前看板'] = board
    listings = context['目录概览'] = {}
    budget = 4000
    for directory in dict.fromkeys(directories):
        if budget <= 0:
            context['目录已截断'] = True
            break
        try:
            result = files.list(root, directory)
        except OSError:
            continue
        names = [item['name'] + ('/' if item['type'] == 'directory' else '') for item in result['entries']]
        summary = ', '.join(names[:60])
        listings[directory or '.'] = summary[:budget]
        if result['incomplete'] or len(names) > 60 or len(summary) > budget:
            context['目录已截断'] = True
        budget -= len(summary)
    return GUIDANCE.read_text(encoding='utf-8') + json.dumps(context, ensure_ascii=False)


PAGES = {
    'materials': '资料空间', 'schedules': '定时任务', 'creation': '创作中心',
    'evolution': '自我进化', 'plugins': '插件', 'discussion': '讨论空间', 'kkapps': 'KKApps',
}
PAGE_GUIDANCE = Path(__file__).with_name('page_context.md')


def page_context(files, root, selection):
    if not isinstance(selection, dict):
        raise ValueError('功能页背景无效')
    page = selection.get('page')
    snapshot = selection.get('snapshot')
    if not isinstance(page, str) or page not in PAGES or not isinstance(snapshot, str) or len(snapshot) > 12000:
        raise ValueError('功能页背景无效')
    context = {'功能页': PAGES[page], '页面快照': snapshot, '已截断': selection.get('truncated') is True}
    text = PAGE_GUIDANCE.read_text(encoding='utf-8') + json.dumps(context, ensure_ascii=False)
    if 'files' in selection:
        if page != 'materials' or not isinstance(selection['files'], dict):
            raise ValueError('功能页文件选择无效')
        text += '\n' + workspace_context(files, root, {**selection['files'], 'tool': 'files'})
    return text
