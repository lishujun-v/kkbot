"""Per-run tool definitions, validation, execution and event projection."""
import asyncio
import json

from jsonschema import Draft202012Validator

from ...observability.logging import get_logger
from ....contracts import Result
from ..environment import execution_mode

log = get_logger(__name__)
MAX_PARALLEL_TOOLS = 4


class ToolRegistry:
    def __init__(self, config=None):
        self._tools = {}
        self._config = config

    def register(self, name, description, parameters, handler, *, parallel_safe=False, capability_names=None, available=None):
        """Opt in only when a handler can overlap other parallel-safe calls."""
        allowed = getattr(self._config, 'allowed_tools', None)
        if allowed is not None and not set(capability_names or (name,)).intersection(allowed):
            return lambda: None
        if name in self._tools:
            raise ValueError(f'Duplicate tool: {name}')
        Draft202012Validator.check_schema(parameters)
        definition = {'name': name, 'description': description, 'parameters': parameters}
        self._tools[name] = definition, Draft202012Validator(parameters), handler, parallel_safe, available

        return lambda: self._tools.pop(name, None)

    def available(self, name):
        tool = self._tools.get(name)
        return tool is not None and (tool[4] is None or tool[4]())

    def definitions(self, *, include_inactive=False):
        return [{'type': 'function', 'function': definition}
                for name, (definition, *_) in self._tools.items() if include_inactive or self.available(name)]

    def can_run_in_parallel(self, name):
        tool = self._tools.get(name)
        return bool(tool and tool[3] and not getattr(self._config, 'execution_checkpoint', None))

    async def _authorize(self, name, args):
        config = self._config
        if not getattr(config, 'web_shell', False) or execution_mode(config) != 'ask':
            return None
        if not config.approval:
            return '授权渠道不可用，工具未执行'
        details = f'{name}\n{json.dumps(args, ensure_ascii=False, indent=2)}'
        decision = await config.approval(details, config.workdir, f'kkbot 请求执行工具 {name}。请确认调用参数。')
        mode = execution_mode(config)
        if decision is False:
            return '用户未授权该工具调用，工具未执行'
        if mode == 'safe':
            return '已切换到安全模式，本次调用未获授权，工具未执行'
        if decision is not True and not (decision is None and mode == 'auto'):
            return '该工具调用未获授权，工具未执行'
        return None

    async def invoke(self, name, raw_args, *, timeout=None):
        if not self.available(name):
            return {'error': f'Unknown tool: {name}'}
        _, validator, handler, _, _ = self._tools[name]
        try:
            args = json.loads(raw_args)
            error = next(validator.iter_errors(args), None)
            if error:
                return {'error': f'Invalid tool arguments: {error.message}'}
            if message := await self._authorize(name, args):
                return {'error': message, 'permission_denied': True}
            if not self.available(name):
                return {'error': f'Tool no longer available: {name}'}
            if checkpoint := getattr(self._config, 'execution_checkpoint', None):
                await checkpoint()
            if timeout is None:
                result = await handler(**args)
            else:
                result = await asyncio.wait_for(handler(**args), timeout)
            if not isinstance(result, dict):
                raise TypeError('Tool result must be a JSON object')
            json.dumps(result, allow_nan=False)
            return result
        except asyncio.TimeoutError:
            log.warning('Tool timed out: {}', name)
            suffix = f' after {timeout:g} seconds' if timeout is not None else ''
            return {'error': f'Tool {name} timed out{suffix}', 'timed_out': True}
        except (ValueError, OSError) as exc:
            return {'error': str(exc)}
        except Exception:
            log.exception('Tool failed: {}', name)
            return {'error': f'Tool {name} failed; see server log'}


def create_nodes(config, registry):
    async def load_tools(_):
        return Result(set={'tools': registry.definitions(include_inactive=True)})

    return {'load_tools': load_tools, 'bash': create_dispatch(config, registry)}


def create_dispatch(config, registry, finished=None):
    async def execute(call, step_id):
        fn = call['function']
        event = {'tool': fn['name'], 'call_id': call['id']}
        try:
            if config.emit:
                config.emit({'type': 'tool_start', **event, 'arguments': fn['arguments']})
                # Let the outbox deliver the start frame even for a fast or blocking handler.
                await asyncio.sleep(0)
            # Bash and ask_user own their deadlines. For every other tool the
            # execution timer starts after the permission decision.
            timeout = None if fn['name'] in ('bash', 'ask_user') else getattr(config, 'tool_timeout_seconds', 180)
            result = await registry.invoke(fn['name'], fn['arguments'], timeout=timeout)
        except asyncio.CancelledError:
            if finished:
                await finished(call, {'error': '工具执行中断', 'cancelled': True}, step_id)
            if config.emit:
                config.emit({'type': 'tool_result', **event, 'content': {'error': '工具执行中断（任务超时或已停止）', 'cancelled': True}})
            raise
        if config.emit:
            config.emit({'type': 'tool_result', **event, 'content': result})
        if finished:
            await finished(call, result, step_id)
        return {'role': 'tool', 'tool_call_id': call['id'],
                'content': json.dumps(result, ensure_ascii=False)}

    async def run_batch(batch, step_id):
        if len(batch) == 1:
            return [await execute(batch[0], step_id)]
        tasks = [asyncio.create_task(execute(call, step_id)) for call in batch]
        try:
            # Tool events reflect completion order, while model messages keep call order.
            return await asyncio.gather(*tasks)
        finally:
            pending = [task for task in tasks if not task.done()]
            if pending:
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)

    async def dispatch(state):
        step_id = state.get('plan_step_id')
        messages = []
        batch = []
        for call in state['last_model_result']['tool_calls']:
            if registry.can_run_in_parallel(call['function']['name']):
                batch.append(call)
                if len(batch) == MAX_PARALLEL_TOOLS:
                    messages.extend(await run_batch(batch, step_id))
                    batch.clear()
                continue
            # Mutating tools and tools with unknown side effects form serial barriers.
            if batch:
                messages.extend(await run_batch(batch, step_id))
                batch.clear()
            messages.append(await execute(call, step_id))
        if batch:
            messages.extend(await run_batch(batch, step_id))
        return Result(append={'messages': messages})

    return dispatch
