"""명령을 읽는 모듈의 시험. 명령은 글로만 읽고 실행하지 않는다."""
import os
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shell_commands import (Branches, Uncertain, all_commands, branch_args, dry_run, gh_action, git_call, pr_merge,  # noqa: E402
                            push_args, push_calls, push_fields, release_fields, shell_commands)

HOME = os.path.expanduser('~')
TEXT = '실행될 수 있는 글'


def git_calls(source, cwd='/w'):
    """명령 글에서 찾은 git 의 (폴더, 하위 명령)."""
    return [call[:2] for call in map(git_call, all_commands(source, cwd)[0]) if call]


def first(source):
    return all_commands(source, '/w')[0][0]


class Table(unittest.TestCase):
    def table(self, function, cases):
        for source, want in cases:
            with self.subTest(source):
                self.assertEqual(function(source), want)


class FindsCommands(Table):
    def test_command_after_something_else(self):
        self.table(git_calls, [
            ('ls\ngit commit -m x', [('/w', 'commit')]),
            ('(git commit -m x)', [('/w', 'commit')]),
            ('{ git commit -m x; }', [('/w', 'commit')]),
            ('A=1 git commit -m x', [('/w', 'commit')]),
            ('env A=1 git commit -m x', [('/w', 'commit')]),
            ('env -u B A=1 git commit -m x', [('/w', 'commit')]),
            ('time git commit -m x', [('/w', 'commit')]),
            ('nice -n 10 git commit -m x', [('/w', 'commit')]),
            ('sudo -u me git commit -m x', [('/w', 'commit')]),
            ('/usr/bin/git commit -m x', [('/w', 'commit')]),
            ('$GIT commit -m x', [('/w', 'commit')]),
            ('git -c a.b=c commit -m x', [('/w', 'commit')]),
            ('if true; then git commit -m x; fi', [('/w', 'commit')]),
            ('f(){ git commit -m x; }; f', [('/w', 'commit')]),
            ('case a in a) git commit -m x;; esac', [('/w', 'commit')]),
            ('echo "$(git commit -m x)"', [('/w', 'commit')]),
            ('echo `git commit -m x`', [('/w', 'commit')]),
            ("bash -c 'git commit -m x'", [('/w', 'commit')]),
            ("eval 'git commit -m x'", [('/w', 'commit')]),
            ("bash <<'E'\ngit commit -m x\nE", [('/w', 'commit')]),
            ("echo 'git commit -m x' | sh", [('/w', 'commit')]),
            ('git \\\n  commit -m x', [('/w', 'commit')]),
            ('git status 2>&1 | tail -1 && git commit -m x', [('/w', 'status'), ('/w', 'commit')]),
        ])

    def test_text_is_not_a_command(self):
        self.table(git_calls, [
            ("echo 'git commit -m x'", []),
            ('grep "a; git commit -m x" f', []),
            ('ls # git commit -m x', []),
            ("cat > a.md <<'E'\ngit commit -m x\nE", []),
            ("cat > a.md <<'E'\ngit switch -c x\nE\ngit commit -m y", [('/w', 'commit')]),
            ("git log --grep 'git commit'", [('/w', 'log')]),
        ])

    def test_folder_of_each_command(self):
        self.table(git_calls, [
            ('cd /a && git add x; cd /b && git commit -m x', [('/a', 'add'), ('/b', 'commit')]),
            ('cd sub && git commit -m x', [('/w/sub', 'commit')]),
            ('(cd /a && git status); git commit -m x', [('/a', 'status'), ('/w', 'commit')]),
            ('cd ~/x && git commit -m x', [(f'{HOME}/x', 'commit')]),
            ('JAVA_HOME=/j; cd ~/x && git commit -m x', [(f'{HOME}/x', 'commit')]),
            ('S=/a; cd $S/b && git commit -m x', [('/a/b', 'commit')]),
            ('git -C /a commit -m x', [('/a', 'commit')]),
            ('git -C sub commit -m x', [('/w/sub', 'commit')]),
            ('cd "$X" && git commit -m x', [(None, 'commit')]),
            ('S=/a; S=/b; cd $S && git commit -m x', [(None, 'commit')]),
            ('for d in /a /b; do cd $d; git commit -m x; done', [(None, 'commit')]),
            ('GIT_DIR=/a/.git git commit -m x', [(None, 'commit')]),
            ('HOME=/x; cd ~/a && git commit -m x', [(None, 'commit')]),
        ])

    def test_redirection_with_ampersand(self):
        # `cd … &>파일` 의 & 를 뒤에서 실행으로 읽으면 뒤 명령의 폴더가 틀린다
        for to in ('&>/dev/null', '&> /dev/null', '&>>/tmp/l', '&>! /tmp/l', '&>| /tmp/l', '>& /tmp/l', '>&! /tmp/l', '>! /tmp/l',
                   '>>! /tmp/l', '>>| /tmp/l', '>| /tmp/l', '2>! /tmp/l', '>/dev/null 2>&1'):
            with self.subTest(to):
                self.assertEqual(git_calls(f'cd /a {to} && git commit -m x'), [('/a', 'commit')])
                merge = shell_commands(f'cd /a {to} && gh pr merge 5', '/w')[-1]
                self.assertEqual((pr_merge(merge), merge.cwd), (('5', ''), '/a'))
        self.table(git_calls, [
            ('cd /a & git commit -m x', [('/w', 'commit')]),
            ("cat &> a.sh <<'E'\ngit commit -m x\nE\nbash a.sh", [('/w', 'commit')]),
            ("cat >! a.sh <<'E'\ngit commit -m x\nE\nbash a.sh", [('/w', 'commit')]),
            ("echo 'git commit -m x' &>> a.sh; bash a.sh", [('/w', 'commit')]),
        ])

    def test_here(self):
        self.table(git_calls, [
            ('cd "$(git rev-parse --show-toplevel)" && git commit -m x', [('/w', 'rev-parse'), ('/w', 'commit')]),
            ('cd /a && git -C "$(pwd)" commit -m x', [('/a', 'commit')]),
            ('cd /a; cd "$(git rev-parse --show-toplevel)" && git commit -m x', [('/a', 'rev-parse'), ('/a', 'commit')]),
            ('cd "$X" && git -C "$(pwd)" commit -m x', [(None, 'commit')]),
            ('cd "$(git rev-parse --show-toplevel)/sub" && git commit -m x', [('/w', 'rev-parse'), (None, 'commit')]),
            ('cd "$(mktemp -d)" && git commit -m x', [(None, 'commit')]),
        ])

    def test_script_written_and_run(self):
        write = "cat > /tmp/x.sh <<'E'\n#!/bin/bash\ncd /a && git commit -m x\nE\n"
        self.table(git_calls, [
            (write + '/tmp/x.sh', [('/a', 'commit')]),
            (write + 'chmod +x /tmp/x.sh; /tmp/x.sh', [('/a', 'commit')]),
            (write + 'cd /tmp && ./x.sh', [('/a', 'commit')]),
            (write + 'bash /tmp/x.sh', [('/a', 'commit')]),
            (write + '. /tmp/x.sh', [('/a', 'commit')]),
            (write, []),
            (write + 'cat /tmp/x.sh', []),
            ("cat > x.sh <<'E' && ./x.sh\ngit commit -m x\nE", [('/w', 'commit')]),
            ("cat > x.sh <<'E'\n./x.sh; git commit -m x\nE\n./x.sh", [('/w', 'commit')]),  # 스스로를 부르는 글
            ("cat > x.py <<'E'\n#!/usr/bin/env python3\nx = 'git commit -m x'\nE\n./x.py", []),
        ])

    def test_record_tools_do_not_run_their_text(self):
        text = "add --content 'git push origin main'"
        tools = f'{HOME}/Developer/projects/brain/bin'
        for source, cwd, want in [
                (f'{tools}/rec {text}', '/w', False), (f'~/Developer/projects/brain/bin/brain-rec {text}', '/w', False),
                (f'B=~/Developer/projects/brain/bin; $B/recall {text}', '/w', False),
                (f'bin/rec {text}', os.path.dirname(tools), False), (f'./rec {text}', tools, False),
                (f'cd ~/Developer/projects/brain && bin/brain {text}', '/w', False),
                (f"{tools}/rec add --content \"$(cat <<'E'\ngit push origin main\nE\n)\"", '/w', False),
                (f'{tools}/rec x "$(git push origin main)"', '/w', True),
                (f"echo 'git push origin main' | {tools}/rec x | sh", '/w', True),
                (f'/x/projects/brain/bin/rec {text}', '/w', True), (f'./rec {text}', '/w', True), (f'rec {text}', '/w', True),
                (f'{tools}/other {text}', '/w', True), (f'{tools}/../x/rec {text}', '/w', True), (f'"$X"/rec {text}', '/w', True)]:
            with self.subTest(source=source, cwd=cwd):
                self.assertEqual(bool(push_calls(source, cwd)), want)

    def test_rg_with_glob_paths(self):
        self.table(lambda s: bool(push_calls(s, '/w')), [
            ("rg 'git push origin main' *.md", False),
            ("rg -n 'git push origin main' ~/x docs/*.md", False),
            ("rg 'git push origin main' $X", True),
            ("rg --pre 'git push origin main' *.md", True),
            ("rg 'git push origin main' -$X *.md", True),
        ])
        with self.assertRaises(Uncertain):  # 엄격한 읽기는 그대로다
            shell_commands("rg 'gh pr merge 5' *.md && gh pr merge 6", '/w')

    def test_text_that_may_run(self):
        runs = lambda source: any('git push' in text for text in all_commands(source, '/w')[1])  # noqa: E731
        self.table(runs, [
            ("ssh host 'git push'", True),
            ("python3 - <<'E'\nimport os; os.system('git push')\nE", True),
            ("cat > a.py <<'E'\nimport os; os.system('git push')\nE\npython3 a.py", True),
            ("cat > a.py <<'E'\nimport os; os.system('git push')\nE", False),
            ("python3 - <<'E'\nx = 'git push'\nE", False),
            ("python3 -c 'print(\"git push\")'", False),
            ("echo 'git push' | sort", False),
            ("echo 'git push' | unknown-tool", False),
            ("git commit -m 'git push'", False),
        ])

    def test_push_calls(self):
        self.table(lambda s: [p[:2] for p in push_calls(s, '/w')], [
            ('cd /a && git push origin x; git -C /b push', [('/a', ['origin', 'x']), ('/b', [])]),
            ('cd "$X" && git push', [('(모르는 폴더)', [])]),
            ("echo 'git push'", []),
            ("cd /a; ssh host 'git push origin x'", [('/a', ['origin', 'x'])]),
            ("python3 -c \"import os; os.system('git push origin main')\"", [('/w', ['origin', 'main'])]),
            ("echo 'git push origin x' | bash", [('/w', ['origin', 'x'])]),
        ])

    def test_push_found_only_in_code(self):
        self.table(lambda s: [p.code for p in push_calls(s, '/w')], [
            ('git push origin a', [False]),
            ("python3 -c \"import os; os.system('git push origin a')\"", [True]),
            ("ssh host 'git push origin a'", [False]),
            ("bash -c 'git push origin a'", [False]),
            ("git push origin a; python3 -c \"import os; os.system('git push origin a')\"", [False]),
            ("git push origin a; python3 -c \"import os; os.system('git push origin b')\"", [False, True]),
        ])

    def test_dry_push(self):
        def dry(source):
            command = all_commands(source, '/w')[0][-1]  # 안에 든 $(…) 의 명령이 먼저 온다
            return dry_run(command, git_call(command)[2])
        for args, want in [
                ('--dry-run', True), ('-n', True), ('origin main -n', True), ('--force -n origin main', True), ('-fn', True), ('-nf', True),
                ('-n -o x origin main', True), ('--repo x -n', True), ('--no-verify -n', True), ('-n -- origin main', True),
                ('', False), ('origin main', False), ('-n --no-dry-run', False), ('--dry-run --no-dry', False),
                ('-o -n origin main', False), ('-on origin main', False), ('-fo -n origin main', False), ('--push-option -n origin', False),
                ('--repo -n', False), ('--push-opt -n origin', False), ('origin -- -n', False), ('--dry', False),
                ('-n $X', False), ('-n "$X"', False), ('$X origin main', False), ('-n origin $(cat b)', False), ('--dry-run=1', False)]:
            with self.subTest(args):
                self.assertEqual(dry(f'git push {args}'), want)
        self.table(lambda s: [p.args for p in push_calls(s, '/w')], [
            ('git push -n origin main', []),
            ('git push -n origin main 2>&1 | head; $X', []),  # $X 때문에 명령 전체를 글로 다시 봐도 세지 않는다
            ('git push -n origin main; git push origin main', [['origin', 'main']]),
            ('X=-n; git push $X origin main', []),
            ('X=--no-dry-run; git push -n $X origin main', [['-n', '--no-dry-run', 'origin', 'main']]),
            ("ssh host 'git push -n origin main'", [['-n', 'origin', 'main']]),  # 글자로만 찾았다
        ])

    def test_strict_reading_still_stops(self):
        for source in ('(gh pr merge 5)', "bash -c 'gh pr merge 5'", 'env gh pr merge 5', 'echo $(gh pr merge 5)'):
            with self.subTest(source), self.assertRaises(Uncertain):
                shell_commands(source, '/w')


