"""문서 먼저 훅: 코드만 바뀐 커밋은 거절하고, 문서가 같이 있거나 먼저 있거나 이유가 있으면 통과한다."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

HOOKS = pathlib.Path(__file__).resolve().parent.parent


class DocsFirst(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = pathlib.Path(t.name).resolve() / 'repo'
        self.state = self.d.parent / 'state'
        self.env = dict(os.environ, DOCS_FIRST_STATE=str(self.state))
        self.d.mkdir()
        self.g('init', '-q', '-b', 'dev')
        self.g('config', 'user.name', 't')
        self.g('config', 'user.email', 't@example.invalid')
        self.put('docs/sa/overview.md', '구조')
        self.commit('docs')
        for i in range(6):  # 문서 커밋을 '최근' 범위 밖으로 밀어낸다
            self.put('note.txt', str(i))
            self.commit('n')

    def g(self, *a):
        return subprocess.run(['git', '-C', str(self.d), *a], check=True, capture_output=True, text=True).stdout

    def put(self, name, text):
        p = self.d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        self.g('add', name)

    def commit(self, msg):
        self.g('commit', '-q', '-m', msg)

    def hook(self, script, tool_input, session='s1'):
        r = subprocess.run([sys.executable, str(HOOKS / script)], capture_output=True, text=True, env=self.env,
                           input=json.dumps({'tool_input': tool_input, 'cwd': str(self.d), 'session_id': session}))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)['hookSpecificOutput'] if r.stdout.strip() else {}

    def try_commit(self, msg='refactor: 계산을 나눔', opt=''):
        return self.hook('guard-git.py', {'command': 'git %s commit -m "%s"' % (opt, msg)})

    def test_code_only_is_denied_and_docs_pass(self):
        self.put('app.py', 'x=1')
        r = self.try_commit()
        self.assertEqual(r.get('permissionDecision'), 'deny')
        self.assertIn('문서 먼저', r['permissionDecisionReason'])
        self.put('docs/sa/overview.md', '새 구조')
        self.assertEqual(self.try_commit(), {})

    def test_earlier_docs_commit_passes(self):
        self.g('switch', '-q', '-c', 'feat/x')
        self.put('docs/api/cli.md', '명령')
        self.commit('docs')
        for i in range(8):
            self.put('note.txt', 'b%d' % i)
            self.commit('n')
        self.put('app.py', 'x=1')
        self.assertEqual(self.try_commit(), {})

    def test_reason_passes_and_is_recorded(self):
        self.put('app.py', 'x=1')
        self.assertEqual(self.try_commit(opt='-c docs.none="없음"').get('permissionDecision'), 'deny')
        self.assertEqual(self.try_commit(opt='-c docs.none="문서에 적힌 값으로 되돌림"'), {})
        rows = [json.loads(l) for l in (self.state / 'docs-first.jsonl').read_text().splitlines()]
        self.assertEqual([r['event'] for r in rows], ['deny', 'exempt'])
        self.assertEqual(rows[-1]['reason'], '문서에 적힌 값으로 되돌림')

    def test_progress_table_is_not_a_design_doc(self):
        self.put('app.py', 'x=1')
        self.put('docs/features.md', '표')
        self.assertEqual(self.try_commit().get('permissionDecision'), 'deny')

    def test_tests_chores_and_plain_repos_pass(self):
        self.put('tests/test_a.py', 'x=1')
        self.assertEqual(self.try_commit(), {})
        self.put('app.py', 'x=1')
        self.assertEqual(self.try_commit('chore: 판 번호를 올림'), {})
        self.g('rm', '-q', '-r', 'docs')
        self.commit('x')
        self.put('app.py', 'x=2')
        self.assertEqual(self.try_commit(), {})

    def test_reminds_once_per_session_and_not_after_docs(self):
        f = {'file_path': str(self.d / 'new' / 'app.py')}
        self.assertIn('문서 먼저', self.hook('docs_first.py', f).get('additionalContext', ''))
        self.assertEqual(self.hook('docs_first.py', f), {})
        self.put('docs/sa/overview.md', '새 구조')
        self.assertEqual(self.hook('docs_first.py', f, 's2'), {})

    def test_no_reminder_when_new_docs_folder_is_untracked(self):
        # git status 는 통째로 새로 생긴 폴더를 'docs/' 한 줄로만 보여 준다
        self.g('rm', '-r', '-q', 'docs')
        self.commit('n')
        for i in range(6):  # 문서를 지운 커밋도 '최근' 범위 밖으로 밀어낸다
            self.put('note.txt', 'b%d' % i)
            self.commit('n')
        self.put('docs/erd/order.md', '새 문서')
        self.g('reset', '-q')
        self.assertEqual(self.g('status', '--porcelain').strip(), '?? docs/')
        self.assertEqual(self.hook('docs_first.py', {'file_path': str(self.d / 'app.py')}), {})

    def test_reminder_ignores_docs_and_tests(self):
        for name in ('docs/sa/overview.md', 'tests/test_a.py', 'note.txt'):
            self.assertEqual(self.hook('docs_first.py', {'file_path': str(self.d / name)}), {})


if __name__ == '__main__':
    unittest.main()
