"""Resolve optional page context only for trusted desktop clients."""
import asyncio
from dataclasses import dataclass
from typing import Callable

from ...creation import SESSION_PREFIX
from ...sessions.visibility import RETIRED_PREFIXES


@dataclass
class PageContext:
    creation: object
    workbench: object
    resolve_workspace: Callable
    allow_context: bool

    async def resolve(self, data, session_id, workdir):
        background = ''
        if 'kkapps' in data:
            raise ValueError('KKApps 应用对话已停用')
        page_resource = None
        workspace_chat = 'workspace_context' in data
        page_chat = 'page_context' in data
        if page_chat and (workspace_chat or 'creation' in data):
            raise ValueError('不能同时指定多个页面背景')
        if workspace_chat and 'creation' in data:
            raise ValueError('不能同时指定工作空间和创作项目')
        if 'creation' in data:
            if not self.allow_context:
                raise ValueError('创作对话需要同源宿主')
            background, directory = await asyncio.to_thread(
                self.creation.context, data['creation'], session_id)
            workdir = self.resolve_workspace(str(directory))
        elif session_id and session_id.startswith(SESSION_PREFIX):
            raise ValueError('请在创作中心打开项目后发送')
        elif session_id and session_id.startswith(RETIRED_PREFIXES):
            raise ValueError('历史内部任务无法继续执行')
        elif workspace_chat or page_chat:
            if not self.allow_context:
                raise ValueError('工作空间对话需要同源宿主')
            selection = data['page_context' if page_chat else 'workspace_context']
            if page_chat and isinstance(selection, dict) and 'resource' in selection:
                if selection.get('page') != 'creation' or 'files' in selection:
                    raise ValueError('功能页项目背景无效')
                background, directory = await asyncio.to_thread(
                    self.creation.page_context, selection['resource'])
                workdir = self.resolve_workspace(str(directory))
                page_resource = {'page': 'creation', 'id': selection['resource']['id']}
            else:
                background = await asyncio.to_thread(
                    self.workbench.context, workdir, selection, page=page_chat)
        return dict(background=background, workdir=workdir, capture_changes=workspace_chat,
                    page_resource=page_resource)