class GitArguments(Table):
    def test_branches(self):
        def read(source):
            _, sub, args, _ = git_call(first(source))
            return branch_args(sub, args)
        self.table(read, [
            ('git switch -c a dev', ('a', 'dev', 'a')),
            ('git switch --create=a', ('a', None, 'a')),
            ('git switch --create a dev', ('a', 'dev', 'a')),
            ('git switch -C a', ('a', None, 'a')),
            ('git checkout -qb a dev', ('a', 'dev', 'a')),
            ('git checkout main', (None, None, 'main')),
            ('git checkout -', (None, None, '@{-1}')),
            ('git checkout -- file', (None, None, None)),
            ('git checkout dev -- file', (None, None, None)),
            ('git worktree add -b a ../a dev', ('a', 'dev', None)),
            ('git worktree add ../a -b a dev', ('a', 'dev', None)),
            ('git worktree add ../a dev', (None, None, None)),
            ('git worktree list', (None, None, None)),
        ])

    def test_push(self):
        self.table(lambda s: push_args(git_call(first(s))[2]), [
            ('git push', ('', [], set())),
            ('git push origin a b:c', ('origin', ['a', 'b:c'], set())),
            ('git push -u origin a', ('origin', ['a'], {'-u'})),
            ('git push -o x:y origin a', ('origin', ['a'], {'-o'})),
            ('git push --repo=up --all', ('up', [], {'--repo', '--all'})),
        ])


