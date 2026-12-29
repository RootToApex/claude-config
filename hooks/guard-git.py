#!/usr/bin/env python3
"""PreToolUse/Bash — 브랜치 이름·dev 기준, main 합치기, 커밋 메시지·내용을 검사한다.

원칙: 사용자 확인 창(ask)은 main 쪽에만 띄운다. dev 쪽 규칙 위반은 거절(deny)하고,
거절 문구에 고치는 법을 적어 에이전트가 스스로 고쳐 다시 하게 한다.

막음(deny): 브랜치 이름 위반, dev가 있는데 dev가 아닌 곳에서 새 브랜치, 커밋 메시지 위반,
            빌드 산출물·비밀 스테이징, 여러 영역에 걸친 커밋(합치기 커밋은 뺀다), 시험 없는 feat·fix 커밋,
            스테이징하지 않은 내용을 함께 넣는 커밋(-a·경로 지정), 폴더나 내용을 읽지 못한 커밋
물음(ask):  main 합치기, main 대상(또는 대상 미지정) PR 만들기, 대상이 dev로 확인되지 않은 PR 합치기(gh api 포함),
            main 에서 바로 하는 커밋의 시험 끄기
알림:       다른 가지의 시험 끄기는 막거나 묻지 않고, 보고에 적으라고 에이전트에게 알린다.
            합치기 커밋에서 상대 가지에 이미 있던 줄은 알리지 않는다(main 은 그대로 묻는다).
force push·main push는 guard-push.sh가 맡는다.
명령은 shell_commands.py 가 읽는다. 따로 저장한 스크립트와 다른 언어에 넘긴 글 안의 커밋은 보지 못한다.
예외로 끝나면 명령이 그대로 통과되므로, 커밋·병합·push·가지 만들기·PR 만들기가 보이는 명령은 예외가 나도 거절한다.
"""
import json
import os
import re
import shlex
import subprocess
import sys
import time

sys.dont_write_bytecode = True
UNREADY = None
try:
    from docs_first import commit_problem
    from secret_patterns import secret_kind
    from shell_commands import (MERGE_TEXT, Branches, Uncertain, all_commands, branch_args, gh_action, git_call, pr_merge,
                                push_args, shell_commands)
except Exception as exc:  # 여기서 끝나면 모든 명령이 검사 없이 통과된다. main() 에서 다룬다
    UNREADY = exc

TYPES = 'feat|fix|docs|refactor|test|chore|perf|build|ci|style'
BRANCH_RE = re.compile(rf'^(({TYPES}|release|hotfix)/[a-z0-9]+(-[a-z0-9]+)*|dev|main)$')
BAD_BRANCH_WORDS = re.compile(r'(^|[/-])(review|split|tmp|temp|wip|copy)($|-)')
MSG_RE = re.compile(rf'^({TYPES})(\([a-z0-9가-힣./-]+\))?!?: \S')
# 실제 쓰는 모양(R01, C3, B12). A4 와 종이 크기·R2 저장소는 검토 번호가 아니다.
INTERNAL_ID = re.compile(r'\b(?!A4\b)(R|RV|C|A|B)\d{1,2}\b(?!\s*(용지|크기|사이즈|종이|인쇄|버킷|저장소))|\b(DEC|TSK|KNW)-\d+')
AI_NAME = re.compile(r'(?i)\b(claude|anthropic|codex|gpt|copilot|chatgpt)\b|Co-Authored-By|Generated with')
# 이 저장소들만 두 번째 -m 으로 아래 서명 한 줄을 허용한다. 모델명·세션 링크는 어디서나 막는다.
SIGNATURE = 'Co-Authored-By: Claude <noreply@anthropic.com>'
SIGNED_REPOS = {'brain', 'codex-harness', 'claude-config', 'dev-tools',
                'skill-loop', 'jarvis-calendar', 'voice-variants', 'colima-ondemand'}
