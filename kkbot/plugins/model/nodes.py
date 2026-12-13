"""Implementation of the model capabilities."""
import json
import time
from importlib.resources import files

from ..observability.logging import get_logger
from ...contracts import Result
from ..agent.environment import selected_model
from .diagnostics import observe_exchanges
from .retry import request_with_retry
from .streaming import stream_with_first_output_timeout

log = get_logger(__name__)


def has_answer(message):
    content = message.get('content')
    return message.get('tool_calls') or (isinstance(content, str) and content.strip())


def require_answer(messages):
    instruction = files(__package__).joinpath('empty_reply.md').read_text(encoding='utf-8').strip()
    if messages and messages[0].get('role') == 'system' and isinstance(messages[0].get('content'), str):
        system = {**messages[0], 'content': messages[0]['content'] + '\n\n' + instruction}
        return [system, *messages[1:]]
    return [{'role': 'system', 'content': instruction}, *messages]


def usage_event(raw, model, iteration):
    """Normalize provider counters; cached Anthropic input also occupies context."""
    if not isinstance(raw, dict):
        raw = {}
    def count(key):
        value = raw.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
    input_tokens = count('prompt_tokens')
    if input_tokens is None:
        input_tokens = count('input_tokens')
        if input_tokens is not None:
            input_tokens += (count('cache_creation_input_tokens') or 0) + (count('cache_read_input_tokens') or 0)
    output_tokens = count('completion_tokens')
    if output_tokens is None:
        output_tokens = count('output_tokens')
    total_tokens = count('total_tokens')
    if total_tokens is None and input_tokens is not None and output_tokens is not None:
        total_tokens = input_tokens + output_tokens
    window = getattr(model, 'context_window', None)
    window = window if isinstance(window, int) and not isinstance(window, bool) and window > 0 else None
    return {'type': 'model_usage', 'iteration': iteration, 'model': getattr(model, 'model', None),
            'input_tokens': input_tokens, 'output_tokens': output_tokens, 'total_tokens': total_tokens,
            'context_window': window,
            'context_percent': round(input_tokens / window * 100, 2) if input_tokens is not None and window else None}

def create_nodes(config, initial_model, prepare=lambda messages, tools: messages):
    previous_exchange = None

    async def llm(s: dict) -> Result:
        model = selected_model(config, initial_model)
        started = time.monotonic()
        log.info('Model request started provider={} model={} messages={} tools={}', type(model).__name__, getattr(model, 'model', '-'), len(s['messages']), len(s['tools']))
        try:
            step_id = s.get('plan_step_id')
            plan_step = bool(step_id)
            attempt = 0
            source = getattr(model, 'source', None)
            scope = (s.get('run_id'), step_id, source)

            def record_exchange(fields):
                nonlocal previous_exchange
                event = {'type': 'model_exchange', 'run_id': s.get('run_id'), 'step_id': step_id,
                         'iteration': s['iteration'], 'attempt': attempt, 'model': getattr(model, 'model', None), **fields}
                if previous_exchange and previous_exchange[0] == scope:
                    previous = previous_exchange[1]
                    event.update(previous_iteration=previous['iteration'], previous_attempt=previous['attempt'],
                                 input_changed=event['input_sha256'] != previous['input_sha256'])
                    event['repeated_thinking_and_calls'] = all(
                        event[key] and event[key] == previous[key] for key in ('thinking_sha256', 'tool_calls_sha256'))
                previous_exchange = (scope, event)
                log.info('{}', json.dumps(event, ensure_ascii=False))
                if config.emit:
                    config.emit(event)

            async def request(messages, *, recovering=False):
                nonlocal attempt
                if checkpoint := getattr(config, 'execution_checkpoint', None):
                    await checkpoint()
                attempt += 1
                def delta(kind, text):
                    if not plan_step or kind != 'content':
                        config.emit({'type': 'model_delta', 'kind': kind, 'content': text, 'iteration': s['iteration']})
                streaming = (config.emit and callable(getattr(model, 'stream', None))
                             and not (recovering and callable(getattr(model, 'complete', None))))
                with observe_exchanges(record_exchange):
                    if streaming:
                        message = await stream_with_first_output_timeout(
                            lambda emit: model.stream(messages, s['tools'], emit), delta)
                    else:
                        message = await model.complete(messages, s['tools'])
                if streaming and plan_step and isinstance(message, dict) and message.get('tool_calls') and message.get('content'):
                    delta_event = {'type': 'model_delta', 'kind': 'content', 'content': message['content']}
                    config.emit({**delta_event, 'iteration': s['iteration']})
                if isinstance(message, dict):
                    message = dict(message)
                    if isinstance(source, str):
                        message['_model_source'] = source
                    usage = usage_event(message.pop('_usage', None), model, s['iteration'])
                    if usage and config.emit:
                        config.emit(usage)
                return message
            messages = (await prepare(s['messages'], s['tools'], persist=False) if plan_step
                            else await prepare(s['messages'], s['tools']))
            if config.emit and s['iteration'] == 1:
                system = next((m.get('content', '') for m in messages if m.get('role') == 'system'), '')
                prompt, context = s.get('system_prompt', ''), s.get('prompt_context_text', '')
                base = '\n\n'.join(part for part in (prompt, context) if part)
                if base and (system == base or system.startswith(base + '\n\n')):
                    context = (context + system[len(base):]).strip()
                    config.emit({'type': 'trace_context', 'system': prompt, 'context': context})
                else:
                    # A replacement context plugin may construct a different prompt.
                    config.emit({'type': 'trace_context', 'system': system})
            message = await request_with_retry(lambda: request(messages), config.emit)
            if not isinstance(message, dict) or message.get('role') != 'assistant':
                raise ValueError('Model must return an assistant message')
            if not has_answer(message) and attempt == 1:
                log.warning('Model returned no answer or tool calls; retrying with an explicit response instruction')
                if config.emit:
                    config.emit({'type': 'model_retry', 'message': '模型未返回正文或工具调用，正在调整请求后重试', 'delay_seconds': 0})
                message = await request(require_answer(messages), recovering=True)
                if not isinstance(message, dict) or message.get('role') != 'assistant':
                    raise ValueError('模型返回了无法识别的消息格式')
            if not has_answer(message):
                raise ValueError(f'第 {s["iteration"]} 轮模型未返回正文或工具调用，重试后仍未产生答案。'
                                 '可检查模型服务状态，或换一个主模型后重试。')
            log.info('Model request completed duration_ms={} tool_calls={}', (time.monotonic() - started) * 1000, len(message.get('tool_calls') or []))
            if config.emit and message.get('content'):
                config.emit({'type': 'trace_assistant', 'content': message['content'], 'iteration': s['iteration']})
            return Result(set={'last_model_result': message}, append={'messages': [message]})
        except Exception as exc:
            log.warning('Model request failed duration_ms={} error_type={}', (time.monotonic() - started) * 1000, type(exc).__name__)
            error = (str(exc) or '模型请求超时') if isinstance(exc, TimeoutError) else str(exc) or f'模型请求失败：{type(exc).__name__}'
            return Result(set={'last_model_result': {'error': error}})

    return {'llm': llm}