class MovedBranch(Table):
    """같은 명령에서 가지를 옮긴 뒤의 push. main·dev·fix/a 가 있고 지금은 now 인 저장소를 흉내 낸다."""
    def at(self, source, now='dev'):
        refs = {'refs/heads/main', 'refs/heads/dev', 'refs/heads/fix/a', 'refs/remotes/origin/far', 'abc123^{commit}', 'dev^{commit}'}

        def git(folder, *args):
            if args == ('rev-parse', '--show-toplevel'):
                return '/w\n' if folder and folder.startswith('/w') else ''
            if args[:2] == ('rev-parse', '--abbrev-ref'):
                return {'HEAD': now, '@{-1}': 'main'}[args[2]] + '\n' if folder else ''
            return 'x' if folder and args[-1] in refs else ''
        branches, got = Branches(git), []
        for command in all_commands(source, '/w')[0]:
            folder, sub, args, _ = git_call(command) or (None, '', [], [])
            if sub in ('checkout', 'switch'):
                branches.move(folder, sub, args, command.chain)
            elif sub == 'push':
                got.append(branches.at_push(folder, command.chain))
        return got[-1]

    def test_moved(self):
        self.table(self.at, [
            ('git push', ('', 'HEAD')),
            ('git checkout main && git push', ('main', 'refs/heads/main')),
            ('git switch main && git pull && git push origin HEAD', ('main', 'refs/heads/main')),
            ('git checkout main; git push', ('main', 'refs/heads/main')),
            ('git checkout main && git reset --hard dev && git push', ('main', 'refs/heads/main')),
            ('git checkout main && cd sub && git push', ('main', 'refs/heads/main')),
            ('git checkout - && git push', ('main', 'refs/heads/main')),
            ('git checkout -t origin/main && git push', ('main', 'refs/heads/main')),
            ('git checkout main && git switch dev && git push', ('dev', 'refs/heads/dev')),
            ('git checkout main; git switch dev; git push', ('main', 'refs/heads/main')),  # 뒤 옮기기가 실패하면 main 이다
            ('git switch far && git push', ('far', 'refs/remotes/origin/far')),
            ('git switch -c fix/b dev && git push', ('fix/b', 'dev')),
            ('git switch -c fix/b && git push', ('fix/b', 'HEAD')),
            ('git checkout abc123 && git push origin HEAD', ('HEAD', 'abc123')),
            ('git checkout main -- a.txt && git push', ('', 'HEAD')),
            ('git checkout a.txt && git push', ('', 'HEAD')),
            ('git checkout HEAD && git push', ('', 'HEAD')),
            ('git switch "$B" && git push', ('', 'HEAD')),
        ])

    def test_moved_from_main(self):
        self.table(lambda s: self.at(s, 'main')[0], [
            ('git checkout dev && git push', 'dev'),
            ('git switch -c fix/b dev && git push -u origin HEAD', 'fix/b'),
            ('git checkout dev && git pull && git push 2>&1 | tail -1', 'dev'),
            ('git checkout dev; git push', 'main'),  # 옮기기가 실패해도 push 는 돈다
            ('git checkout dev || true; git push', 'main'),
            ('git checkout dev 2>&1 | tail -1 && git push', 'main'),
            ('git checkout a.txt && git push', ''),
        ])
        self.assertEqual(self.at('cd "$X" && git switch dev && git push'), ('', 'HEAD'))  # 어느 저장소인지 모른다

    def test_fields(self):
        self.table(lambda s: push_fields(s, '/w'), [
            ('ls', ['']),
            ('git push origin a', ['/w', '', 'HEAD', '0', '2', 'origin', 'a', '']),
            ("python3 -c \"import os; os.system('git push')\"", ['/w', '', 'HEAD', '1', '0', '']),
        ])


