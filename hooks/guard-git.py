#!/usr/bin/env python3
"""PreToolUse/Bash — 브랜치 이름·dev 기준, main 합치기, 커밋 메시지·내용을 검사한다.

원칙: 사용자 확인 창(ask)은 main 쪽에만 띄운다. dev 쪽 규칙 위반은 거절(deny)하고,
거절 문구에 고치는 법을 적어 에이전트가 스스로 고쳐 다시 하게 한다.

막음(deny): 브랜치 이름 위반, dev가 있는데 dev가 아닌 곳에서 새 브랜치, 커밋 메시지 위반,
            빌드 산출물·비밀 스테이징, 여러 영역에 걸친 커밋(합치기 커밋은 뺀다), 시험 없는 feat·fix 커밋
물음(ask):  main 합치기, main 대상(또는 대상 미지정) PR 만들기, 대상이 dev로 확인되지 않은 PR 합치기,
            시험 끄기
force push·main push는 guard-push.sh가 맡는다.
"""
import json
import os
import re
import shlex
import subprocess
import sys

TYPES = 'feat|fix|docs|refactor|test|chore|perf|build|ci|style'
BRANCH_RE = re.compile(rf'^(({TYPES}|release|hotfix)/[a-z0-9]+(-[a-z0-9]+)*|dev|main)$')
BAD_BRANCH_WORDS = re.compile(r'(^|[/-])(review|split|tmp|temp|wip|copy)($|-)')
MSG_RE = re.compile(rf'^({TYPES})(\([a-z0-9가-힣./-]+\))?!?: \S')
INTERNAL_ID = re.compile(r'\b(R|RV|C|A|B)\d{1,2}\b|\b(DEC|TSK|KNW)-\d+')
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
SECRET = re.compile(r'(?i)(-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(password|passwd|secret|api[_-]?key|token)\s*[:=]\s*'
                    r'(["\'][^"\'\s]{8,}["\']|[A-Za-z0-9_\-]{16,}\b)|\b(10|192\.168|172\.(1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(\.\d{1,3})?\b)')
TEST_OFF = re.compile(r'^\+(.*(@Disabled|@Ignore\b|t\.Skip\(|#\[ignore\]|\bskip\(|pytest\.mark\.skip)|'
                      r'\s*#\s*(my_test|add_test)\()', re.M)


def out(decision, reason):
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                             'permissionDecision': decision,
                                             'permissionDecisionReason': reason}}, ensure_ascii=False))
    sys.exit(0)


def git(cwd, *args):
    try:
        r = subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True, timeout=10)
        return r.stdout if r.returncode == 0 else ''
    except Exception:
        return ''


def segments(cmd):
    """&&, ||, ;, | 로 나눈 각 명령을 토큰 목록으로."""
    for part in re.split(r'&&|\|\||;|\|', cmd):
        try:
            toks = shlex.split(part)
        except ValueError:
            toks = part.split()
        if toks:
            yield toks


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


def git_sub(toks, cwd):
    """['git', '-C', d, 'commit', ...] → (실제 cwd, 하위 명령, 나머지)."""
    if not toks or toks[0] != 'git':
        return None
    i, d = 1, cwd
    while i < len(toks) and toks[i].startswith('-'):
        if toks[i] == '-C' and i + 1 < len(toks):
            d = toks[i + 1] if toks[i + 1].startswith('/') else f'{d.rstrip("/")}/{toks[i + 1]}'
            i += 2
        elif toks[i] in ('-c', '--git-dir', '--work-tree') and i + 1 < len(toks):
            i += 2
        else:
            i += 1
    if i >= len(toks):
        return None
    return d, toks[i], toks[i + 1:]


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


def current_branch(cwd):
    return git(cwd, 'rev-parse', '--abbrev-ref', 'HEAD').strip()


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
        base = start or current_branch(cwd)
        if base not in ('dev', 'origin/dev'):
            out('deny', f"새 브랜치 '{name}'를 '{base}'에서 따려 했다. 개발 브랜치는 dev에서 딴다. "
                        f"고치는 법: `git switch -c {name} origin/dev`(또는 `git switch -c {name} dev`)로 기준을 적어 다시 따거나, "
                        "`git switch dev` 로 옮긴 뒤 다시 딴다.")


