"""Correlate provider-bound inputs and outputs without logging their contents."""
import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar

from ..observability.logging import get_logger


_observer = ContextVar('model_exchange_observer', default=None)
log = get_logger(__name__)


@contextmanager
def observe_exchanges(observer):
    token = _observer.set(observer)
    try:
        yield
    finally:
        _observer.reset(token)


def _digest(value):
    encoded = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(encoded.encode('ascii')).hexdigest()


def _call_signature(call):
    function = call.get('function') if isinstance(call, dict) else None
    if not isinstance(function, dict):
        return None
    arguments = function.get('arguments')
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except (ValueError, RecursionError):
            pass
    return function.get('name'), arguments


def _exchange_fields(body, message, response_id):
    thinking = message.get('reasoning_content') or message.get('reasoning')
    if not isinstance(thinking, str):
        thinking = [block['thinking'] for block in message.get('_anthropic_blocks') or ()
                    if isinstance(block, dict) and block.get('type') == 'thinking'
                    and isinstance(block.get('thinking'), str)]
    calls = message.get('tool_calls')
    signatures = [_call_signature(call) for call in calls] if isinstance(calls, list) else []
    call_ids = [call.get('id') for call in calls if isinstance(call, dict)] if isinstance(calls, list) else []
    return {
        'input_sha256': _digest({'system': body.get('system'), 'messages': body['messages']}),
        'input_messages': len(body['messages']),
        'thinking_sha256': _digest(thinking) if thinking else None,
        'tool_calls_sha256': _digest(signatures) if signatures and all(signatures) else None,
        'tool_call_ids_sha256': _digest(call_ids) if call_ids else None,
        'provider_response_id_sha256': _digest(response_id) if isinstance(response_id, str) and response_id else None,
        'tool_calls': len(calls) if isinstance(calls, list) else 0,
    }


def record_exchange(body, message, *, response_id=None):
    if isinstance(message, dict):
        response_id = message.pop('_provider_response_id', response_id)
    observer = _observer.get()
    if observer is not None and isinstance(message, dict):
        try:
            fields = _exchange_fields(body, message, response_id)
        except (TypeError, ValueError, RecursionError) as exc:
            log.warning('Unable to fingerprint model exchange ({})', type(exc).__name__)
        else:
            observer(fields)
    return message