class GhArguments(Table):
    def test_options_before_the_action(self):
        self.table(lambda s: gh_action(first(s))[0], [
            ('gh pr merge 5', ('pr', 'merge')),
            ('gh pr -R o/r merge 5', ('pr', 'merge')),
            ('gh --repo=o/r pr merge 5', ('pr', 'merge')),
            ('gh workflow run -R o/r cd.yml', ('workflow', 'run')),
            ('gh api -X PUT repos/o/r/pulls/5/merge', ('api',)),
            ('ls', ()),
        ])

    def test_pr_merge(self):
        self.table(lambda s: pr_merge(first(s)), [
            ('gh pr merge 5', ('5', '')),
            ('gh pr -R o/r merge 5', ('5', 'o/r')),
            ('gh pr merge 5 -Ro/r', ('5', 'o/r')),
            ('gh pr merge', ('', '')),
            ('gh pr view 5', None),
            ('gh api -X PUT repos/o/r/pulls/5/merge', ('5', 'o/r')),
            ('gh api --method=PUT /repos/o/r/pulls/5/merge -f merge_method=squash', ('5', 'o/r')),
            ('gh api -XPUT https://api.github.com/repos/o/r/pulls/5/merge', ('5', 'o/r')),
            ('gh api -X PUT "repos/{owner}/{repo}/pulls/5/merge"', ('5', '')),
            ('gh api -X PUT "repos/o/r/pulls/$N/merge"', ('', '')),
            ('gh api repos/o/r/pulls/5/merge', None),  # 합쳐졌는지 묻는 조회
            ('gh api -X PUT repos/o/r/pulls/5/update-branch', None),
            ("gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'", ('', '')),
            ("gh api graphql -f query='{ viewer { login } }'", None),
        ])