def check_commit(cwd, args, full_cmd):
    if re.search(r'\bgit(\s+-[cC]\s+\S+)*\s+add\b', full_cmd):
        out('deny', 'git add 와 git commit 은 따로 실행한다(스테이징된 파일을 검사해야 한다).')
    if '--amend' in args and not any(a in ('-m', '--message') or a.startswith('--message=') for a in args):
        return
    if any(a in ('-F', '--file') or a.startswith('--file=') for a in args) or '<<' in full_cmd:
        out('deny', '커밋 메시지는 -m "type(범위): 한 줄" 하나로만 쓴다(-F·heredoc 금지).')
    msgs = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ('-m', '--message')]
    msgs += [a.split('=', 1)[1] for a in args if a.startswith('--message=')]
    if not msgs:
        out('deny', 'git commit -m "type(범위): 한 줄 한국어" 형태로만 커밋한다.')
    if len(msgs) == 2 and msgs[1] == SIGNATURE and may_sign(cwd):
        msgs = msgs[:1]
    if len(msgs) > 1:
        out('deny', '-m 은 하나만 쓴다(제목 한 줄, 본문 없음).')
    msg = msgs[0]
    if '\n' in msg or '\\n' in msg:
        out('deny', '커밋 메시지는 한 줄이다.')
    team = is_team_repo(cwd)  # 팀 저장소는 형식·관례(메시지 형식·한국어·등/+·시험 누락·여러 영역)를 건너뛴다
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

    staged = [f for f in git(cwd, 'diff', '--cached', '--name-only').splitlines() if f]
    arts = [f for f in staged if ARTIFACT.search(f) and not bin_script(cwd, f)]
    if arts:
        out('deny', '빌드 산출물이 스테이징돼 있다: ' + ', '.join(arts[:5]) + '. 빼고 .gitignore 에 넣는다.')
    diff = git(cwd, 'diff', '--cached', '-U0')
    added = '\n'.join(l for l in diff.splitlines() if l.startswith('+') and not l.startswith('+++'))
    m = SECRET.search(added)
    if m:
        out('deny', f"스테이징된 변경에 비밀·내부 IP로 보이는 값이 있다({m.group(0)[:12]}…). 빼거나 가린 뒤 커밋한다.")
    # 시험 끄기는 소스·빌드 파일에서만 본다. json·md 같은 데이터·문서 안의 "@Disabled 로 덮지 마라" 같은 글은 시험을 끄지 않는다.
    code_files = [f for f in staged if SRC.search(f) or re.search(r'(^|/)CMakeLists\.txt$|\.cmake$', f)]
    code_diff = git(cwd, 'diff', '--cached', '-U0', '--', *code_files) if code_files else ''
    if TEST_OFF.search(code_diff):
        out('ask', '이 커밋이 시험을 끄거나 건너뛴다(@Disabled, t.Skip, #[ignore], add_test 주석 등). 이유를 사용자에게 말하고 승인받는다.')
    areas = sorted({f.split('/', 1)[0] for f in staged if '/' in f and f.split('/', 1)[0] not in ('docs', 'tests')})
    # 합치기 커밋(MERGE_HEAD 있음)은 원래 여러 영역을 담으므로 영역 검사를 건너뛴다. rev-parse 는 worktree 에서도 맞는 MERGE_HEAD 를 본다.
    merging = bool(git(cwd, 'rev-parse', '-q', '--verify', 'MERGE_HEAD').strip())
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


SWITCHED = {}


def check_merge_to_main(cwd, sub, args):
    if sub == 'merge' and SWITCHED.get(cwd, current_branch(cwd)) == 'main':
        out('ask', 'main 에 합치려 한다. main 은 배포용이다. 사용자가 직접 지시한 배포인가요?')


def check_gh(toks, cwd=None):
    if toks[:3] == ['gh', 'pr', 'merge'] or toks[:3] == ['gh', 'pr', 'create']:
        base = None
        for i, t in enumerate(toks):
            if t in ('--base', '-B') and i + 1 < len(toks):
                base = toks[i + 1]
            elif t.startswith('--base='):
                base = t.split('=', 1)[1]
        if toks[2] == 'create' and base in (None, 'main'):
            out('ask', 'PR 대상이 main(또는 미지정)이다. 개발 PR은 --base dev. main 대상이면 사용자가 직접 지시한 배포인가요?')
        if toks[2] == 'merge':
            # 대상 가지를 GitHub 에서 확인한다. dev 로 합치는 PR 은 묻지 않는다(개발은 dev, 배포는 main).
            # 조회는 명령의 `cd` 대상 폴더에서 한다 — 세션 폴더가 저장소가 아니면 조회가 실패해 늘 묻던 결함
            if pr_base(cwd, toks) == 'dev':
                return
            ask_pr_merge()