ARTIFACT = re.compile(r'(^|/)(build|target|bin|obj|out|dist|node_modules|__pycache__|\.gradle)/|'
                      r'\.(class|jar|o|obj|a|lib|exe|dll|so|dylib|pyc|pdb)$')
SRC = re.compile(r'\.(java|kt|go|rs|c|cc|cpp|h|hpp|py|ts|tsx|js|cs|sql)$')
TEST_PATH = re.compile(r'(?i)(^|/)(tests?|__tests__)/|src/test/|_test\.(go|py)$|(?-i:Tests?)\.(java|kt|cs)$|'
                       r'\.(test|spec)\.|(^|/)test_')
TEST_OFF = re.compile(r'^\+(.*(@Disabled|@Ignore\b|t\.Skip\(|#\[ignore\]|\bskip\(|pytest\.mark\.skip)|'
                      r'\s*#\s*(my_test|add_test)\()', re.M)


def out(decision, reason):
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                             'permissionDecision': decision,
                                             'permissionDecisionReason': reason}}, ensure_ascii=False))
    sys.exit(0)


DEADLINE = time.monotonic() + 10  # 등록된 훅 제한 15초를 넘기면 판정 없이 통과되므로, 그 전에 git 조회를 모두 끝낸다


def run_git(cwd, *args):
    """(종료 코드, 출력, 오류). 읽을 수 없는 바이트는 바꿔 읽는다. 실행하지 못하거나 시간이 넘으면 예외."""
    r = subprocess.run(['git', '-C', cwd, *args], capture_output=True, env=dict(os.environ, LC_ALL='C'),
                       timeout=max(0.1, DEADLINE - time.monotonic()))
    return r.returncode, r.stdout.decode('utf-8', 'replace'), r.stderr.decode('utf-8', 'replace')


def git(cwd, *args):
    try:
        code, text, _ = run_git(cwd, *args)
        return text if code == 0 else ''
    except Exception:
        return ''


BRANCHES = UNREADY or Branches(git)  # 같은 명령에서 옮겨 간 가지


def commit_git(cwd, *args):
    """커밋 내용 검사에 꼭 필요한 조회. 실패를 '내용 없음'으로 읽지 않고 거절한다."""
    try:
        code, text, err = run_git(cwd, *args)
        why = '' if code == 0 else (err.strip().splitlines() or [f'종료 코드 {code}'])[0][:200]
    except subprocess.TimeoutExpired:
        why = '시간 초과'
    except Exception as exc:
        why = type(exc).__name__
    if why:
        out('deny', f'커밋에 들어갈 내용을 읽지 못해 검사하지 못했다(git diff: {why}). '
                    f'다시 해 보는 법: `git -C {shlex.quote(cwd)} diff --cached --stat` 이 되는지 먼저 보고, 오류를 없앤 뒤 같은 커밋을 다시 한다. '
                    '변경이 커서 시간이 넘었으면 `git restore --staged <경로>` 로 나눠 커밋한다.')
    return text


def in_repo(cwd):
    """커밋할 저장소가 있는 자리인지. 저장소가 아니거나 없는 폴더면 False. 그 밖의 실패는 뒤의 commit_git 이 거절한다."""
    try:
        code, _, err = run_git(cwd, 'rev-parse', '--git-dir')
    except Exception:
        return True
    return code == 0 or not ('not a git repository' in err or 'cannot change to' in err)


def read_commit_args(args):
    """commit 옵션의 (메시지들, -F 를 썼는지, 스테이징하지 않은 내용을 넣는 옵션이나 경로)."""
    values = ('--reuse-message', '--reedit-message', '--template', '--author', '--date', '--cleanup', '--trailer', '--fixup', '--squash')
    messages, from_file, unstaged = [], False, None
    it = iter(args)
    for a in it:
        flag, eq, value = a.partition('=')
        if a == '--':
            unstaged = unstaged or next(it, None)
            break
        if flag in ('--message', '--file'):
            value = value if eq else next(it, '')
            messages += [value] if flag == '--message' else []
            from_file |= flag == '--file'
        elif flag in ('--all', '--patch', '--interactive', '--pathspec-from-file'):
            unstaged = unstaged or a
        elif a.startswith('--'):
            if a in values:
                next(it, None)
        elif a.startswith('-') and len(a) > 1:
            for i, ch in enumerate(a[1:], 2):
                if ch in 'ap':
                    unstaged = unstaged or a
                if ch in 'mFCctSu':  # 뒤 글자는 이 옵션의 값이다
                    value = a[i:] or (next(it, '') if ch in 'mFCct' else '')
                    messages += [value] if ch == 'm' else []
                    from_file |= ch == 'F'
                    break
        else:
            unstaged = unstaged or a
    return messages, from_file, unstaged


