"""Streaming adapters for OpenAI-compatible and Anthropic SSE responses."""
import asyncio
import json
import math
import os
import aiohttp
from ..observability.logging import get_logger
from .providers import OUTPUT_LIMIT_MESSAGE, TemporaryProviderError, UnsupportedReasoning, rejects_reasoning

log = get_logger(__name__)


class UnsupportedStreamOptions(RuntimeError):
    pass


def _timeout_setting(name, default):
    raw = os.environ.get(name, str(default))
    try:
        value = float(raw)
        if not math.isfinite(value) or value <= 0:
            raise ValueError
    except ValueError:
        log.warning('Invalid {}; using {:g} seconds', name, default)
        return default
    return min(value, 3600.0)


def stream_idle_timeout():
    """Maximum silence between network reads, not a total generation limit."""
    return _timeout_setting('KKBOT_MODEL_IDLE_TIMEOUT_SECONDS', 120)


async def stream_with_first_output_timeout(stream, emit):
    """Bound the wait for actual model output even when a gateway sends keepalives."""
    timeout = _timeout_setting('KKBOT_MODEL_FIRST_OUTPUT_TIMEOUT_SECONDS', 25)
    first_output = asyncio.get_running_loop().create_future()

    def delta(kind, text):
        if not first_output.done() and (kind == 'tool_call' or (isinstance(text, str) and text.strip())):
            first_output.set_result(None)
        emit(kind, text)

    task = asyncio.create_task(stream(delta))
    try:
        done, _ = await asyncio.wait((task, first_output), timeout=timeout,
                                     return_when=asyncio.FIRST_COMPLETED)
        if not done:
            raise TimeoutError(f'模型在 {timeout:g} 秒内未返回正文、思考内容或工具调用')
        return await task
    finally:
        first_output.cancel()
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def _events(url, body, headers):
    idle_timeout = stream_idle_timeout()
    timeout = aiohttp.ClientTimeout(total=None, sock_connect=60, sock_read=idle_timeout)
    response_started = False
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(url, json=body, headers=headers) as response:
                response_started = True
                if response.status in (400, 422) and any(
                    key in body for key in ('thinking_token_budget', 'reasoning_effort', 'thinking')
                ):
                    error_text = (await response.content.read(8192)).decode('utf-8', errors='replace')
                    if rejects_reasoning(response.status, body, error_text):
                        raise UnsupportedReasoning('模型服务不支持请求中的推理参数')
                if response.status == 400 and body.get('stream_options'):
                    raise UnsupportedStreamOptions('模型服务不支持流式 usage 参数')
                if response.status >= 400:
                    error = TemporaryProviderError if response.status in (429, 502, 503, 504) else RuntimeError
                    raise error(f'模型服务请求失败（HTTP {response.status}）')
                if response.content_type != 'text/event-stream':
                    yield {'_json': await response.json(content_type=None)}
                    return
                data = []
                async for raw in response.content:
                    line = raw.decode('utf-8').rstrip('\r\n')
                    if not line:
                        if data:
                            payload = '\n'.join(data)
                            yield '[DONE]' if payload == '[DONE]' else json.loads(payload)
                            data = []
                    elif line.startswith('data:'):
                        data.append(line[5:].lstrip(' '))
                if data:
                    payload = '\n'.join(data)
                    yield '[DONE]' if payload == '[DONE]' else json.loads(payload)
    except TimeoutError as exc:
        phase = '接收响应数据' if response_started else '连接或等待响应头'
        log.warning('Model stream timed out phase={} exception={}', phase, type(exc).__name__)
        raise TimeoutError(f'模型连接或流式响应超时（阶段：{phase}，连接最多 60 秒，数据间隔最多 {idle_timeout:g} 秒）') from exc
    except aiohttp.ClientError as exc:
        raise RuntimeError(f'无法连接模型服务：{type(exc).__name__}') from exc


def _emit(emit, kind, text):
    if isinstance(text, str) and text:
        emit(kind, text)