def ask_pr_merge():
    out('ask', 'PR 을 합치려 한다. 대상이 main 이면 사용자가 직접 지시한 배포여야 한다. 진행할까요?')


def pr_base(cwd, toks):
    """gh pr merge 대상 PR 의 base 가지. 번호·저장소를 못 읽거나 조회가 실패하면 None(묻는 쪽으로)."""
    repo, num = None, None
    rest = toks[3:]
    i = 0
    while i < len(rest):
        t = rest[i]
        if t in ('--repo', '-R') and i + 1 < len(rest):
            repo = rest[i + 1]
            i += 2
            continue
        if t.startswith('--repo='):
            repo = t.split('=', 1)[1]
        elif re.fullmatch(r'#?\d+', t) and num is None:
            num = t.lstrip('#')
        i += 1
    return lookup_pr_base(cwd, repo, num)


def lookup_pr_base(cwd, repo, num):
    if not num or (not cwd and not repo):
        return None
    cmd = ['gh', 'pr', 'view', num, '--json', 'baseRefName', '-q', '.baseRefName']
    if repo:
        cmd += ['--repo', repo]
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=15)
    except Exception:
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    cmd = (data.get('tool_input') or {}).get('command') or ''
    cwd = data.get('cwd') or '.'
    if 'git' not in cmd and 'gh' not in cmd:
        return
    commands, fallback_commands, possible_merges = None, (), 0
    if 'gh' in cmd:
        sys.dont_write_bytecode = True
        try:
            from shell_commands import MERGE_TEXT, Uncertain, gh_action, merge_target, shell_commands
        except ImportError:
            pass
        else:
            try:
                commands = shell_commands(cmd, cwd)
            except Uncertain as exc:
                fallback_commands = exc.commands
                if exc.reinterprets:
                    possible_merges = len(MERGE_TEXT.findall(cmd))

    m = re.search(r'(?:^|[;&|]\s*)cd\s+([^\s;&|]+)', cmd)
    if m:
        d = m.group(1).strip('"\'').replace('~', str(__import__('pathlib').Path.home()), 1)
        cwd = d if d.startswith('/') else f'{cwd.rstrip("/")}/{d}'
    for toks in segments(cmd):
        if toks[0] == 'gh':
            if toks[:3] != ['gh', 'pr', 'merge']:
                check_gh(toks, cwd)
            elif commands is None:
                check_gh(toks, cwd)
                possible_merges -= 1
            continue
        g = git_sub(toks, cwd)
        if not g:
            continue
        d, sub, args = g
        if sub in ('checkout', 'switch'):
            flags = ('-b', '-B', '-c', '-C', '--create')
            plain = [a for a in args if not a.startswith('-')]
            if plain and not any(a in flags for a in args):
                SWITCHED[d] = plain[0]  # 같은 명령 안에서 브랜치를 바꾼 뒤의 merge 를 잡는다
            for i, a in enumerate(args):
                if a in flags and i + 1 < len(args):
                    rest = [x for x in args[i + 2:] if not x.startswith('-')]
                    check_new_branch(d, args[i + 1], rest[0] if rest else None)
        elif sub == 'branch':
            pos = [a for a in args if not a.startswith('-')]
            if pos and not any(a in ('-d', '-D', '--delete', '-m', '-M', '--list', '-a', '-r') for a in args):
                check_new_branch(d, pos[0], pos[1] if len(pos) > 1 else None)
        elif sub == 'push':
            if any(a in ('-d', '--delete') for a in args):
                continue
            pos = [a for a in args if not a.startswith('-') and not re.search(r'[<>]', a)]
            for ref in pos[1:]:
                if is_team_repo(d):
                    break
                name = ref.split(':')[-1].removeprefix('refs/heads/').lstrip('+')
                if name and name != 'HEAD':
                    check_branch_name(name)
        elif sub == 'commit':
            check_commit(d, args, cmd)
        elif sub == 'merge':
            check_merge_to_main(d, sub, args)

    if possible_merges > 0:
        ask_pr_merge()
    # Keep confirmation for a parsed PR merge when other text requires the legacy check too.
    for command in fallback_commands if commands is None else commands:
        if gh_action(command) == ('pr', 'merge'):
            num, repo = merge_target(command.words[3:])
            if lookup_pr_base(None if repo else command.cwd, repo, num) != 'dev':
                ask_pr_merge()


if __name__ == '__main__':
    main()
