"""Implementation of the flow capabilities."""
import time
from ...observability.logging import get_logger
from ....contracts import Result
from ...model.nodes import usage_event
from ..environment import selected_model

log = get_logger(__name__)


def create_nodes(config, initial_model, prepare=lambda messages, tools: messages, task_guidance='', extra_guidance=None):
    async def start(_: dict) -> Result:
        return Result()

    async def context(s: dict) -> Result:
        additions = await extra_guidance(s) if extra_guidance else []
        context_text = '\n\n'.join(x for x in [s.get('self_context_text'), task_guidance, *additions,
                                               'Memory:\n' + s['memory'] if s['memory'] else ''] if x)
        system = '\n\n'.join(x for x in [s['system_prompt'], context_text] if x)
        return Result(set={'prompt_context_text': context_text,
                           'messages': [{'role': 'system', 'content': system}, *s['history'], {'role': 'user', 'content': s['user_input']}]})

    async def gate(s: dict) -> Result:
        reason = 'cancelled' if s['cancelled'] else 'timeout' if time.monotonic() >= s['deadline'] else 'iteration_limit' if s['iteration'] >= config.max_iterations else None
        if reason:
            return Result(set={'status': 'cancelled' if reason == 'cancelled' else 'stopped', 'stop_reason': reason}, route='stop')
        return Result(set={'iteration': s['iteration'] + 1}, route='continue')

    async def route(s: dict) -> Result:
        message = s['last_model_result']
        if 'error' in message:
            return Result(set={'status': 'failed', 'stop_reason': message['error']}, route='end')
        calls = message.get('tool_calls') or []
        if calls:
            ids = set()
            if not isinstance(calls, list):
                return Result(set={'status': 'failed', 'stop_reason': 'Invalid tool call list'}, route='end')
            for call in calls:
                fn = call.get('function') if isinstance(call, dict) else None
                if (not isinstance(fn, dict) or call.get('type') != 'function'
                        or not isinstance(fn.get('name'), str) or not fn['name']
                        or not isinstance(fn.get('arguments'), str)
                        or not isinstance(call.get('id'), str) or not call['id'] or call['id'] in ids):
                    return Result(set={'status': 'failed', 'stop_reason': 'Invalid tool call'}, route='end')
                ids.add(call['id'])
            return Result(route='bash')
        if isinstance(message.get('content'), str) and message['content'].strip():
            return Result(set={'status': 'completed', 'final_answer': message['content']}, route='end')
        return Result(set={'status': 'failed', 'stop_reason': 'Invalid model response'}, route='end')

    async def end(state: dict) -> Result:
        reason = state['stop_reason']
        if reason not in ('iteration_limit', 'repeated_tool_batch'):
            return Result()
        # One text-only finalization; it cannot trigger another tool round.
        if reason == 'repeated_tool_batch':
            cause = 'The same tool batch returned unchanged results repeatedly. Further execution was stopped.'
            notice = '相同的工具调用多次返回相同结果，已停止重复执行。'
        else:
            cause = 'The iteration budget is exhausted.'
            notice = f'已达到最大执行轮数（{config.max_iterations} 轮），任务未能继续执行。以下是当前进展：'
        messages = [*state['messages'], {'role': 'user', 'content':
            cause + ' Summarize verified progress and remaining work '
            'in the user’s language. Do not request tools.'}]
        answer = notice
        try:
            model = selected_model(config, initial_model)
            messages = await prepare(messages, [], persist=False)
            if config.emit and callable(getattr(model, 'stream', None)):
                message = await model.stream(messages, [], lambda kind, text: config.emit(
                    {'type': 'model_delta', 'kind': kind, 'content': text, 'iteration': state['iteration'] + 1}))
            else:
                message = await model.complete(messages, [])
            if config.emit and isinstance(message, dict):
                config.emit(usage_event(message.get('_usage'), model, state['iteration'] + 1))
            text = message.get('content')
            if message.get('role') == 'assistant' and not message.get('tool_calls') and isinstance(text, str) and text.strip():
                answer = notice + '\n\n' + text
        except Exception as exc:
            log.warning('Finalization failed: {}', type(exc).__name__)
        return Result(set={'final_answer': answer}, append={'messages': [{'role': 'assistant', 'content': answer}]})

    return {'start': start, 'context': context, 'gate': gate, 'route': route, 'end': end}
