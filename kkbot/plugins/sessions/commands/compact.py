"""Manual compaction of model context, independent of the visible transcript."""
import asyncio
import json
from bisect import bisect_right
from importlib.resources import files
from time import monotonic

from ...observability.logging import get_logger
from ...agent.context import SUMMARY_ACK, SUMMARY_PREFIX, estimate_tokens
from ...model import ModelOutputLimitError

log = get_logger(__name__)
SUMMARY_OUTPUT_LIMIT = 3072
SUMMARY_RETRY_LIMIT = 6144
SUMMARY_THINKING_LIMIT = 500
MAX_INPUT_TOKENS = 24000
# Each batch is one full model round trip, so the total time scales with the batch count.
BATCH_TIMEOUT_SECONDS = 90


class CompactTimeoutError(TimeoutError):
    """A single summary batch outlived its own budget; the transcript stays untouched."""

    def __init__(self, batch, total, timeout):
        super().__init__(f'压缩第 {batch}/{total} 批超时（单批 {timeout} 秒）')
        self.batch, self.total, self.timeout = batch, total, timeout


class InvalidSummaryError(RuntimeError):
    pass


def _summary_messages(instruction, handoff, fragment):
    return [
        {'role': 'system', 'content': instruction},
        {'role': 'user', 'content': json.dumps({
            'previous_handoff': handoff, 'history_fragment': fragment,
        }, ensure_ascii=False, separators=(',', ':'))},
    ]


def _split_evidence(evidence, instruction, input_budget, handoff_budget):
    if len(evidence) <= input_budget * 3 and estimate_tokens(
            _summary_messages(instruction, '', evidence)) <= input_budget:
        return [evidence]

    fragments = []
    start = 0
    # Reserve room for the rolling summary and JSON escaping in subsequent requests.
    budget = input_budget - handoff_budget * 2
    while start < len(evidence):
        ends = range(start + 1, min(len(evidence), start + max(0, budget) * 3) + 1)
        fit = bisect_right(ends, budget, key=lambda end: estimate_tokens(
            _summary_messages(instruction, '', evidence[start:end])))
        if not fit:
            raise InvalidSummaryError('模型的可用上下文不足以压缩历史，请选择上下文窗口更大的模型')
        end = ends[fit - 1]
        fragments.append(evidence[start:end])
        start = end
    return fragments


async def _complete(model, messages, batch, total):
    """Bound one summary batch, so a slow gateway cannot consume the whole command."""
    try:
        async with asyncio.timeout(BATCH_TIMEOUT_SECONDS):
            return await model.complete(messages, [])
    except TimeoutError as exc:
        raise CompactTimeoutError(batch, total, BATCH_TIMEOUT_SECONDS) from exc


async def summarize_earlier(history, model_factory, *, window, max_output, thinking_budget=0, progress=None):
    user_turns = [index for index, message in enumerate(history) if message.get('role') == 'user']
    # Keep the latest user message and its whole answer/tool sequence intact when
    # there is older evidence to summarize.
    split = user_turns[-1] if len(user_turns) > 1 else len(history)
    earlier, recent = history[:split], history[split:]
    if not earlier:
        return history
    already_compacted = (len(earlier) == 2 and earlier[0].get('role') == 'user'
                         and str(earlier[0].get('content')).startswith(SUMMARY_PREFIX)
                         and earlier[1] == {'role': 'assistant', 'content': SUMMARY_ACK})
    retry_budget = min(max_output, SUMMARY_RETRY_LIMIT, window // 4)
    output_budget = min(retry_budget, SUMMARY_OUTPUT_LIMIT + thinking_budget)
    # Keep enough space for the bounded retry and protocol framing.
    available = window - retry_budget - min(512, window // 10)
    input_budget = min(MAX_INPUT_TOKENS, available)
    if recent and estimate_tokens(recent) > available // 2:
        earlier, recent = history, []
    elif already_compacted:
        return history
    instruction = files(__package__).joinpath('summary.md').read_text(encoding='utf-8')
    evidence = json.dumps(earlier, ensure_ascii=False, separators=(',', ':'))
    fragments = _split_evidence(evidence, instruction, input_budget, retry_budget)
    total = len(fragments)
    model = model_factory(output_budget)
    if progress:
        await progress(phase='summarizing', completed=0, total=total)
    summary = ''
    for completed, fragment in enumerate(fragments, start=1):
        messages = _summary_messages(instruction, summary, fragment)
        input_tokens = estimate_tokens(messages)
        if input_tokens > input_budget:
            raise InvalidSummaryError('上一批摘要过长，无法安全压缩剩余历史')
        started = monotonic()
        log.info('Compact batch started batch={}/{} input_estimate={} output_limit={}',
                 completed, total, input_tokens, output_budget)
        try:
            response = await _complete(model, messages, completed, total)
        except ModelOutputLimitError as exc:
            _log_truncation(completed, total, output_budget, exc)
            if retry_budget <= output_budget:
                raise
            if progress:
                await progress(phase='retrying', completed=completed - 1, total=total)
            # Keep the expanded cap for the remaining batches after a gateway hits the fast cap.
            output_budget = retry_budget
            model = model_factory(output_budget)
            try:
                response = await _complete(model, messages, completed, total)
            except ModelOutputLimitError as retry_exc:
                _log_truncation(completed, total, output_budget, retry_exc)
                raise
        content = response.get('content') if isinstance(response, dict) else None
        if not isinstance(content, str) or not content.strip() or response.get('tool_calls'):
            raise InvalidSummaryError('模型未返回有效的会话摘要')
        summary = content.strip()
        log.info('Compact batch finished batch={}/{} elapsed={:.2f}s summary_estimate={}',
                 completed, total, monotonic() - started, estimate_tokens(summary))
        if progress:
            await progress(phase='summarizing', completed=completed, total=total)
    compacted = [
        {'role': 'user', 'content': SUMMARY_PREFIX + summary},
        {'role': 'assistant', 'content': SUMMARY_ACK},
        *recent,
    ]
    return compacted if estimate_tokens(compacted) < estimate_tokens(history) else history


def _log_truncation(batch, total, cap, error):
    log.warning(
        'Compact batch truncated batch={}/{} output_limit={} visible_chars={} '
        'reasoning_reported={} output_tokens={} reasoning_tokens={}',
        batch, total, cap, error.visible_chars, error.reasoning_reported,
        error.output_tokens, error.reasoning_tokens)
