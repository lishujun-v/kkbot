"""Provider adapters; the agent uses an OpenAI-shaped internal message format."""
import asyncio
import hashlib
import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from ..observability.logging import get_logger
from .diagnostics import record_exchange
from .vision import prepare_images
from .messages import format_messages
from .reasoning import ANTHROPIC_DEFAULT_OUTPUT

log = get_logger(__name__)

OUTPUT_LIMIT_MESSAGE = ('模型输出达到 max_tokens 上限，回复或工具调用被截断。'
                        '可以限制模型的思考预算，或将请求拆成更小的步骤。')


class ModelOutputLimitError(RuntimeError):
    """The provider stopped generation at its output cap."""

    def __init__(self, *, visible_chars=0, reasoning_reported=False, output_tokens=None, reasoning_tokens=None):
        super().__init__(OUTPUT_LIMIT_MESSAGE)
        self.visible_chars = visible_chars
        self.reasoning_reported = reasoning_reported
        self.output_tokens = output_tokens if type(output_tokens) is int else None
        self.reasoning_tokens = reasoning_tokens if type(reasoning_tokens) is int else None


def _anthropic_messages_url(base_url):
    """Accept a gateway root, a versioned base, or a full Messages URL."""
    base = base_url.rstrip('/')
    path = urlsplit(base).path
    if path.endswith('/v1/messages'):
        return base
    if path.endswith('/v1'):
        return base + '/messages'
    return base + '/v1/messages'


class ProviderRequestError(RuntimeError):
    """A provider HTTP failure with a sanitized error message."""


class TemporaryProviderError(ProviderRequestError):
    """An explicit overload or temporary gateway failure."""


class UnsupportedReasoning(ProviderRequestError):
    """The service explicitly rejected the request's reasoning option."""


class UnsupportedImageInput(ProviderRequestError):
    """The endpoint explicitly accepts text only."""


def check_request_options(status, body, error_text):
    # Never log the raw response. Gateways can echo credentials and user input.
    if status not in (400, 422):
        return
    if any(isinstance(block, dict) and block.get('type') in ('image_url', 'image')
           for msg in body.get('messages', []) if isinstance(msg.get('content'), list)
           for block in msg['content']) and re.search(
               r'only supports? text (?:modality|input)|does not support image (?:input|messages)|'
               r'image input (?:is )?not supported|不支持图片输入|仅支持文本输入', error_text, re.I):
        raise UnsupportedImageInput('模型服务不支持图片输入')
    if rejects_reasoning(status, body, error_text):
        raise UnsupportedReasoning('模型服务不支持请求中的推理参数')


def rejects_reasoning(status, body, error_text):
    if status not in (400, 422):
        return False
    fields = [field for field in ('thinking_token_budget', 'reasoning_effort', 'thinking') if field in body]
    return (
        any(re.search(rf'\b{field}\b', error_text, re.I) for field in fields)
        and re.search(r'unsupported|not supported|does not support|unknown|unrecognized|not allowed|not permitted|'
                      r'extra inputs|unexpected|not available|only supports|only supported|'
                      r'(?:must be|should be|use)\W+adaptive|不支持|(?:unsupported|invalid)_value',
                      error_text, re.I) is not None
    )


async def request_with_reasoning(send, body, *, fallback_options):
    try:
        return await send(body), body
    except UnsupportedReasoning:
        log.warning('Model service rejected reasoning options; retrying with provider defaults')
        fallback = {key: value for key, value in body.items()
                    if key not in ('thinking_token_budget', 'reasoning_effort', 'thinking', 'max_completion_tokens')}
        fallback.update(fallback_options)
        return await send(fallback), fallback


async def request_with_options(model, send, body, messages, tools):
    defaults = model._default_options()
    try:
        return await request_with_reasoning(send, body, fallback_options=defaults)
    except UnsupportedImageInput:
        if not model.vision:
            raise
        log.warning('Model service rejected image input; retrying with text and attachment paths')
        # Remember this only on the active adapter, never modify the saved profile.
        model.vision = False
        fallback = {**body, 'messages': model._body(messages, tools)['messages']}
        return await request_with_reasoning(send, fallback, fallback_options=defaults)


def _model_source(protocol, base_url, model):
    return hashlib.sha256(json.dumps([protocol, base_url, model]).encode()).hexdigest()


