"""guard-shared-files.py 시험 — 이 폴더의 훅을 임시 홈으로 실행한다."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'guard-shared-files.py')


class GuardSharedFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.realpath(self.tmp.name)
        for name in ('hooks', 'skills/x', 'projects/-x/memory'):
            os.makedirs(os.path.join(self.home, '.claude', name))
        os.makedirs(self.home + '/elsewhere')

    def tearDown(self):
        self.tmp.cleanup()

    def run_hook(self, path, opened='Developer/app', tool='Edit', cwd=None, tail='/s1.jsonl'):
        folder = re.sub(r'[^A-Za-z0-9]', '-', os.path.join(self.home, opened))
        key = 'notebook_path' if tool == 'NotebookEdit' else 'file_path'
        return self.run_raw(json.dumps({
            'tool_name': tool, 'tool_input': {key: path}, 'cwd': cwd or self.home,
            'transcript_path': self.home + '/.claude/projects/' + folder + tail}))

    def run_raw(self, text):
        out = subprocess.run([sys.executable, HOOK], input=text, capture_output=True, text=True, env=dict(os.environ, HOME=self.home))
        self.assertEqual((out.returncode, out.stderr), (0, ''))
        return json.loads(out.stdout)['hookSpecificOutput'] if out.stdout.strip() else None

    def assertDenied(self, result):
        self.assertIsNotNone(result)
        self.assertEqual(result['permissionDecision'], 'deny')

    def test_shared_files_denied_from_subfolder_session(self):
        for name in ('hooks/a.py', 'hooks/tests/b.py', 'skills/x/SKILL.md', 'settings.json', 'CLAUDE.md'):
            for tool in ('Edit', 'Write', 'MultiEdit', 'NotebookEdit'):
                with self.subTest(name=name, tool=tool):
                    self.assertDenied(self.run_hook(self.home + '/.claude/' + name, tool=tool))

    def test_message_names_file_and_next_step(self):
        reason = self.run_hook(self.home + '/.claude/CLAUDE.md')['permissionDecisionReason']
        for part in ('.claude/CLAUDE.md', 'guard-shared-files.py', '사용자에게 알린다'):
            self.assertIn(part, reason)

    def test_top_session_and_its_subagent_allowed_wherever_cwd_is(self):
        for tail in ('/s1.jsonl', '/s1/subagents/agent-1.jsonl'):
            self.assertIsNone(self.run_hook(self.home + '/.claude/hooks/a.py', opened='Developer', cwd='/', tail=tail))

    def test_subfolder_subagent_and_cd_to_top_still_denied(self):
        self.assertDenied(self.run_hook(self.home + '/.claude/hooks/a.py', cwd=self.home + '/Developer', tail='/s1/subagents/agent-1.jsonl'))

    def test_non_latin_subfolder_denied(self):
        self.assertDenied(self.run_hook(self.home + '/.claude/hooks/a.py', opened='Developer/한글'))

    def test_tilde_relative_and_links_denied(self):
        self.assertDenied(self.run_hook('~/.claude/CLAUDE.md'))
        self.assertDenied(self.run_hook('../hooks/a.py', cwd=self.home + '/.claude/skills'))
        os.symlink(self.home + '/.claude/hooks', self.home + '/link')
        self.assertDenied(self.run_hook(self.home + '/link/a.py'))
        os.symlink(self.home + '/elsewhere', self.home + '/.claude/skills/linked')
        self.assertDenied(self.run_hook(self.home + '/.claude/skills/linked/SKILL.md'))

    def test_memory_and_other_files_allowed(self):
        for name in ('.claude/projects/-x/memory/a.md', '.claude/리뷰렌즈.md', '.claude/CLAUDE.md.bak', '.claude/hooks-old/a.py',
                     'Developer/app/.claude/skills/y/SKILL.md', 'Developer/app/CLAUDE.md'):
            with self.subTest(name=name):
                self.assertIsNone(self.run_hook(os.path.join(self.home, name)))

    def test_unreadable_input_passes(self):
        path = self.home + '/.claude/hooks/a.py'
        for text in ('', 'not json', '[]', '{}', json.dumps({'tool_name': 'Edit', 'tool_input': {'file_path': path}}),
                     json.dumps({'tool_name': 'Edit', 'tool_input': {'file_path': path}, 'transcript_path': '/other/x.jsonl'})):
            self.assertIsNone(self.run_raw(text))


if __name__ == '__main__':
    unittest.main()