NOTICES = []


def test_off_lines(cwd, files, *against):
    """스테이징된 변경에서 시험을 끄는 줄. against 를 주면 그 커밋과 견준다."""
    diff = commit_git(cwd, 'diff', '--cached', '-U0', *against, '--', *files) if files else ''
    return {line for line in diff.splitlines() if TEST_OFF.match(line)}


BIN_ONLY = re.compile(r'(^|/)bin/')
NON_BIN_ARTIFACT = re.compile(r'(^|/)(build|target|obj|out|dist|node_modules|__pycache__|\.gradle)/|'
                              r'\.(class|jar|o|obj|a|lib|exe|dll|so|dylib|pyc|pdb)$')


def bin_script(cwd, path):
    """bin/ 안의 사람이 쓴 스크립트(스테이징된 내용이 '#!' 로 시작)는 빌드 산출물로 보지 않는다.
    bin/ 말고 다른 산출물 폴더·확장자에 걸리면 예외 없음. 삭제된 파일·읽기 실패는 스크립트로 보지 않는다."""
    if not BIN_ONLY.search(path) or NON_BIN_ARTIFACT.search(path):
        return False
    try:
        r = subprocess.run(['git', '-C', cwd, 'show', ':' + path], capture_output=True, timeout=10)
        return r.returncode == 0 and r.stdout[:2] == b'#!'
    except Exception:
        return False


def is_team_repo(cwd):
    """원격(origin, 없으면 첫 원격)이 GitHub 이고 소유자가 RootToApex 가 아니면 팀 저장소.
    원격이 없거나 GitHub 가 아니면(ssh 별칭 등) 우리 저장소. 팀 저장소에는 형식·관례 검사를 걸지 않는다."""
    url = git(cwd, 'remote', 'get-url', 'origin').strip()
    if not url:
        remotes = git(cwd, 'remote').split()
        if remotes:
            url = git(cwd, 'remote', 'get-url', remotes[0]).strip()
    m = re.search(r'github\.com[:/]+([^/\s]+)/', url)
    return bool(m) and m.group(1).lower() != 'roottoapex'


def may_sign(cwd):
    top = git(cwd, 'rev-parse', '--show-toplevel').strip()
    if not top or is_team_repo(cwd):
        return False
    return os.path.basename(top) in SIGNED_REPOS or os.path.realpath(top) == os.path.realpath(os.path.expanduser('~/.claude'))


def has_dev(cwd):
    return bool(git(cwd, 'rev-parse', '--verify', '--quiet', 'refs/heads/dev') or
                git(cwd, 'rev-parse', '--verify', '--quiet', 'refs/remotes/origin/dev'))


def check_branch_name(name):
    if not BRANCH_RE.match(name):
        out('deny', f"브랜치 이름 '{name}' 위반. 형식: type/영문-소문자-하이픈 (type = {TYPES.replace('|', ' ')} release hotfix). "
                    "무엇을 바꾸는지 이름에 쓴다.")
    if re.search(r'\d{4}', name) or BAD_BRANCH_WORDS.search(name.split('/', 1)[-1]):
        out('deny', f"브랜치 이름 '{name}'에 날짜·작업 방식(review, split, tmp, wip 등)을 쓰지 않는다. 바꾸는 내용으로 짓는다.")