def _post(url, body, headers):
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
        headers={'Content-Type': 'application/json', **headers})
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        # Provider bodies may contain secrets; don't expose them to the browser.
        if exc.code in (400, 422):
            check_request_options(exc.code, body, exc.read(8192).decode('utf-8', errors='replace'))
        error = TemporaryProviderError if exc.code in (429, 502, 503, 504) else ProviderRequestError
        raise error(f'模型服务请求失败（HTTP {exc.code}）') from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise TimeoutError('模型非流式请求超时（60 秒）') from exc
        raise RuntimeError(f'无法连接模型服务：{exc.reason}') from exc
    except TimeoutError as exc:
        raise TimeoutError('模型非流式请求超时（60 秒）') from exc


class OpenAICompatibleModel:
    def __init__(self, api_key: str, model: str, base_url: str, *, max_tokens=None, temperature=None, context_window=None, vision=False, thinking_token_budget=None, reasoning_effort=None):
        self.api_key, self.model, self.base_url = api_key, model, base_url.rstrip('/')
        self.max_tokens, self.temperature, self.context_window = max_tokens, temperature, context_window
        self.vision, self.upload_root = vision, None
        self.thinking_token_budget = thinking_token_budget
        self.reasoning_effort = reasoning_effort
        self.source = _model_source('openai', self.base_url, model)

    def _body(self, messages, tools):
        body = {'model': self.model, 'messages': format_messages(
            prepare_images(messages, vision=self.vision, upload_root=self.upload_root), model_source=self.source)}
        body.update(self._default_options())
        if self.reasoning_effort is not None:
            body['reasoning_effort'] = self.reasoning_effort
            body.pop('temperature', None)
            if 'max_tokens' in body:
                body['max_completion_tokens'] = body.pop('max_tokens')
        if self.thinking_token_budget is not None:
            body['thinking_token_budget'] = self.thinking_token_budget
        if tools:
            body['tools'] = tools
        return body

    def _default_options(self):
        return {key: value for key, value in
                (('max_tokens', self.max_tokens), ('temperature', self.temperature)) if value is not None}

    async def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        body = self._body(messages, tools)

        async def send(payload):
            return await asyncio.to_thread(_post, self.base_url + '/chat/completions', payload,
                                           {'Authorization': f'Bearer {self.api_key}'})

        data, body = await request_with_options(self, send, body, messages, tools)
        choice = data['choices'][0]
        if choice.get('finish_reason') == 'length':
            message = choice.get('message') or {}
            content = message.get('content')
            usage = data.get('usage') or {}
            details = usage.get('completion_tokens_details') or {}
            raise ModelOutputLimitError(
                visible_chars=len(content) if isinstance(content, str) else 0,
                reasoning_reported=bool(message.get('reasoning_content') or message.get('reasoning')),
                output_tokens=usage.get('completion_tokens'), reasoning_tokens=details.get('reasoning_tokens'))
        message = dict(choice['message'])
        if isinstance(data.get('usage'), dict):
            message['_usage'] = data['usage']
        return record_exchange(body, message, response_id=data.get('id'))

    async def stream(self, messages, tools, emit):
        from .streaming import UnsupportedStreamOptions, stream_openai
        body = {**self._body(messages, tools), 'stream': True, 'stream_options': {'include_usage': True}}

        async def send(payload):
            try:
                return await stream_openai(self.base_url + '/chat/completions', payload,
                                           {'Authorization': f'Bearer {self.api_key}'}, emit)
            except UnsupportedStreamOptions:
                payload.pop('stream_options')
                return await stream_openai(self.base_url + '/chat/completions', payload,
                                           {'Authorization': f'Bearer {self.api_key}'}, emit)

        message, body = await request_with_options(self, send, body, messages, tools)
        return record_exchange(body, message)


