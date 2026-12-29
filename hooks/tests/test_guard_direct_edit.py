"""guard-direct-edit.py·edit_targets.py 시험 — 이 폴더의 훅을 임시 홈·임시 상태로 실행한다."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(HOOKS, 'guard-direct-edit.py')
sys.path.insert(0, HOOKS)
from edit_targets import bash_targets  # noqa: E402


class GuardDirectEdit(unittest.TestCase):
    def setUp(self):
        # 임시 폴더 아래는 훅이 세지 않으므로 시험용 홈은 훅 폴더 옆에 만든다
        self.tmp = tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(__file__)), prefix='.home-')
        self.home = os.path.realpath(self.tmp.name)
        self.state = os.path.join(self.home, 'state')
        # 훅은 /private/tmp 를 건너뛰므로, 훅 폴더가 그 아래 있어도 시험이 되게 그 항목만 뺀 사본을 돌린다
        with open(HOOK, encoding='utf-8') as f:
            source = f.read()
        self.assertIn("SKIP = ('/tmp/', '/private/tmp/', ", source)
        self.hook = os.path.join(self.home, 'hook.py')
        with open(self.hook, 'w', encoding='utf-8') as f:
            f.write(source.replace("SKIP = ('/tmp/', '/private/tmp/', ", "SKIP = (HOME + '/tmp/', "))
        self.repo = self.make_repo('work/hooked')

    def tearDown(self):
        self.tmp.cleanup()

    def make_repo(self, name):
        path = os.path.join(self.home, name)
        os.makedirs(os.path.join(path, '.git'))
        return path

    def run_hook(self, tool, target, prompt='p1', session='s1', agent=None, cwd=None):
        key = {'Bash': 'command', 'NotebookEdit': 'notebook_path'}.get(tool, 'file_path')
        data = {'tool_name': tool, 'tool_input': {key: target}, 'session_id': session, 'cwd': cwd or self.repo}
        if prompt:
            data['prompt_id'] = prompt
        if agent:
            data['agent_id'] = agent
        return self.run_raw(json.dumps(data))

    def run_raw(self, text):
        out = subprocess.run([sys.executable, self.hook], input=text, capture_output=True, text=True,
                             env=dict(os.environ, HOME=self.home, DIRECT_EDIT_STATE=self.state, PYTHONPATH=HOOKS))
        self.assertEqual((out.returncode, out.stderr), (0, ''))
        return json.loads(out.stdout)['hookSpecificOutput'] if out.stdout.strip() else None

    def edit(self, *names, **kw):
        return [self.run_hook('Edit', os.path.join(kw.get('cwd') or self.repo, n), **kw) for n in names]

    def assertDenied(self, result):
        self.assertIsNotNone(result)
        self.assertEqual(result['permissionDecision'], 'deny')

    def test_third_file_denied_and_message_names_files(self):
        first, second, third = self.edit('a.py', 'b.md', 'c.py')
        self.assertEqual((first, second), (None, None))
        self.assertDenied(third)
        for part in ('3개째', 'a.py', 'b.md', 'c.py', 'Agent'):
            self.assertIn(part, third['permissionDecisionReason'])

    def test_same_files_again_allowed_even_after_denial(self):
        self.edit('a.py', 'b.py', 'c.py')
        self.assertEqual(self.edit('a.py', 'b.py', 'a.py'), [None] * 3)

    def test_every_edit_tool_counts(self):
        self.edit('a.py', 'b.py')
        self.assertDenied(self.run_hook('Write', self.repo + '/new/c.py'))
        self.assertDenied(self.run_hook('MultiEdit', 'c.py'))
        self.assertDenied(self.run_hook('NotebookEdit', self.repo + '/c.ipynb'))

    def test_bash_python_edits_denied(self):
        script = "cd %s; python3 - <<'E'\np=\"%s\"; s=open(p,encoding=\"utf-8\").read()\nopen(p,\"w\",encoding=\"utf-8\").write(s)\nE"
        self.assertIsNone(self.run_hook('Bash', script % (self.repo, 'docs/api.md'), cwd='/'))
        self.assertIsNone(self.run_hook('Bash', script % (self.repo, 'tests/test_a.py'), cwd='/'))
        self.assertIsNone(self.run_hook('Bash', script % (self.repo, 'docs/sa.md'), cwd='/'))
        self.assertDenied(self.run_hook('Bash', script % (self.repo, 'apps/x.py'), cwd='/'))

    def test_one_bash_command_with_three_files_denied(self):
        self.assertDenied(self.run_hook('Bash', "sed -i '' 's/a/b/' a.py b.py c.py"))

    def test_tests_and_uncounted_paths_allowed(self):
        self.edit('a.py', 'b.py')
        self.assertEqual(self.edit('tests/test_a.py', 'src/test/java/A.java', 'x.test.ts', 'run.log', 'data.json'), [None] * 5)
        for path in ('notes/메모.md', '.claude/projects/-x/memory/a.md', 'tmp/a.py'):
            self.assertIsNone(self.run_hook('Write', os.path.join(self.home, path)))
        for name in ('Developer/notes', 'Developer/HANDOFF'):
            self.assertIsNone(self.run_hook('Write', self.make_repo(name) + '/a.md'))

    def test_new_message_and_other_session_start_over(self):
        self.edit('a.py', 'b.py')
        self.assertEqual(self.edit('c.py', prompt='p2'), [None])
        self.assertEqual(self.edit('c.py', session='s2'), [None])
        self.assertDenied(self.edit('c.py')[0])

    def test_subagent_never_denied_and_opens_only_its_repo(self):
        other = self.make_repo('work/other')
        self.assertEqual(self.edit('a.py', 'b.py', 'c.py', 'd.py', agent='x'), [None] * 4)
        self.assertEqual(self.edit('a.py', 'b.py', 'c.py', 'd.py'), [None] * 4)
        self.assertDenied(self.edit('a.py', 'b.py', 'c.py', cwd=other)[2])

    def test_old_delegation_does_not_open_repo(self):
        os.makedirs(self.state)
        with open(os.path.join(self.state, 'direct-edit-s1.jsonl'), 'w') as f:
            f.write(json.dumps([time.time() - 4 * 3600, 'agent', self.repo]) + '\n')
        self.assertDenied(self.edit('a.py', 'b.py', 'c.py')[2])

    def test_harness_start_opens_session(self):
        self.assertIsNone(self.run_hook('Bash', 'python3 harness.py start --input x.json'))
        self.assertEqual(self.edit('a.py', 'b.py', 'c.py'), [None] * 3)

    def test_merge_in_progress_allowed_also_in_worktree(self):
        self.edit('a.py', 'b.py')
        open(self.repo + '/.git/MERGE_HEAD', 'w').close()
        self.assertIsNone(self.edit('c.py')[0])
        tree = os.path.join(self.home, 'work/tree')
        os.makedirs(tree)
        with open(tree + '/.git', 'w') as f:
            f.write('gitdir: %s/.git\n' % self.repo)
        self.assertIsNone(self.edit('c.py', cwd=tree)[0])
        os.remove(self.repo + '/.git/MERGE_HEAD')
        self.assertDenied(self.edit('c.py', cwd=tree)[0])

    def test_command_resolving_conflict_markers_allowed(self):
        self.edit('a.py', 'b.py')
        self.assertIsNone(self.run_hook('Bash', "sed -i '' '/^<<<<<<< HEAD/d' c.py"))

    def test_copying_finished_files_allowed(self):
        self.edit('a.py', 'b.py')
        for command in ('cp /x/c.py c.py', 'cat /x/c.py > c.py', 'git show dev:c.py > c.py', 'git apply x.patch'):
            self.assertIsNone(self.run_hook('Bash', command))

    def test_unreadable_input_or_state_passes(self):
        for text in ('', 'not json', '[]', '{}', '{"tool_name":"Edit","tool_input":{},"session_id":"s1"}'):
            self.assertIsNone(self.run_raw(text))
        self.assertEqual(self.edit('a.py', 'b.py', 'c.py', prompt=None), [None] * 3)
        os.makedirs(self.state, exist_ok=True)
        log = os.path.join(self.state, 'direct-edit-s1.jsonl')
        with open(log, 'wb') as f:
            f.write(b'\xff\x00 broken\n[1]\nnull\n')
        self.assertEqual(self.edit('a.py', 'b.py'), [None, None])  # 깨진 줄만 건너뛴다
        self.assertDenied(self.edit('c.py')[0])
        os.remove(log)
        os.mkdir(log)
        self.assertEqual(self.edit('a.py', 'b.py', 'c.py'), [None] * 3)


class BashTargets(unittest.TestCase):
    CASES = [
        ("cat > a.py <<'E'\nx > y\nE\necho hi >> b.md", ['/w/a.py', '/w/b.md']),
        ("cd /r && sed -i '' -e 's/a/b/' -e 's/c/d/' f1 f2", ['/r/f1', '/r/f2']),
        ("sed -i 's/a/b/' f1; sed -n 's/a/b/p' f2", ['/w/f1']),
        ('S=/x; printf q > "$S/c d.md"; echo a > "$NOPE_X/b"', ['/x/c d.md']),
        ('tee k.md <<E\nE', ['/w/k.md']),
        ("python3 -I - <<'P' && git add q\nfrom pathlib import Path\nfor f in ['a.py','b.py']:\n  p=Path('d')/f\n  p.write_text('x')\nP",
         ['/w/d/a.py', '/w/d/b.py']),
        ("python3 - <<'P'\ndef sub(p, pairs):\n  s=open(p).read()\n  open(p,'w').write(s)\nsub('a.md',[('x','y')])\nsub('b.md',[])\nP",
         ['/w/a.md', '/w/b.md']),
        ("python3 - <<'P'\np='a'; open(p,'w')\np='b'; open(p).read()\nP", ['/w/a']),
        ("python3 -c \"open('z.py','a').write('1')\"", ['/w/z.py']),
        ("python3 - x.md <<'P'\nimport sys\nopen(sys.argv[1],'w')\nP", []),
        ("grep -n 'a > b' f 2>/dev/null | head; python3 tool.py; git diff > out.patch", []),
        ("it's broken > x", []),
    ]

    def test_cases(self):
        for command, expected in self.CASES:
            with self.subTest(command=command):
                self.assertEqual(bash_targets(command, '/w'), expected)


if __name__ == '__main__':
    unittest.main()
