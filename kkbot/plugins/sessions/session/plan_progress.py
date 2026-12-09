"""Rebuild a plan and its current step from committed session events."""
import json


def is_plan_continuation(prompt):
    return prompt.strip().lower().rstrip('。.!！ ') in (
        '继续', '继续吧', '继续执行', '继续任务', 'continue', 'resume',
    )


def _excerpt(value):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 600 else text[:300] + '\n[…已截取…]\n' + text[-300:]


def restore_plan(events, prompt):
    plan, progress = None, None
    completed = []
    tools = {}
    for event in events:
        kind = event.get('type')
        if kind == 'plan_created':
            if isinstance(event.get('completed'), list):
                completed = list(event['completed'])
            elif plan is not None:
                completed = [{**item, 'id': None} for item in completed]
            plan = event
            steps = {step['id']: step for step in plan['steps']}
            progress = event.get('progress')
            tools.clear()
        elif kind == 'plan_step' and plan:
            step_id, status = event.get('step_id'), event.get('status')
            if step_id not in steps:
                continue
            if status == 'completed':
                if not any(item.get('id') == step_id for item in completed):
                    completed.append({'id': step_id, 'step': steps[step_id]['title'],
                                      'summary': event.get('message', '')})
                if progress and progress['step_id'] == step_id:
                    progress = None
                    tools.clear()
            elif status == 'running' and (not progress or progress['step_id'] != step_id):
                progress = {'step_id': step_id}
                tools.clear()
            elif status == 'failed' and progress and progress['step_id'] == step_id:
                progress = {**progress, 'report': None, 'failure': event.get('message')}
        elif progress:
            if kind == 'round_checkpoint':
                messages = event['messages']
                if event.get('step_id') == progress['step_id']:
                    progress = {**progress, 'messages': messages}
                    tools.clear()
                elif not event.get('step_id') and messages and messages[-1].get('role') == 'tool':
                    # Older runs stored the whole turn. A finished tool round
                    # ends with a tool message, unlike the plan-level handoff.
                    last_user = next((i for i in range(len(messages) - 1, -1, -1)
                                      if messages[i].get('role') == 'user'), None)
                    if last_user is not None:
                        progress = {**progress, 'messages': messages[last_user + 1:]}
                        tools.clear()
            elif kind == 'plan_step_report' and event.get('step_id') == progress['step_id']:
                progress = {**progress, 'report': event['answer']}
            elif kind == 'tool_start':
                tools[event['call_id']] = {'tool': event['tool'], 'arguments': _excerpt(event['arguments']),
                                           'outcome': 'unconfirmed'}
            elif kind == 'tool_result' and event.get('call_id') in tools:
                result = event.get('content')
                if not (isinstance(result, dict) and result.get('cancelled')):
                    tools[event['call_id']].update(outcome='returned', result=_excerpt(result))
    if not plan:
        return None
    resume = {'steps': plan['steps'], 'completed': completed, 'request': plan.get('request') or prompt}
    if plan.get('source'):
        resume['source'] = plan['source']
    if progress:
        observations = [*progress.get('observations', []), *tools.values()][-4:]
        resume['progress'] = {**progress, 'observations': observations}
    return resume