class AnthropicModel:
    def __init__(self, api_key: str, model: str, base_url: str, *, max_tokens=None, temperature=None, context_window=None, vision=False, thinking_token_budget=None):
        self.api_key, self.model, self.base_url = api_key, model, base_url.rstrip('/')
        self.max_tokens, self.temperature, self.context_window = max_tokens, temperature, context_window
        self.vision, self.upload_root = vision, None
        self.source = _model_source('anthropic', self.base_url, model)
        self.thinking_token_budget = thinking_token_budget

    def _body(self, messages, tools):
        messages = format_messages(prepare_images(messages, vision=self.vision, upload_root=self.upload_root),
                                   anthropic=True, model_source=self.source)
        system = '\n\n'.join(m['content'] for m in messages if m['role'] == 'system')
        converted = []
        for m in messages:
            if m['role'] == 'system':
                continue
            if m['role'] == 'tool':
                blocks = [{'type': 'tool_result', 'tool_use_id': m['tool_call_id'], 'content': m['content']}]
                role = 'user'
            elif m['role'] == 'assistant':
                blocks = m.get('_anthropic_blocks')
                if blocks is None:
                    blocks = ([{'type': 'text', 'text': m['content']}] if m.get('content') else [])
                    blocks += [{'type': 'tool_use', 'id': c['id'], 'name': c['function']['name'],
                                'input': json.loads(c['function']['arguments'])} for c in m.get('tool_calls', [])]
                role = 'assistant'
            else:
                content = m['content']
                if isinstance(content, list):
                    blocks = []
                    for block in content:
                        if block['type'] == 'image_url':
                            header, data = block['image_url']['url'].split(',', 1)
                            blocks.append({'type': 'image', 'source': {'type': 'base64', 'media_type': header[5:].split(';')[0], 'data': data}})
                        else:
                            blocks.append(block)
                else:
                    blocks = [{'type': 'text', 'text': content}]
                role = 'user'
            if converted and converted[-1]['role'] == role:
                converted[-1]['content'].extend(blocks)
            else:
                converted.append({'role': role, 'content': blocks})
        body = {'model': self.model, 'max_tokens': self.max_tokens or ANTHROPIC_DEFAULT_OUTPUT, 'messages': converted,
                'tools': [{'name': t['function']['name'], 'description': t['function']['description'],
                           'input_schema': t['function']['parameters']} for t in tools]}
        if self.thinking_token_budget is not None:
            body['thinking'] = {'type': 'enabled', 'budget_tokens': self.thinking_token_budget}
        else:
            body.update(self._default_options())
        if system:
            body['system'] = system
        return body

    def _default_options(self):
        return {'temperature': self.temperature} if self.temperature is not None else {}

    async def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        body = self._body(messages, tools)

        async def send(payload):
            return await asyncio.to_thread(_post, _anthropic_messages_url(self.base_url), payload,
                                           {'Authorization': f'Bearer {self.api_key}', 'anthropic-version': '2023-06-01'})

        data, body = await request_with_options(self, send, body, messages, tools)
        if data.get('stop_reason') == 'max_tokens':
            blocks = data.get('content') or []
            raise ModelOutputLimitError(
                visible_chars=sum(len(b['text']) for b in blocks if b.get('type') == 'text'),
                reasoning_reported=any(b.get('type') in ('thinking', 'redacted_thinking') for b in blocks),
                output_tokens=(data.get('usage') or {}).get('output_tokens'))
        blocks = data['content']
        calls = [{'id': b['id'], 'type': 'function', 'function': {'name': b['name'],
                  'arguments': json.dumps(b['input'], ensure_ascii=False)}} for b in blocks if b['type'] == 'tool_use']
        result = {'role': 'assistant', 'content': '\n'.join(b['text'] for b in blocks if b['type'] == 'text') or None,
                  '_anthropic_blocks': blocks}
        if isinstance(data.get('usage'), dict):
            result['_usage'] = data['usage']
        if calls:
            result['tool_calls'] = calls
        return record_exchange(body, result, response_id=data.get('id'))

    async def stream(self, messages, tools, emit):
        from .streaming import stream_anthropic
        body = self._body(messages, tools)
        body['stream'] = True

        async def send(payload):
            return await stream_anthropic(_anthropic_messages_url(self.base_url), payload,
                {'Authorization': f'Bearer {self.api_key}', 'anthropic-version': '2023-06-01'}, emit)

        message, body = await request_with_options(self, send, body, messages, tools)
        return record_exchange(body, message)


def create_model(settings):
    cls = {'openai': OpenAICompatibleModel, 'anthropic': AnthropicModel}[settings['provider']]
    options = {key: settings[key] for key in ('max_tokens', 'temperature', 'context_window', 'vision') if key in settings}
    options['thinking_token_budget'] = settings.get('thinking_token_budget')
    if cls is OpenAICompatibleModel:
        options['reasoning_effort'] = settings.get('reasoning_effort')
    return cls(settings['api_key'], settings['model'], settings['base_url'], **options)
