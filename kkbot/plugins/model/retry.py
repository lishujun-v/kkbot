"""Bounded retries for transient model requests."""
import asyncio
import logging

from .providers import TemporaryProviderError

log = logging.getLogger(__name__)


async def request_with_retry(request, emit=None):
    try:
        return await request()
    except (TimeoutError, TemporaryProviderError) as exc:
        log.warning('Model request failed (%s); retrying once', type(exc).__name__)
        if emit:
            emit({'type': 'model_retry', 'message': '模型请求超时或服务暂时不可用，正在重试', 'delay_seconds': 1})
        await asyncio.sleep(1)
        return await request()
