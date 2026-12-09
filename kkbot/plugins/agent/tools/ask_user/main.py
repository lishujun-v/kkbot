"""Interactive clarification tool and run-scoped response broker."""
import asyncio
import uuid

from ....base import BuiltinPlugin
from ...environment import ENVIRONMENT

PARAMETERS = {
    'type': 'object', 'additionalProperties': False,
    'properties': {
        'question': {'type': 'string', 'minLength': 1, 'maxLength': 2000},
        'type': {'enum': ['text', 'single_choice', 'multiple_choice', 'select']},
        'options': {'type': 'array', 'minItems': 2, 'maxItems': 20,
                    'items': {'type': 'string', 'minLength': 1, 'maxLength': 200}, 'uniqueItems': True},
        'placeholder': {'type': 'string', 'maxLength': 200},
    }, 'required': ['question', 'type'],
}


def validate_answer(question, answer):
    kind = question['type']
    options = question.get('options', [])
    if kind == 'text':
        return isinstance(answer, str) and 0 < len(answer.strip()) <= 4000
    if kind == 'multiple_choice':
        return (isinstance(answer, list) and bool(answer) and len(answer) == len(set(answer))
                and all(isinstance(value, str) and value in options for value in answer))
    return isinstance(answer, str) and answer in options


class QuestionBroker:
    def __init__(self):
        self.pending = {}

    async def request(self, run_id, emit, question):
        request_id = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = (run_id, future, question)
        try:
            emit({**question, 'question_type': question['type'], 'type': 'user_question', 'request_id': request_id})
            answer = await future
            emit({'type': 'user_question_resolved', 'request_id': request_id, 'answer': answer})
            return answer
        finally:
            self.pending.pop(request_id, None)

    def answer(self, run_id, request_id, answer):
        entry = self.pending.get(request_id) if isinstance(request_id, str) else None
        try:
            valid = entry and entry[0] == run_id and not entry[1].done() and validate_answer(entry[2], answer)
        except (TypeError, ValueError):
            valid = False
        if not valid:
            return False
        entry[1].set_result(answer)
        return True

    def close(self):
        for _, future, _ in self.pending.values():
            if not future.done():
                future.cancel()
        self.pending.clear()


class QuestionBrokerPlugin(BuiltinPlugin):
    name = 'question-broker'
    provides = ('question.broker',)

    def setup(self, ctx):
        broker = QuestionBroker()
        ctx.provide('question.broker', broker)
        ctx.effect(broker.close)


class AskUserToolPlugin(BuiltinPlugin):
    name = 'ask-user'
    inject = ('tool.registry', ENVIRONMENT)

    def setup(self, ctx):
        config, _ = ctx.get(ENVIRONMENT)
        async def ask(**question):
            if question['type'] != 'text' and len(question.get('options', [])) < 2:
                return {'error': 'Choice questions require at least two options.'}
            if question['type'] == 'text' and question.get('options'):
                return {'error': 'Text questions do not accept options.'}
            if not config.ask_user:
                return {'error': 'User interaction is unavailable in this task.'}
            answer = await config.ask_user(question)
            return {'answer': answer}
        ctx.effect(ctx.get('tool.registry').register('ask_user',
            'Ask the user for essential missing information, then wait for their response. '
            'Use text, single_choice, multiple_choice, or select; provide options for choice types.',
            PARAMETERS, ask))


Plugin = AskUserToolPlugin