async def stream_openai(url, body, headers, emit):
    content, reasoning, calls = [], [], {}
    finished = False
    finish_reason = None
    usage = None
    response_id = None
    tool_announced = False
    async for chunk in _events(url, body, headers):
        if chunk == '[DONE]':
            finished = True
            break
        if 'error' in chunk:
            raise RuntimeError('模型流式请求失败')
        if '_json' in chunk:
            if chunk['_json']['choices'][0].get('finish_reason') == 'length':
                raise RuntimeError(OUTPUT_LIMIT_MESSAGE)
            message = dict(chunk['_json']['choices'][0]['message'])
            message['_provider_response_id'] = chunk['_json'].get('id')
            if isinstance(chunk['_json'].get('usage'), dict):
                message['_usage'] = chunk['_json']['usage']
            _emit(emit, 'thinking', message.get('reasoning_content') or message.get('reasoning'))
            _emit(emit, 'content', message.get('content'))
            if message.get('tool_calls'):
                emit('tool_call', '')
            return message
        if response_id is None and isinstance(chunk.get('id'), str) and chunk['id']:
            response_id = chunk['id']
        if isinstance(chunk.get('usage'), dict):
            usage = chunk['usage']
        for choice in chunk.get('choices', []):
            if choice.get('index', 0) != 0:
                continue
            if choice.get('finish_reason') is not None:
                finished = True
                finish_reason = choice['finish_reason']
            delta = choice.get('delta') or {}
            text = delta.get('reasoning_content') or delta.get('reasoning')
            if isinstance(text, str):
                reasoning.append(text)
                _emit(emit, 'thinking', text)
            text = delta.get('content')
            if isinstance(text, str):
                content.append(text)
                _emit(emit, 'content', text)
            for part in delta.get('tool_calls') or []:
                if not tool_announced:
                    emit('tool_call', '')
                    tool_announced = True
                item = calls.setdefault(part['index'], {'id': '', 'type': 'function', 'function': {'name': '', 'arguments': ''}})
                if part.get('id'):
                    item['id'] += part['id']
                fn = part.get('function') or {}
                item['function']['name'] += fn.get('name') or ''
                item['function']['arguments'] += fn.get('arguments') or ''
    if not finished:
        raise RuntimeError('模型流式响应意外中断')
    log.info('OpenAI stream finished reason={} content_chars={} thinking_chars={} tool_calls={}',
             finish_reason, sum(map(len, content)), sum(map(len, reasoning)), len(calls))
    if finish_reason == 'length':
        raise RuntimeError(OUTPUT_LIMIT_MESSAGE)
    message = {'role': 'assistant', 'content': ''.join(content) or None}
    if response_id is not None:
        message['_provider_response_id'] = response_id
    if usage is not None:
        message['_usage'] = usage
    if reasoning:
        message['reasoning_content'] = ''.join(reasoning)
    if calls:
        message['tool_calls'] = [calls[i] for i in sorted(calls)]
    return message


async def stream_anthropic(url, body, headers, emit):
    blocks, partial = {}, {}
    finished = False
    stop_reason = None
    usage = {}
    tool_announced = False
    response_id = None
    async for event in _events(url, body, headers):
        if event == '[DONE]':
            finished = True
            break
        if 'error' in event or event.get('type') == 'error':
            raise RuntimeError('模型流式请求失败')
        if '_json' in event:
            response_id = event['_json'].get('id')
            stop_reason = event['_json'].get('stop_reason')
            usage.update(event['_json'].get('usage') or {})
            blocks = {i: block for i, block in enumerate(event['_json']['content'])}
            for block in blocks.values():
                _emit(emit, 'thinking', block.get('thinking'))
                _emit(emit, 'content', block.get('text'))
                if block.get('type') == 'tool_use' and not tool_announced:
                    emit('tool_call', '')
                    tool_announced = True
            finished = True
            break
        kind = event.get('type')
        if kind == 'message_start':
            message = event.get('message') or {}
            response_id = message.get('id')
            usage.update(message.get('usage') or {})
        elif kind == 'message_stop':
            finished = True
        elif kind == 'message_delta':
            usage.update(event.get('usage') or {})
            stop_reason = (event.get('delta') or {}).get('stop_reason')
        elif kind == 'content_block_start':
            index = event['index']
            blocks[index] = dict(event['content_block'])
            block = blocks[index]
            if block.get('type') == 'tool_use' and not tool_announced:
                emit('tool_call', '')
                tool_announced = True
            _emit(emit, 'content', block.get('text'))
            _emit(emit, 'thinking', block.get('thinking'))
        elif kind == 'content_block_delta':
            index, delta = event['index'], event['delta']
            block = blocks[index]
            kind = delta.get('type')
            if kind == 'text_delta':
                block['text'] = block.get('text', '') + delta['text']
                _emit(emit, 'content', delta['text'])
            elif kind == 'thinking_delta':
                block['thinking'] = block.get('thinking', '') + delta['thinking']
                _emit(emit, 'thinking', delta['thinking'])
            elif kind == 'signature_delta':
                block['signature'] = block.get('signature', '') + delta['signature']
            elif kind == 'input_json_delta':
                partial[index] = partial.get(index, '') + delta['partial_json']
    if not finished:
        raise RuntimeError('模型流式响应意外中断')
    log.info('Anthropic stream finished reason={} blocks={}', stop_reason, len(blocks))
    if stop_reason == 'max_tokens':
        raise RuntimeError(OUTPUT_LIMIT_MESSAGE)
    for index, value in partial.items():
        blocks[index]['input'] = json.loads(value)
    ordered = [blocks[i] for i in sorted(blocks)]
    calls = [{'id': b['id'], 'type': 'function', 'function': {'name': b['name'],
              'arguments': json.dumps(b['input'], ensure_ascii=False)}} for b in ordered if b.get('type') == 'tool_use']
    text = ''.join(b.get('text', '') for b in ordered if b.get('type') == 'text')
    result = {'role': 'assistant', 'content': text or None, '_anthropic_blocks': ordered}
    if response_id is not None:
        result['_provider_response_id'] = response_id
    if usage:
        result['_usage'] = usage
    if calls:
        result['tool_calls'] = calls
    return result