class ReleaseFields(Table):
    """배포 관문이 받는 값: 읽은 방식, 재실행, CD 실행, 실행될 수 있는 글, 병합마다 번호·저장소·폴더·조건부."""
    def test_fields(self):
        def fields(source):
            got = release_fields(source, '/w')
            return got[:3] + [TEXT if 'gh ' in got[3] else got[3]] + got[4:]
        self.table(fields, [
            ('ls', ['ok', '0', '0', '']),
            ("echo 'gh workflow enable cd.yml'", ['ok', '0', '0', '']),
            ("cat > a.sh <<'E'\ngh workflow enable cd.yml\nE\nsh a.sh", ['old', '0', '1', TEXT]),
            ('gh pr merge 5', ['ok', '0', '0', TEXT, '5', '', '/w', '0']),
            ('gh pr -R o/r merge 5', ['ok', '0', '0', TEXT, '5', 'o/r', '/w', '0']),
            ('gh api -X PUT repos/o/r/pulls/5/merge', ['ok', '0', '0', TEXT, '5', 'o/r', '/w', '0']),
            ('gh run rerun 7', ['ok', '1', '0', TEXT]),
            ('gh run -R o/r rerun 7', ['ok', '1', '0', TEXT]),
            ('gh workflow run cd.yml', ['ok', '0', '1', TEXT]),
            ('gh workflow run -R o/r cd.yml', ['ok', '0', '1', TEXT]),
            ('gh workflow -R o/r run cd.yml', ['ok', '0', '1', TEXT]),
            ('gh workflow run --ref cd.yml ci.yml', ['old', '0', '0', TEXT]),  # CD 가 아니다. 글자 판정에 맡긴다
            ('(gh pr merge 5)', ['old', '0', '0', TEXT]),  # 관문의 글자 판정이 맡는다
            ('(gh pr -R o/r merge 5)', ['old', '0', '0', TEXT, '5', 'o/r', '/w', '0']),
        ])


if __name__ == '__main__':
    unittest.main()
