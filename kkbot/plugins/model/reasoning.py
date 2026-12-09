"""Translate the chat reasoning selector into provider request settings."""
from urllib.parse import urlsplit

DEFAULT_REASONING_EFFORT = 'medium'
REASONING_EFFORTS = (
    {'id': 'low', 'label': '低', 'tokens': 500},
    {'id': 'medium', 'label': '中', 'tokens': 1000},
    {'id': 'high', 'label': '高', 'tokens': 2000},
    {'id': 'xhigh', 'label': '极高', 'tokens': 3000},
    {'id': 'ultra', 'label': 'Ultra', 'tokens': 4000},
)
ANTHROPIC_BUDGETS = (1024, 1536, 2048, 3000, 4000)
ANTHROPIC_DEFAULT_OUTPUT = 4096


def reasoning_options(settings):
    protocol = settings.get('provider')
    max_tokens = settings.get('max_tokens')
    levels = REASONING_EFFORTS
    if protocol == 'anthropic':
        levels = tuple({**level, 'tokens': budget} for level, budget in zip(levels, ANTHROPIC_BUDGETS))
        max_tokens = max_tokens or ANTHROPIC_DEFAULT_OUTPUT
    elif urlsplit(settings.get('base_url') or '').hostname == 'api.openai.com':
        levels = tuple({**level, 'tokens': None} for level in levels)
    available = [level for level in levels
                 if level['tokens'] is None or max_tokens is None or level['tokens'] < max_tokens]
    default = next((level['id'] for level in available if level['id'] == DEFAULT_REASONING_EFFORT), None)
    if default is None and available:
        default = available[0]['id']
    return {'levels': available, 'default': default}


def resolve_reasoning_effort(settings, effort):
    options = reasoning_options(settings)
    if effort is None:
        return options['default']
    if not any(level['id'] == effort for level in REASONING_EFFORTS):
        raise ValueError('推理强度无效')
    if not any(level['id'] == effort for level in options['levels']):
        raise ValueError('此推理强度的思考预算必须低于模型的最大输出')
    return effort


def apply_reasoning_effort(settings, effort):
    effort = resolve_reasoning_effort(settings, effort)
    level = next((level for level in reasoning_options(settings)['levels'] if level['id'] == effort), None)
    selected = {**settings, 'thinking_token_budget': level['tokens'] if level else None}
    if level and level['tokens'] is None:
        selected['reasoning_effort'] = 'max' if effort == 'ultra' else effort
    return selected
