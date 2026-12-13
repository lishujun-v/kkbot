"""Cordis service for slash commands that act on sessions."""
import asyncio
import json
import unicodedata
from time import monotonic

from aiohttp import web

from ...observability.logging import get_logger
from ...base import BuiltinPlugin
from ...agent.context import estimate_tokens
from ...messaging.inbox import SessionBusyError
from ...model import ModelOutputLimitError, ProviderRequestError
from .compact import (BATCH_TIMEOUT_SECONDS, CompactTimeoutError, InvalidSummaryError, SUMMARY_RETRY_LIMIT,
                      SUMMARY_THINKING_LIMIT, summarize_earlier)

log = get_logger(__name__)
PROGRESS_FORMAT = 'application/x-ndjson'
# Per-batch budgets already bound the work; this only stops a wedged request from hanging the command.
COMPACTION_TIMEOUT_SECONDS = 1800


def reject_chat_command(prompt):
    """Keep shortcuts out of the ordinary agent API, including older clients."""
    parts = unicodedata.normalize('NFKC', prompt).strip().lstrip('\ufeff').split(maxsplit=1)
    if parts and parts[0].lower() in ('/clear', '/new', '/compact'):
        raise ValueError('会话命令请通过输入框的 / 菜单或会话命令接口执行')


class SessionCommandsPlugin(BuiltinPlugin):
    name = 'session-commands'
    requires = ('message.inbox',)
    provides = ('web.session-commands',)

    def __init__(self, config, *, sessions, settings, model_factory):
        super().__init__(config)
        self.sessions, self.settings, self.model_factory = sessions, settings, model_factory

    def setup(self, ctx):
        inbox = ctx.get('message.inbox')

        async def handle(request):
            try:
                payload = await request.json()
                if not isinstance(payload, dict):
                    raise ValueError('命令参数无效')
                command = request.match_info['command']
                session_id = payload.get('session_id')
                if session_id is not None and (not isinstance(session_id, str) or not 1 <= len(session_id) <= 128):
                    raise ValueError('会话 ID 无效')
            except (TypeError, ValueError) as exc:
                return web.json_response({'error': str(exc)}, status=400)

            async def execute(progress):
                return await self.execute(command, session_id, payload.get('model_id'), inbox, progress)

            if command != 'compact' or request.headers.get('Accept') != PROGRESS_FORMAT:
                result, status = await execute(None)
                return web.json_response(result, status=status)

            response = web.StreamResponse(headers={'Content-Type': PROGRESS_FORMAT,
                                                    'Cache-Control': 'no-store'})
            await response.prepare(request)
            connected = True

            async def send(frame):
                nonlocal connected
                if connected:
                    try:
                        await response.write(json.dumps(frame, ensure_ascii=False).encode() + b'\n')
                    except ConnectionError:
                        connected = False

            async def progress(**event):
                await send({'type': 'progress', **event})

            result, status = await execute(progress)
            await send({'type': 'error' if status >= 400 else 'result', **result})
            return response

        ctx.provide('web.session-commands', handle)

    async def execute(self, command, session_id, model_id, inbox, progress):
        try:
            if command == 'new':
                project = self.sessions.metadata(session_id)['project_id'] if session_id else None
                return {'session': self.sessions.create_session(project, fresh=True)}, 201
            if not session_id:
                return {'message': '当前会话暂无历史记录'}, 200
            async with inbox.maintain_session(session_id):
                if command == 'clear':
                    self.sessions.clear_history(session_id)
                    return {'session': self.sessions.get(session_id), 'message': '已清空会话历史'}, 200
                return await self.compact(session_id, model_id, progress), 200
        except SessionBusyError as exc:
            return {'error': str(exc)}, 409
        except KeyError as exc:
            return {'error': exc.args[0]}, 404
        except (TypeError, ValueError) as exc:
            return {'error': str(exc)}, 400
        except CompactTimeoutError as exc:
            log.warning('Session compaction timed out session={} batch={}/{} batch_timeout={} reason={}',
                        session_id, exc.batch, exc.total, exc.timeout, exc.__cause__ or '批内超时')
            return {'error': f'压缩超时（第 {exc.batch}/{exc.total} 批，单批 {exc.timeout} 秒），已保留原有上下文'}, 504
        except TimeoutError:
            log.warning('Session compaction exceeded the overall budget session={} budget={}',
                        session_id, COMPACTION_TIMEOUT_SECONDS)
            return {'error': f'压缩超时（整体超过 {COMPACTION_TIMEOUT_SECONDS // 60} 分钟），已保留原有上下文'}, 504
        except ModelOutputLimitError as exc:
            log.warning('Session compaction exceeded model output limit session={}', session_id)
            if exc.visible_chars == 0 and (exc.reasoning_reported or exc.reasoning_tokens):
                return {'error': '模型在生成摘要正文前已耗尽输出预算，已保留原有上下文'}, 502
            return {'error': '模型摘要达到输出上限，已保留原有上下文'}, 502
        except (InvalidSummaryError, ProviderRequestError) as exc:
            log.warning('Session compaction failed session={} reason={}', session_id, exc)
            return {'error': f'{exc}，已保留原有上下文'}, 502
        except Exception:
            log.exception('Session command failed command={} session={}', command, session_id)
            return {'error': '压缩失败，已保留原有上下文' if command == 'compact'
                    else '会话命令执行失败，请重试'}, 502

    async def compact(self, session_id, model_id, progress=None):
        if model_id is not None and (not isinstance(model_id, str) or not model_id):
            raise ValueError('模型标识无效')
        if progress:
            await progress(phase='preparing')
        cutoff, history = self.sessions.compaction_source(session_id)
        if not history:
            return {'message': '当前会话暂无可压缩的历史'}

        settings = self.settings.load() if model_id is None else self.settings.select(model_id)
        if not settings.get('api_key') or not settings.get('model'):
            raise ValueError('请先在设置中配置模型和 API Key')
        window = settings.get('context_window') or 32768
        max_output = settings.get('max_tokens') or SUMMARY_RETRY_LIMIT
        # A summary still needs a little thinking; never leave a reasoning model uncapped.
        thinking_budget = min(settings.get('thinking_token_budget') or SUMMARY_THINKING_LIMIT,
                              SUMMARY_THINKING_LIMIT)

        def create_summary_model(max_tokens):
            return self.model_factory({**settings, 'max_tokens': max_tokens,
                                       'thinking_token_budget': min(thinking_budget, max_tokens // 2) or None})

        started = monotonic()
        before_tokens = estimate_tokens(history)
        log.info('Session compaction started session={} input_estimate={} context_window={} batch_timeout={}',
                 session_id, before_tokens, window, BATCH_TIMEOUT_SECONDS)
        async with asyncio.timeout(COMPACTION_TIMEOUT_SECONDS):
            compacted = await summarize_earlier(history, create_summary_model, window=window,
                                                max_output=max_output, thinking_budget=thinking_budget,
                                                progress=progress)
        if compacted is history:
            return {'message': '当前上下文已较短，无需进一步压缩'}
        if progress:
            await progress(phase='saving')
        self.sessions.save_compaction(session_id, cutoff, compacted)
        after_tokens = estimate_tokens(compacted)
        log.info('Session compaction saved session={} input_estimate={} result_estimate={} elapsed={:.2f}s',
                 session_id, before_tokens, after_tokens, monotonic() - started)
        return {'message': '已压缩会话上下文', 'before_tokens': before_tokens, 'after_tokens': after_tokens,
                'context_estimate': self.sessions.context_estimate(session_id)}