def check_new_branch(cwd, name, start):
    if not is_team_repo(cwd):
        check_branch_name(name)
    if name in ('dev', 'main'):
        return
    if has_dev(cwd):
        base = start or BRANCHES.now(cwd)[0]
        if base not in ('dev', 'origin/dev'):
            out('deny', f"새 브랜치 '{name}'를 '{base}'에서 따려 했다. 개발 브랜치는 dev에서 딴다. "
                        f"고치는 법: `git switch -c {name} origin/dev`(또는 `git switch -c {name} dev`)로 기준을 적어 다시 따거나, "
                        "`git switch dev` 로 옮긴 뒤 다시 딴다.")


def find_secrets(diff):
    """더한 줄에서 찾은 '종류: 파일' 목록. 찾은 값은 어디에도 싣지 않는다."""
    found, name, header = [], '', True
    for line in diff.split('\n'):
        if line.startswith('diff --git '):
            header = True
        elif line.startswith('@@'):
            header = False
        elif header:
            if line.startswith('+++ '):
                name = line[4:].rstrip('\t').strip('"')[2:]
        elif line.startswith('+'):
            kind = secret_kind(line[1:])
            if kind and f'{kind}: {name}' not in found:
                found.append(f'{kind}: {name}')
    return found


def check_message(cwd, msgs, from_file, team):
    """커밋 제목 검사. 통과한 제목을 돌려준다."""
    if from_file or any('<<' in m and '$(' in m for m in msgs):
        out('deny', '커밋 메시지는 -m "type(범위): 한 줄" 하나로만 쓴다(-F·heredoc 금지).')
    if not msgs:
        out('deny', 'git commit -m "type(범위): 한 줄 한국어" 형태로만 커밋한다.')
    if len(msgs) == 2 and msgs[1] == SIGNATURE and may_sign(cwd):
        msgs = msgs[:1]
    if len(msgs) > 1:
        out('deny', '-m 은 하나만 쓴다(제목 한 줄, 본문 없음).')
    msg = msgs[0]
    if '\n' in msg or '\\n' in msg:
        out('deny', '커밋 메시지는 한 줄이다.')
    if not team and not MSG_RE.match(msg):
        out('deny', f'형식: type: 한 줄 한국어 또는 type(범위): 한 줄 한국어 (type = {TYPES.replace("|", " ")}). 받은 메시지: {msg}')
    if not team and not re.search('[가-힣]', msg.split(': ', 1)[1]):
        out('deny', '커밋 메시지는 한국어로 쓴다.')
    if not team and re.search(r'(^|\s)등(\s|$)| \+ ', msg):
        out('deny', "한 커밋에 한 가지 일. '등'·' + '로 여러 일을 잇지 말고 커밋을 나눈다.")
    if INTERNAL_ID.search(msg):
        out('deny', '커밋 메시지에 내부 검토 번호(R01, DEC-, TSK- 등)를 쓰지 않는다.')
    if AI_NAME.search(msg):
        out('deny', '커밋 메시지에 AI·도구 이름이나 트레일러를 넣지 않는다.')

    return msg


