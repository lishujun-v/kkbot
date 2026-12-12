"""Run-scoped, one-shot user approvals."""
import asyncio
import uuid

from ..base import BuiltinPlugin


class ApprovalBroker:
    def __init__(self):
        self.pending = {}

    async def request(self, run_id, emit, command, cwd, justification, *, timeout=120):
        request_id = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = (run_id, future)
        try:
            emit({'type': 'approval_request', 'request_id': request_id, 'command': command,
                  'workdir': str(cwd), 'justification': justification})
            try:
                approved = await asyncio.wait_for(future, timeout)
            except asyncio.TimeoutError:
                approved = False
            resolved = {'type': 'approval_resolved', 'request_id': request_id, 'approved': approved is True}
            if approved is None:
                resolved['reason'] = 'automatic_mode'
            emit(resolved)
            return approved
        finally:
            self.pending.pop(request_id, None)

    def decide(self, run_id, request_id, approved):
        entry = self.pending.get(request_id)
        if not entry or entry[0] != run_id or entry[1].done() or type(approved) is not bool:
            return False
        entry[1].set_result(approved)
        return True

    def resolve_pending(self, run_id, *, automatic=False):
        for owner, future in self.pending.values():
            if owner == run_id and not future.done():
                future.set_result(None if automatic else False)

    def close(self):
        for _, future in self.pending.values():
            if not future.done():
                future.cancel()
        self.pending.clear()


class ApprovalPlugin(BuiltinPlugin):
    name = 'approval'
    provides = ('approval.broker',)

    def setup(self, ctx):
        broker = ApprovalBroker()
        ctx.provide('approval.broker', broker)
        ctx.effect(broker.close)


Plugin = ApprovalPlugin
