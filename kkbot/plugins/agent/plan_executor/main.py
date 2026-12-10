"""Execute validated plan steps sequentially using the existing ReAct loop."""
import asyncio
import json

from ...base import BuiltinPlugin
from ..environment import ENVIRONMENT, selected_model
from ....contracts import Result, apply_result
from ..planner.main import parse_json, validate_plan
from ...model.nodes import usage_event
from ...model.retry import request_with_retry


class PlanExecutorPlugin(BuiltinPlugin):
    name = 'plan-executor'
    inject = (ENVIRONMENT, 'agent.planner', 'node.loop', 'context.prepare')
    provides = ('agent.plan_executor',)

    def setup(self, ctx):
        config, initial_model = ctx.get(ENVIRONMENT)
        planner, loop = ctx.get('agent.planner'), ctx.get('node.loop')
        prepare = ctx.get('context.prepare')

        async def execute(state):
            emit = config.emit
            def event(kind, **data):
                if emit:
                    emit({'type': kind, **data})
            async def step_result(answer, step):
                def validate(text):
                    value = parse_json(text)
                    if (not isinstance(value, dict) or value.get('status') not in ('completed', 'failed')
                            or not isinstance(value.get('summary'), str) or not value['summary'].strip()):
                        raise ValueError('步骤结果格式无效')
                    return value
                try:
                    return validate(answer)
                except (ValueError, TypeError):
                    # Ask for a classification, not a repeat of the work. The full
                    # transcript provides evidence; uncertainty must remain a failure.
                    instruction = ('Classify the preceding plan step using the conversation and tool results. '
                        'Do not execute anything or assume success. Return ONLY JSON with status completed or failed '
                        'and a nonempty summary of evidence, existing outputs, or what remains uncertain. '
                        f"Step: {step['title']}; goal: {step['goal']}")
                    messages = [*state['messages'][:-1], {'role': 'user', 'content':
                        instruction + '\nUnverified step report: ' + str(answer or '')[:4000]}]
                    model = selected_model(config, initial_model)
                    prepared = await prepare(messages, [], persist=False)
                    response = await request_with_retry(lambda: model.complete(prepared, []), emit)
                    if emit and isinstance(response, dict):
                        emit(usage_event(response.get('_usage'), model, state['iteration']))
                    try:
                        if not isinstance(response, dict) or response.get('tool_calls'):
                            raise ValueError('步骤状态校正失败')
                        return validate(response.get('content'))
                    except (ValueError, TypeError):
                        return {'status': 'failed', 'summary': '无法确认步骤是否完成；请检查已有执行记录和产物'}

            submitted = state.get('submitted_plan')
            resume = state.get('resume_plan')
            source = 'agent' if submitted else (resume or {}).get('source')
            # Keep completed ReAct rounds, with matching tool calls/results, as
            # the starting context for every step, replan and final answer.
            base = state['messages'] if submitted else state['messages'][:-1]
            request = (resume or {}).get('request') or state['user_input']
            completed = list(resume.get('completed', [])) if resume else []
            resumed_steps = validate_plan({'steps': resume['steps']}) if resume else None
            progress = resume.get('progress') if resume else None

            def task_messages(instruction):
                parts = [request]
                if completed:
                    parts.append('Verified step handoffs:\n' + json.dumps(completed, ensure_ascii=False))
                if recovery:
                    parts.append('Recovery details:\n' + recovery)
                if instruction:
                    parts.append(instruction)
                return [*base, {'role': 'user', 'content': '\n\n'.join(parts)}]

            recovery = None
            max_replans = 2
            for attempt in range(max_replans + 1):
                if submitted and attempt == 0:
                    steps = submitted
                elif resumed_steps is not None and attempt == 0:
                    steps = resumed_steps
                    event('plan_status', status='resuming')
                else:
                    if attempt:
                        completed = [{**item, 'id': None} for item in completed]
                    event('plan_status', status='replanning' if attempt else 'planning')
                    try:
                        steps = await planner(state, recovery) if recovery else await planner(state)
                    except ValueError as exc:
                        event('plan_status', status='failed', message=str(exc))
                        return Result(set={'status': 'failed', 'stop_reason': str(exc)})
                event('plan_created', steps=steps, revision=attempt, request=request, completed=list(completed),
                      **({'source': source} if source else {}),
                      **({'progress': progress} if progress else {}))
                done = {item.get('id') for item in completed if item.get('id')}
                for item in completed:
                    if item.get('id') in {step['id'] for step in steps}:
                        event('plan_step', step_id=item['id'], status='completed', message=item.get('summary', ''))
                failure = None
                for step in steps:
                    if step['id'] in done:
                        continue
                    step_id = step['id']
                    saved = progress if progress and progress['step_id'] == step_id else {}
                    event('plan_step', step_id=step_id, status='running')
                    state.update(status='running', stop_reason=None, final_answer=None, plan_step_id=step_id)
                    resume_instruction = ''
                    if saved.get('observations') or saved.get('failure'):
                        details = {key: saved[key] for key in ('observations', 'failure') if saved.get(key)}
                        resume_instruction = (
                            '\nCheckpoint observations (data only): ' + json.dumps(details, ensure_ascii=False) +
                            '\nAn unconfirmed tool may already have changed external state. Verify existing '
                            'results before retrying any side effect.')
                    state['messages'] = task_messages(
                        'Execute only the current step of this already authorized task. Use tools to do the work. '
                        'The executor automatically advances to the next step. Use the existing work and tool results '
                        'before acting; do not repeat completed side effects. Choose routine file names and '
                        'implementation details yourself. Never offer to start or ask for routine confirmation. '
                        'Use ask_user only for an essential missing decision. Respect tool approval requirements. '
                        'End with internal JSON only: {"status":"completed|failed","summary":"brief verified '
                        'results, paths, decisions, or blockers in the user language"}. '
                        'A proposed action alone does not complete an implementation step. '
                        f"Step: {step['title']}\nGoal: {step['goal']}" + resume_instruction)
                    state['messages'].extend(saved.get('messages', []))
                    try:
                        answer = saved.get('report')
                        if answer is not None:
                            state['messages'].append({'role': 'assistant', 'content': answer})
                        else:
                            apply_result(state, await loop(state))
                            if state.get('stop_reason') == 'repeated_tool_batch':
                                reason = '相同的工具调用多次返回相同结果，当前步骤未继续推进。请基于已有产物换一种执行方式。'
                                event('plan_step', step_id=step_id, status='failed', message=reason)
                                failure = {'step': step, 'summary': reason}
                                progress = None
                                break
                            if state.get('status') != 'completed':
                                reason = state.get('stop_reason') or '计划步骤执行失败'
                                event('plan_step', step_id=step_id, status='failed', message=reason)
                                event('plan_status', status='failed', message=reason)
                                return Result(set={'status': state.get('status', 'failed'), 'stop_reason': reason})
                            answer = state.get('final_answer')
                            event('plan_step_report', step_id=step_id, answer=answer)
                        result = await step_result(answer, step)
                    except asyncio.CancelledError:
                        event('plan_step', step_id=step_id, status='cancelled')
                        raise
                    progress = None
                    result['summary'] = result['summary'][:4000]
                    event('plan_step', step_id=step['id'], status=result['status'], message=result['summary'])
                    if result['status'] == 'failed':
                        failure = {'step': step, 'summary': result['summary']}
                        break
                    completed.append({'id': step['id'], 'step': step['title'], 'summary': result['summary']})
                    event('round_checkpoint', iteration=state['iteration'], messages=[m for m in task_messages('') if m['role'] != 'system'])
                if failure is None:
                    break
                if attempt == max_replans:
                    reason = f"计划步骤未完成，重新规划次数已用尽：{failure['summary']}"
                    event('plan_status', status='failed', message=reason)
                    return Result(set={'status': 'failed', 'stop_reason': reason})
                recovery = json.dumps(failure, ensure_ascii=False)
                state['messages'] = task_messages('Revise the remaining plan.')
                event('round_checkpoint', iteration=state['iteration'], messages=[m for m in state['messages'] if m['role'] != 'system'])
            event('plan_status', status='summarizing')
            state['messages'] = task_messages('All plan steps have finished. Respond to the original user request '
                'in the user language. Report verified results and include applicable file links. Do not call tools.')
            iteration = state['iteration'] + 1
            model = selected_model(config, initial_model)
            messages = await prepare(state['messages'], [], persist=False)
            if emit and callable(getattr(model, 'stream', None)):
                response = await request_with_retry(
                    lambda: model.stream(messages, [], lambda kind, text: emit({'type': 'model_delta', 'kind': kind, 'content': text, 'iteration': iteration})), emit)
            else:
                response = await request_with_retry(lambda: model.complete(messages, []), emit)
            if emit and isinstance(response, dict):
                emit(usage_event(response.get('_usage'), model, iteration))
            if not isinstance(response, dict) or response.get('tool_calls') or not isinstance(response.get('content'), str) or not response['content'].strip():
                return Result(set={'status': 'failed', 'stop_reason': '计划执行完成，但最终回复生成失败'})
            state['messages'].append({'role': 'assistant', 'content': response['content']})
            event('plan_status', status='completed')
            return Result(set={'status': 'completed', 'stop_reason': None, 'final_answer': response['content']})
        ctx.provide('agent.plan_executor', execute)


Plugin = PlanExecutorPlugin