def check_commit(cwd, args, config, added):
    if added:
        out('deny', 'git add 와 git commit 은 따로 실행한다(스테이징된 파일을 검사해야 한다).')
    team = is_team_repo(cwd)  # 팀 저장소는 형식·관례(메시지 형식·한국어·등/+·시험 누락·여러 영역)를 건너뛴다
    msgs, from_file, unstaged = read_commit_args(args)
    keeps_msg = '--amend' in args and not msgs and not from_file
    msg = '' if keeps_msg else check_message(cwd, msgs, from_file, team)  # 메시지를 유지하는 amend 는 내용만 검사한다

    if cwd is None:
        out('deny', '커밋할 폴더를 훅이 풀어 읽지 못해 내용을 검사할 수 없다. '
                    '고치는 법: 변수 대신 절대 경로로 `git -C /절대/경로 commit -m "…"` 을 다시 한다.')
    if not in_repo(cwd):
        return
    if unstaged:
        out('deny', f"'{unstaged}' 때문에 스테이징하지 않은 변경까지 커밋에 들어가 내용을 미리 검사할 수 없다. "
                    '고치는 법: 넣을 파일만 먼저 `git add <경로>`(추적 중인 파일 전부면 `git add -u`)로 올리고, '
                    '다른 명령으로 -a·경로 없이 `git commit -m "…"` 만 실행한다.')
    staged = [f for f in commit_git(cwd, 'diff', '--cached', '--name-only', '-z').split('\0') if f]
    arts = [f for f in staged if ARTIFACT.search(f) and not bin_script(cwd, f)]
    if arts:
        out('deny', '빌드 산출물이 스테이징돼 있다: ' + ', '.join(arts[:5]) + '. 빼고 .gitignore 에 넣는다.')
    diff = commit_git(cwd, '-c', 'core.quotepath=off', 'diff', '--cached', '-U0', '--src-prefix=a/', '--dst-prefix=b/')
    found = find_secrets(diff)
    if found:
        out('deny', '스테이징된 변경에 비밀·내부 IP로 보이는 값이 있다(' + ', '.join(found[:5]) + '). 빼거나 가린 뒤 커밋한다.')
    # 시험 끄기는 소스·빌드 파일에서만 본다. json·md 같은 데이터·문서 안의 "@Disabled 로 덮지 마라" 같은 글은 시험을 끄지 않는다.
    code_files = [f for f in staged if SRC.search(f) or re.search(r'(^|/)CMakeLists\.txt$|\.cmake$', f)]
    merging = bool(git(cwd, 'rev-parse', '-q', '--verify', 'MERGE_HEAD').strip())
    off = test_off_lines(cwd, code_files)
    if off and BRANCHES.now(cwd)[0] == 'main':
        out('ask', '이 커밋이 main 에서 시험을 끄거나 건너뛴다(@Disabled, t.Skip, #[ignore], add_test 주석 등). 이유를 사용자에게 말하고 승인받는다.')
    if off and merging:
        off &= test_off_lines(cwd, code_files, 'MERGE_HEAD')  # 양쪽 모두에 없던 줄만 이 커밋이 새로 끈 것이다
    if off:
        NOTICES.append(f'이 커밋이 시험을 끄거나 건너뛰는 줄 {len(off)}개를 더한다. 어떤 시험을 왜 껐는지 사용자에게 하는 보고에 적는다.')
    areas = sorted({f.split('/', 1)[0] for f in staged if '/' in f and f.split('/', 1)[0] not in ('docs', 'tests')})
    # 합치기 커밋(MERGE_HEAD 있음)은 원래 여러 영역을 담으므로 영역 검사를 건너뛴다. rev-parse 는 worktree 에서도 맞는 MERGE_HEAD 를 본다.
    if not team and not merging and len(areas) > 1:
        out('deny', '한 커밋이 여러 영역에 걸친다: ' + ', '.join(areas) + '. 한 커밋에 한 가지 일. '
                    '고치는 법: 이번 커밋에 넣지 않을 영역을 `git restore --staged <경로>` 로 빼고 영역별로 나눠 커밋한다.')
    mt = MSG_RE.match(msg)
    typ = mt.group(1) if mt else None
    if not team and typ in ('feat', 'fix'):
        src = [f for f in staged if SRC.search(f) and not TEST_PATH.search(f)]
        tests = [f for f in staged if TEST_PATH.search(f)]
        if src and not tests and not re.search(r'(?m)^\+.*(#\[(tokio::)?test\]|@Test\b|func Test\w*\(|def test_)', diff):
            out('deny', f'{typ} 커밋인데 시험 변경이 없다: ' + ', '.join(src[:5]) + '. 기능과 시험은 같은 커밋. '
                        '고치는 법: 이 변경의 시험을 쓰고 같은 커밋에 스테이징한다. 동작이 바뀌지 않는 변경이면 '
                        '맞는 type(refactor·chore·docs·build 등)으로 메시지를 바꿔 다시 커밋한다.')
    if not team and not merging:
        no_docs = next((c.split('=', 1)[1] for c in config if c.startswith('docs.none=')), None)
        problem = commit_problem(cwd, typ, staged, no_docs, msg)
        if problem:
            out('deny', problem)


