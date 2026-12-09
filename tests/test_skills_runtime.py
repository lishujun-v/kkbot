import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kkbot.plugins.agent.context.skills.nodes import discover_skills
from kkbot.plugins.agent.service import Config, run_agent


def write_skill(root, name, frontmatter, body='INSTRUCTIONS_FOR_SELECTED_SKILL'):
    path = root / name / 'SKILL.md'
    path.parent.mkdir(parents=True)
    path.write_text(f'---\n{frontmatter}\n---\n{body}', encoding='utf-8')
    return path


class SkillRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_current_mode_definitions_and_progressive_reads(self):
        class Model:
            def __init__(self):
                self.results = []

            async def complete(self, messages, tools):
                self.system = messages[0]['content']
                self.tools = [tool['function']['name'] for tool in tools]
                tool_messages = [message for message in messages if message['role'] == 'tool']
                self.results = [json.loads(message['content']) for message in tool_messages]
                calls = [
                    ('list_skills', {}),
                    ('read_skill', {'name': 'personal'}),
                    ('read_skill', {'name': 'code-only'}),
                ]
                if len(tool_messages) >= len(calls):
                    return {'role': 'assistant', 'content': 'done'}
                name, args = calls[len(tool_messages)]
                return {'role': 'assistant', 'content': None, 'tool_calls': [{
                    'id': str(len(tool_messages)), 'type': 'function',
                    'function': {'name': name, 'arguments': json.dumps(args)},
                }]}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / 'project'
            personal = root / 'data' / 'skills'
            write_skill(project, 'many', 'description: Project in two modes\nlabel: [调研, code]')
            write_skill(project, 'code-only', 'description: Code only\nlabel: 代码')
            write_skill(project, 'common', 'description: All modes\nlabel: []')
            write_skill(project, 'bad-label', 'description: Bad label\nlabel: [代码, invalid]')
            write_skill(personal, 'personal', 'description: Personal skill\nlabel: [代码]\nalways: true')
            write_skill(personal, 'missing-bin',
                        'description: Missing\nmetadata:\n  nanobot:\n    requires:\n      bins: [kkbot-nonexistent-test-command]')
            write_skill(root / 'workspace' / 'skills', 'workspace-only', 'description: Workspace skill')
            for mode, expected in [
                ('general', {'common', 'personal'}),
                ('research', {'common', 'many', 'personal'}),
                ('code', {'code-only', 'common', 'many', 'personal'}),
            ]:
                with self.subTest(mode=mode), patch('kkbot.plugins.agent.context.skills.nodes.PROJECT_SKILLS', project):
                    model = Model()
                    config = Config(data_dir=root / 'data', workdir=root / 'workspace', task_mode=mode)
                    state = await run_agent('查看 skills 并读取 personal', model, config)
                    self.assertEqual(state['status'], 'completed')
                    self.assertNotIn('INSTRUCTIONS_FOR_SELECTED_SKILL', model.system)
                    self.assertNotIn('Personal skill', model.system)
                    self.assertTrue({'list_skills', 'read_skill'} <= set(model.tools))
                    catalog, selected, code_only = model.results
                    self.assertEqual(catalog['mode'], mode)
                    self.assertEqual({skill['name'] for skill in catalog['skills']}, expected)
                    for skill in catalog['skills']:
                        self.assertEqual(set(skill), {'name', 'description', 'source', 'label'})
                    self.assertEqual(selected['label'], ['常规', '调研', '代码'])
                    self.assertEqual(selected['source'], 'personal')
                    self.assertIn('INSTRUCTIONS_FOR_SELECTED_SKILL', selected['content'])
                    self.assertEqual('content' in code_only, mode == 'code')
                    if mode != 'code':
                        self.assertIn('error', code_only)

    async def test_skill_outside_root_is_not_exposed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            outside = root / 'secret.md'
            outside.write_text('secret')
            skill = root / 'data' / 'skills' / 'linked'
            skill.mkdir(parents=True)
            (skill / 'SKILL.md').symlink_to(outside)
            self.assertEqual(discover_skills(Config(data_dir=root / 'data', workdir=root)), {})
