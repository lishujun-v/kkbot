"""Project the scheduler's desktop state onto an authenticated phone."""
import math
import re
import time

PAGE_SIZE = 30
LAST_SUPPORTED_TIME = 4102444800  # 2100-01-01 UTC
FIELDS = {'prompt', 'next_at', 'interval_seconds'}
COMMAND_FIELDS = {
    'list': {'after'},
    'detail': {'job'},
    'create': FIELDS,
    'update': FIELDS | {'job'},
    'enable': {'job', 'enabled'},
    'run': {'job'},
    'delete': {'job'},
}


def job_id(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{32}', value):
        raise ValueError
    return value


def project(scheduler, job, *, detail=False):
    output = {key: job[key] for key in ('id', 'enabled', 'next_at', 'interval_seconds',
                                        'last_result', 'finished_at')}
    output.update(active=scheduler.is_active(job['id']),
                  prompt=job['prompt'] if detail else job['prompt'][:160])
    return output


def schedules(scheduler, msg):
    action = msg.get('action')
    fields = COMMAND_FIELDS.get(action)
    if fields is None or set(msg) - {'type', 'id', 'op', 'action'} != fields:
        raise ValueError
    if action == 'list':
        after = msg['after']
        rows = scheduler.page(job_id(after) if after != '' else '', PAGE_SIZE + 1)
        return dict(items=[project(scheduler, job) for job in rows[:PAGE_SIZE]],
                    after=rows[PAGE_SIZE - 1]['id'] if len(rows) > PAGE_SIZE else None)
    if action in ('create', 'update'):
        when, interval = msg['next_at'], msg['interval_seconds']
        if type(when) not in (int, float) or not time.time() < when <= LAST_SUPPORTED_TIME:
            return dict(status='future_time_required')
        if interval is not None and (type(interval) not in (int, float)
                                     or interval < 60 or not math.isfinite(interval)):
            return dict(status='invalid_interval')
        payload = {field: msg[field] for field in FIELDS}
        if action == 'create':
            scheduler.create(payload)
        else:
            scheduler.update(job_id(msg['job']), payload)
        return dict(status='ok')
    ident = job_id(msg['job'])
    if action == 'detail':
        return dict(item=project(scheduler, scheduler.get(ident), detail=True))
    if action == 'enable':
        if type(msg['enabled']) is not bool:
            raise ValueError
        return dict(status='ok' if scheduler.set_enabled(ident, msg['enabled']) else 'future_time_required')
    if action == 'run':
        return dict(status=scheduler.run_now(ident))
    scheduler.delete(ident)
    return dict(status='ok')