def check_branches(cwd, sub, args):
    """checkout·switch·worktree add 가 만드는 가지를 검사하고, 옮겨 간 가지를 적어 둔다."""
    new, start, _ = branch_args(sub, args)
    if new and sub != 'worktree':
        check_new_branch(cwd, new, start)
    elif new and not re.search(r'[$`]', new) and not is_team_repo(cwd):
        check_branch_name(new)  # worktree 는 다른 작업 가지에 이어 따는 일이 잦아 이름만 본다. 변수라 모르는 이름은 통과시킨다
    if sub != 'worktree':
        BRANCHES.move(cwd, sub, args)


def check_pr_create(args):
    texts = iter([w.text for w in args])
    base = None
    for t in texts:
        flag, eq, value = t.partition('=')
        if flag in ('--base', '-B'):
            base = value if eq else next(texts, None)
        elif re.match(r'-B.', t):
            base = t[2:]
    if base in (None, 'main'):
        out('ask', 'PR 대상이 main(또는 미지정)이다. 개발 PR은 --base dev. main 대상이면 사용자가 직접 지시한 배포인가요?')


def confirm_pr_merge(base):
    """dev 로 합치는 PR 은 묻지 않는다. 그 밖에는 왜 묻는지를 문구에 적는다."""
    if base == 'dev':
        return
    if base:
        out('ask', f'PR 을 {base} 에 합치려 한다. main 은 배포용이라 사용자가 직접 지시한 배포여야 한다. 진행할까요?')
    out('ask', 'PR 을 합치려 하는데 대상 가지를 확인하지 못했다(폴더·PR 번호를 못 읽었거나 조회 실패). '
               'main 이면 사용자가 직접 지시한 배포여야 한다. 진행할까요?')


def lookup_pr_base(cwd, repo, num):
    """합칠 PR 의 대상 가지를 GitHub 에서 읽는다. 번호·저장소를 모르거나 조회가 실패하면 None(묻는 쪽으로)."""
    if not num or (not cwd and not repo):
        return None
    cmd = ['gh', 'pr', 'view', num, '--json', 'baseRefName', '-q', '.baseRefName']
    if repo:
        cmd += ['--repo', repo]
    try:
        r = subprocess.run(cmd, cwd=None if repo else cwd, capture_output=True, text=True,
                           timeout=max(0.1, DEADLINE - time.monotonic()))
    except Exception:
        return None
    return r.stdout.strip() if r.returncode == 0 else None


ADD_TEXT = re.compile(r'\bgit\b[\s\'",]+(?:-C[\s\'",]+[^\s\'",]+[\s\'",]+)?(?:add|stage)\b')


