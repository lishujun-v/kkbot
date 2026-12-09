"""Normalize provider-bound messages without changing the stored transcript."""
from copy import deepcopy


def _clean(value):
    if isinstance(value, str):
        return value.encode('utf-8', 'replace').decode('utf-8')
    if isinstance(value, list):
        return [_clean(item) for item in value]
    if isinstance(value, dict):
        return {key: _clean(item) for key, item in value.items() if key != '_meta'}
    return value


def format_messages(messages, *, anthropic=False, model_source=None):
    allowed = {'role', 'content', 'tool_calls', 'tool_call_id', 'name', 'reasoning_content'}
    if anthropic:
        allowed.add('_anthropic_blocks')
    output = []
    for original in messages:
        msg = _clean({key: deepcopy(value) for key, value in original.items() if key in allowed})
        if model_source and original.get('_model_source') not in (None, model_source):
            msg.pop('_anthropic_blocks', None)
            msg.pop('reasoning_content', None)
        content = msg.get('content')
        if isinstance(content, dict):
            content = [content]
        if isinstance(content, list):
            content = [block for block in content if not (isinstance(block, dict)
                       and block.get('type') in ('text', 'input_text', 'output_text') and not block.get('text'))]
        if content is None or content == '' or content == []:
            content = None if msg.get('role') == 'assistant' and msg.get('tool_calls') else '(empty)'
        msg['content'] = content
        output.append(msg)
    return output
