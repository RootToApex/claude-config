import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / 'guard-public-push.py'
URL = 'https://github.com/someone/brain.git'
ALLOWED = 'help@' + 'allowed.org'


class PublicPush(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self.dir.name, 'work')
        os.mkdir(self.repo)
        self.words = os.path.join(self.dir.name, 'words.txt')
        Path(self.words).write_text(f'비밀회사\n!{ALLOWED}\n', encoding='utf-8')
        self.git('init', '-q', '-b', 'dev')
        self.git('config', 'user.name', 't')
        self.git('config', 'user.email', 't@example.com')
        self.commit('깨끗한 줄')

    def tearDown(self):
        self.dir.cleanup()

    def git(self, *args):
        subprocess.run(['git', '-C', self.repo, *args], check=True, capture_output=True)

    def commit(self, text, message='docs: 고침', name='a.md'):
        Path(self.repo, name).write_text(text + '\n', encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '-qm', message)

    def push(self, command=None, cwd=None):
        payload = {'tool_input': {'command': command or f'git push {URL} dev:refs/heads/main'}, 'cwd': cwd or self.repo}
        r = subprocess.run(['/usr/bin/python3', str(HOOK)], input=json.dumps(payload), capture_output=True, text=True,
                           env={**os.environ, 'PUBLIC_PUSH_WORDS': self.words})
        self.assertEqual((r.returncode, r.stderr), (0, ''))
        if not r.stdout:
            return None
        out = json.loads(r.stdout)['hookSpecificOutput']
        self.assertEqual(out['permissionDecision'], 'deny')
        return out['permissionDecisionReason']

    def test_clean_push_passes(self):
        self.commit(f'경로는 $HOME/x 와 /Users/dev/x, 메일은 a@example.com, 허용한 메일은 {ALLOWED}')
        self.assertIsNone(self.push())

    def test_each_kind_is_denied_with_place_but_without_value(self):
        cases = {'개인 홈 경로': '/Users/' + 'realname/x', '이메일': 'real@' + 'gmail.com', '사설 IP': '192.168.' + '0.7',
                 '휴대전화': '010-1234-' + '5678', '토큰': 'ghp_' + 'a1B2' * 9, '내부 기록 번호': 'DEC-' + '1234', '비공개 낱말': '비밀회사'}
        for kind, value in cases.items():
            with self.subTest(kind):
                self.commit('첫 줄\n값 ' + value)
                why = self.push()
                self.assertIn(f'a.md:2 {kind}', why)
                self.assertNotIn(value, why)
                self.git('reset', '-q', '--hard', 'HEAD~1')

    def test_value_removed_in_later_commit_is_still_denied(self):
        self.commit('/Users/' + 'realname/x')
        self.commit('지움')
        self.assertIn('개인 홈 경로', self.push())

    def test_message_file_name_and_author(self):
        self.commit('x', message='docs: 비밀회사 설명')
        self.assertIn('커밋 메시지: 비공개 낱말', self.push())
        self.git('reset', '-q', '--hard', 'HEAD~1')
        self.commit('x', name='비밀회사.md')
        self.assertIn('파일 이름', self.push())
        self.git('reset', '-q', '--hard', 'HEAD~1')
        self.git('config', 'user.email', 'real@' + 'gmail.com')
        self.commit('x')
        self.assertIn('작성자: 개인 이메일', self.push())

    def test_already_pushed_commits_are_not_scanned_again(self):
        self.commit('비밀회사')
        self.git('remote', 'add', 'origin', URL)
        self.git('update-ref', 'refs/remotes/origin/dev', 'HEAD')
        self.commit('새 줄', name='b.md')
        self.assertIsNone(self.push())

    def test_commit_only_on_another_remote_is_scanned(self):
        self.commit('비밀회사')
        self.git('remote', 'add', 'private', 'https://github.com/someone/private-app.git')
        self.git('update-ref', 'refs/remotes/private/dev', 'HEAD')
        self.assertIn('비공개 낱말', self.push())

    def test_commit_and_push_in_one_command_is_denied(self):
        for joint in (' && ', '\n'):
            self.assertIn('나눠', self.push(f'git commit -qm x{joint}git push {URL} dev'))
        self.assertIsNone(self.push('git commit -qm x && git push https://github.com/someone/private-app.git dev'))

    def test_multi_line_command_is_scanned(self):
        self.commit('비밀회사')
        self.assertIn('비공개 낱말', self.push(f'cd {self.repo}\ngit push {URL} dev', cwd='/'))
        self.assertIn('비공개 낱말', self.push(f'git push \\\n  {URL} dev'))

    def test_missing_parser_is_denied(self):
        alone = os.path.join(self.dir.name, HOOK.name)
        shutil.copy(HOOK, alone)
        r = subprocess.run(['/usr/bin/python3', alone], input=json.dumps({'tool_input': {'command': 'git push'}, 'cwd': self.repo}),
                           capture_output=True, text=True)
        self.assertIn('"deny"', r.stdout)

    def test_remote_name_cd_and_other_repositories(self):
        self.commit('비밀회사')
        self.git('remote', 'add', 'origin', URL)
        self.assertIn('비공개 낱말', self.push('git push origin dev'))
        self.assertIn('비공개 낱말', self.push('git push'))
        self.assertIn('비공개 낱말', self.push(f'cd {self.repo} && git push', cwd='/'))
        self.assertIn('비공개 낱말', self.push(f'git -C {self.repo} push origin dev', cwd='/'))
        self.assertIsNone(self.push('git push https://github.com/someone/private-app.git dev'))
        self.assertIsNone(self.push('git push origin --delete old'))

    def test_push_after_something_else(self):
        self.commit('비밀회사')
        self.git('remote', 'add', 'origin', URL)
        for form in ('ls\n{}', '({})', '{{ {}; }}', 'A=1 {}', 'env A=1 {}', 'time {}', "bash -c '{}'", 'if true; then {}; fi',
                     'x=$({})', '/usr/bin/{}', 'ls | tail -1 && {}'):
            with self.subTest(form):
                self.assertIn('비공개 낱말', self.push(form.format('git push origin dev')))
        for command in ("echo 'git push origin dev'", "cat > a.md <<'E'\ngit push origin dev\nE", "git log --grep 'git push'"):
            with self.subTest(command):
                self.assertIsNone(self.push(command))

    def test_remote_chosen_by_git(self):
        self.commit('비밀회사')
        self.git('remote', 'add', 'origin', 'https://github.com/someone/private-app.git')
        self.git('remote', 'add', 'pub', URL)
        self.assertIsNone(self.push('git push'))
        for key in ('branch.dev.remote', 'remote.pushDefault', 'branch.dev.pushRemote'):
            with self.subTest(key):
                self.git('config', key, 'pub')
                self.assertIn('비공개 낱말', self.push('git push'))
                self.git('config', '--unset', key)
        self.git('config', 'branch.dev.remote', 'pub')
        self.git('config', 'branch.dev.pushRemote', 'origin')
        self.assertIsNone(self.push('git push'))

    def test_push_address_differs_from_fetch_address(self):
        self.commit('비밀회사')
        self.git('remote', 'add', 'origin', 'https://github.com/someone/private-app.git')
        self.git('update-ref', 'refs/remotes/origin/dev', 'HEAD')
        self.git('remote', 'set-url', '--push', 'origin', URL)
        self.assertIn('비공개 낱말', self.push('git push origin dev'))
        self.git('remote', 'set-url', '--push', '--add', 'origin', 'https://github.com/someone/private-app.git')
        self.assertIn('비공개 낱말', self.push('git push origin dev'))

    def test_push_that_cannot_be_read(self):
        self.git('remote', 'add', 'origin', URL)
        for command in ('git push $REMOTE dev', 'cd "$X" && git push', "ssh host 'cd brain && git push'",
                        "python3 - <<'E'\nimport os; os.system('git push origin dev')\nE"):
            with self.subTest(command):
                self.assertIn('풀어 읽지 못했', self.push(command))
        # 부르는 줄과 글이 떨어져 있어도 본다
        self.assertIn('풀어 읽지 못했', self.push("python3 - <<'E'\nimport subprocess\nc = 'git push origin dev'\nsubprocess.run(c.split())\nE"))
        # 기록 도구에 준 설명과 글을 고치는 코드는 막지 않는다
        self.assertIsNone(self.push("notes add --title 'git push 를 막는다'"))
        self.assertIsNone(self.push("python3 - <<'E'\nt = t.replace('a', 'git push origin dev')\nE"))
        self.git('remote', 'set-url', 'origin', 'https://github.com/someone/private-app.git')
        self.assertIsNone(self.push("ssh host 'cd app && git push'"))

    def test_other_branches_and_deletion(self):
        self.git('remote', 'add', 'origin', URL)
        self.git('switch', '-qc', 'feat/x')
        self.commit('비밀회사')
        self.git('switch', '-q', 'dev')
        self.assertIsNone(self.push('git push origin dev'))
        for command in ('git push --all origin', 'git push origin feat/x', 'git switch feat/x && git push origin HEAD',
                        'git push --mirror origin', "git push origin 'refs/heads/*:refs/heads/*'"):
            with self.subTest(command):
                self.assertIn('비공개 낱말', self.push(command))
        self.assertIsNone(self.push('git push origin :feat/x'))

    def test_dry_run_is_not_scanned(self):
        self.commit('비밀회사')
        self.git('remote', 'add', 'origin', URL)
        for command in ('git push --dry-run origin dev', 'git push -n', 'git commit -qm x && git push -fn origin dev', 'cd "$X" && git push -n'):
            with self.subTest(command):
                self.assertIsNone(self.push(command))
        for command in ('git push -n --no-dry-run origin dev', 'git push -o -n origin dev',
                        'git push -n origin dev; git push origin dev'):
            with self.subTest(command):
                self.assertIn('비공개 낱말', self.push(command))
        self.assertIn('올리지 않았다', self.push('git push -n $X origin dev'))  # $X 가 --no-dry-run 일 수 있다

    def test_folder_that_can_be_read(self):
        self.commit('비밀회사')
        self.git('remote', 'add', 'origin', URL)
        script = f"cat > /tmp/x.sh <<'E'\ncd {self.repo} && git push origin dev\nE\nchmod +x /tmp/x.sh; /tmp/x.sh"
        for command in (f'cd {self.repo} &>/dev/null && git push origin dev', f'cd {self.repo} &>>/tmp/l && git push origin dev', script):
            with self.subTest(command):
                self.assertIn('비공개 낱말', self.push(command, cwd='/'))
        for command in ('cd "$(git rev-parse --show-toplevel)" && git push origin dev', 'git -C "$(pwd)" push origin dev'):
            with self.subTest(command):
                self.assertIn('비공개 낱말', self.push(command))
                self.git('remote', 'set-url', 'origin', 'https://github.com/someone/private-app.git')
                self.assertIsNone(self.push(command))
                self.git('remote', 'set-url', 'origin', URL)

    def test_moved_branch(self):
        self.git('remote', 'add', 'origin', URL)
        self.git('branch', 'feat/clean')
        self.commit('비밀회사')
        self.assertIsNone(self.push('git checkout feat/clean && git push origin HEAD'))
        self.assertIsNone(self.push('git switch -c feat/y feat/clean && git push -u origin HEAD'))
        self.assertIn('비공개 낱말', self.push('git switch -c feat/y && git push -u origin HEAD'))
        self.assertIn('비공개 낱말', self.push('git checkout a.md && git push'))

    def test_failed_check_is_denied(self):
        self.assertIn('실패', self.push(f'git push {URL} no-such-branch'))


if __name__ == '__main__':
    unittest.main()