def check(cmd, cwd):
    commands, unread = all_commands(cmd, cwd)
    # find -exec 이나 다른 언어로 부르는 git add 는 글로만 보인다. 커밋보다 앞인지 알 수 없어 앞에 있다고 본다
    added = any(ADD_TEXT.search(text) for text in unread)
    for command in commands:
        call = git_call(command)
        if not call:
            action, args = gh_action(command)
            if action == ('pr', 'create'):
                check_pr_create(args)
            continue
        d, sub, args, config = call
        if sub in ('checkout', 'switch', 'worktree'):
            check_branches(d, sub, args)
        elif sub == 'branch':
            pos = [a for a in args if not a.startswith('-')]
            # 이 옵션들만 있을 때 새 가지를 만든다. 그 밖(--contains, -u, -d …)은 보거나 고치는 것이다
            if pos and all(re.match(r'(-f|--force|-q|--quiet|-t|--(no-)?track(=.*)?)$', a) for a in args if a.startswith('-')):
                check_new_branch(d, pos[0], pos[1] if len(pos) > 1 else None)
        elif sub == 'push':
            _, refs, options = push_args(args)
            if not options & {'-d', '--delete'} and not is_team_repo(d):
                for ref in refs:
                    name = ref.split(':')[-1].removeprefix('refs/heads/').lstrip('+')
                    if name and name != 'HEAD':
                        check_branch_name(name)
        elif sub in ('add', 'stage'):
            added = True
        elif sub == 'commit':
            check_commit(d, args, config, added)
        elif sub == 'merge':
            if not {'--abort', '--quit'} & set(args) and BRANCHES.now(d)[0] == 'main':
                out('ask', 'main 에 합치려 한다. main 은 배포용이다. 사용자가 직접 지시한 배포인가요?')

    # PR 병합은 확실히 읽은 명령과 폴더로만 대상을 조회한다. 아니면 읽은 데까지 조회하고, 실행될 수 있는 글이 남으면 묻는다.
    hidden = False
    try:
        commands = shell_commands(cmd, cwd)
    except Uncertain as exc:
        plain = sum(gh_action(c)[0] == ('pr', 'merge') for c in commands)
        hidden = exc.reinterprets and any(MERGE_TEXT.search(t) for t in unread) or \
            len(re.findall(('(?:^|[;&|\n])' if exc.reinterprets else '(?:^|[;&|])') + r'[ \t]*' + MERGE_TEXT.pattern, cmd)) > plain
    for command in commands:
        target = pr_merge(command)
        if target:
            confirm_pr_merge(lookup_pr_base(command.cwd, target[1], target[0]))
    if hidden:
        out('ask', '다른 프로그램에 넘기는 글 안에 PR 합치기 명령이 있다. 실제로 실행되는지와 대상 가지를 '
                   '확인하지 못했다. 진행할까요?')


# 훅이 오류로 끝나면 거절할 명령. 해석기 없이 글자로만 찾는다. 읽기만 하는 명령(git log, git branch -a, gh pr view)은 넣지 않는다.
OPTION = r'''(?:\s+(?:-[CcR]|--repo)\s+(?:"[^"]*"|'[^']*'|[^\s;&|"'])+|\s+(?!(?:-[CcR]|--repo)\s)-[^\s;&|]+)*'''
CHANGES = re.compile(
    r'\bgit\b[^\n;|&]*\bcommit\b'
    rf'|\bgit{OPTION}\s+(?:push(?![\w-])|merge(?![\w-])(?!\s+--(?:abort|quit)\b)|worktree\s+add\b'
    r'|(?:checkout|switch)\s(?:[^\n;|&]*\s)?(?:-[a-zA-Z]*[bBcC]|--(?:force-)?create\b)'
    r'|branch(?:\s+(?:-[fqt]|--force|--quiet|--track\S*|--no-track))*\s+(?!\d*[<>])[^\s\-;&|#)])'
    rf'|\bgh{OPTION}\s+pr{OPTION}\s+(?:merge|create)\b'
    r'|\bgh\b[^\n;|&]*\bapi\b[^\n]*(?:mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|mergeBranch)'
    r'|\bgh\b(?=[^\n;|&]*(?:-X\s*|--method[ =])PUT)[^\n;|&]*\bapi\b[^\n;|&]*/merge\b')


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    cmd = (data.get('tool_input') or {}).get('command') or ''
    if 'git' not in cmd and 'gh' not in cmd:
        return
    try:
        if UNREADY:
            raise UNREADY
        check(cmd, data.get('cwd') or '.')
    except Exception as exc:
        if CHANGES.search(cmd.replace('\\\n', ' ')):
            out('deny', f'git 검사 훅이 오류로 끝나 검사하지 못했다({type(exc).__name__}: {str(exc)[:120]}). hooks 폴더에 '
                        'shell_commands.py·secret_patterns.py·docs_first.py 가 있는지 보고, 있으면 명령을 단순하게 나눠 다시 한다.')
        raise
    if NOTICES:
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                                 'additionalContext': ' '.join(NOTICES)}}, ensure_ascii=False))


if __name__ == '__main__':
    main()
