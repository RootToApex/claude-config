"""guard-memory-overwrite.py 시험 — 임시 홈만 쓴다."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'guard-memory-overwrite.py')


class GuardMemoryOverwrite(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.realpath(self.tmp.name)
        self.mem = os.path.join(self.home, '.claude/projects/-x/memory')
        os.makedirs(self.mem)
        self.existing = os.path.join(self.mem, 'feedback-a.md')
        with open(self.existing, 'w') as f:
            f.write('old\n')

    def tearDown(self):
        self.tmp.cleanup()

    def run_hook(self, tool, path):
        out = subprocess.run(
            [sys.executable, HOOK], input=json.dumps({'tool_name': tool, 'tool_input': {'file_path': path}}),
            capture_output=True, text=True, env=dict(os.environ, HOME=self.home))
        self.assertEqual(out.returncode, 0, out.stderr)
        if not out.stdout.strip():
            return None
        return json.loads(out.stdout)['hookSpecificOutput']['permissionDecision']

    def test_write_existing_memory_denied(self):
        self.assertEqual(self.run_hook('Write', self.existing), 'deny')

    def test_write_existing_index_denied(self):
        index = os.path.join(self.mem, 'MEMORY.md')
        open(index, 'w').close()
        self.assertEqual(self.run_hook('Write', index), 'deny')

    def test_write_new_memory_allowed(self):
        self.assertIsNone(self.run_hook('Write', os.path.join(self.mem, 'new-fact.md')))

    def test_edit_existing_memory_allowed(self):
        self.assertIsNone(self.run_hook('Edit', self.existing))

    def test_write_outside_memory_allowed(self):
        other = os.path.join(self.home, '.claude/projects/-x/notes.md')
        open(other, 'w').close()
        self.assertIsNone(self.run_hook('Write', other))
        elsewhere = os.path.join(self.home, 'memory', 'a.md')
        os.makedirs(os.path.dirname(elsewhere))
        open(elsewhere, 'w').close()
        self.assertIsNone(self.run_hook('Write', elsewhere))

    def test_tilde_path_denied(self):
        self.assertEqual(self.run_hook('Write', '~/.claude/projects/-x/memory/feedback-a.md'), 'deny')

    def test_bad_input_passes(self):
        out = subprocess.run([sys.executable, HOOK], input='not json', capture_output=True, text=True)
        self.assertEqual((out.returncode, out.stdout), (0, ''))


if __name__ == '__main__':
    unittest.main()
