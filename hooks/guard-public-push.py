#!/usr/bin/env python3
"""PreToolUse/Bash — 공개용 저장소로 push 하기 전에, 새로 올라갈 커밋에 나가면 안 되는 것이 있으면 거절한다.

보는 것: 개인 홈 경로, 이메일, 전화·주민번호, 사설 IP, 토큰, 내부 기록 번호, 비공개 낱말, 작성자 이메일,
         커밋 메시지의 모델명·세션 링크, gitleaks(설치돼 있을 때).
거절 사유에는 커밋·파일·줄과 종류만 적고, 찾은 값은 적지 않는다.
검사를 끝내지 못해도, 한 명령 안에서 커밋을 만들고 바로 push 해도 거절한다(훅은 명령보다 먼저 돌아 새 커밋을 못 본다).
명령은 shell_commands.py 가 읽는다. push 가 보이는데 폴더·원격을 풀지 못하거나 다른 언어·원격 셸에 넘긴 글이면,
공개 저장소일 수 있을 때 거절한다.
보지 못하는 것: 터미널에서 직접 하는 push, 따로 저장한 스크립트·git 별칭·다른 프로그램(gh repo create --push 등) 안의 push.
"""
import getpass
import json
import os
import re
import signal
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
UNREADY = None
try:
    from secret_patterns import PRIVATE_IP, TOKEN
    from shell_commands import Branches, all_commands, dry_run, git_call, push_args
except Exception as exc:  # 여기서 끝나면 push 가 검사 없이 통과된다. main() 에서 거절한다
    UNREADY, PRIVATE_IP, TOKEN = exc, None, None

PUBLIC_REPOS = {'brain', 'codex-harness', 'claude-config', 'dev-tools'}
# 한 줄에 하나. 저장소에 올리지 않는 비공개 낱말이고, '!' 로 시작하면 허용할 값이다.
WORDS = os.environ.get('PUBLIC_PUSH_WORDS') or os.path.expanduser('~/.config/public-push/words.txt')
SAFE_HOMES = {'dev', 'me', 'you', 'user', 'name', 'shared', 'example', 'runner'}
SAFE_MAIL = re.compile(r'@(?:[\w-]+\.)*(?:example\.(?:com|org|net|invalid)|invalid|localhost|test|users\.noreply\.github\.com)$'
                       r'|^git@github\.com$|^noreply@anthropic\.com$', re.I)
PATTERNS = {
    '이메일': re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}'),
    '휴대전화': re.compile(r'(?<!\d)01[016789][- ]?\d{3,4}[- ]?\d{4}(?!\d)'),
    '주민번호': re.compile(r'(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])-[1-4]\d{6}(?!\d)'),
    '사설 IP': PRIVATE_IP,
    '토큰': TOKEN,
    '내부 기록 번호': re.compile(r'\b(?:DEC|TSK|KNW)-\d{3,}\b'),
}
HOME_PATH = re.compile(r'/(?:Users|home)/([A-Za-z0-9._-]+)')
AI_TRACE = re.compile(r'(?i)claude\.ai/code/session|Claude-Session|Generated with \[|Claude (?:Fable|Opus|Sonnet|Haiku)')
LIMIT = 8
SECONDS = 100  # settings.json 의 훅 제한 시간(120초)보다 짧게
PUSH_TEXT = re.compile(r'\bgit\b[^\n;|&]*?\bpush\b')
PUBLIC_NAME = re.compile(rf'(?<![\w-])(?:{"|".join(sorted(PUBLIC_REPOS))})(?![\w-])', re.I)
MAKES_COMMITS = {'commit', 'merge', 'cherry-pick', 'rebase', 'revert', 'am', 'pull'}


def deny(reason):
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                             'permissionDecisionReason': reason}}, ensure_ascii=False))
    sys.exit(0)


def git(cwd, *args):
    r = subprocess.run(['git', '-C', cwd, '-c', 'core.quotepath=0', *args], capture_output=True, text=True, errors='replace')
    if r.returncode:
        raise RuntimeError(f'git {args[0]} 실패')
    return r.stdout


def words():
    """(막을 낱말, 허용할 값). 이 컴퓨터의 계정 이름은 적지 않아도 막는다."""
    banned, allowed = {getpass.getuser()}, set()
    if os.path.exists(WORDS):
        for line in open(WORDS, encoding='utf-8'):
            line = line.strip()
            if line.startswith('!'):
                allowed.add(line[1:])
            elif line and not line.startswith('#'):
                banned.add(line)
    return [re.compile(rf'(?<![A-Za-z0-9]){re.escape(w)}(?![A-Za-z0-9])', re.I) for w in banned], allowed


def kinds(text, banned, allowed):
    found = {k for k, p in PATTERNS.items() for v in p.findall(text)
             if v not in allowed and not (k == '이메일' and SAFE_MAIL.search(v))}
    if any(m.lower() not in SAFE_HOMES and m not in allowed for m in HOME_PATH.findall(text)):
        found.add('개인 홈 경로')
    if any(p.search(text) for p in banned):
        found.add('비공개 낱말')
    return found


def scan(cwd, commits):
    banned, allowed = words()
    hits = []
    for sha in commits:
        short = sha[:7]
        mails, message = git(cwd, 'show', '-s', '--format=%ae %ce%x00%B', sha).split('\0', 1)
        if any(not SAFE_MAIL.search(m) and m not in allowed and not m.endswith('@localhost') for m in mails.split()):
            hits.append(f'{short} 작성자: 개인 이메일')
        found = kinds(message, banned, allowed) | ({'모델명·세션 링크'} if AI_TRACE.search(message) else set())
        hits += [f'{short} 커밋 메시지: {k}' for k in sorted(found)]
        path, number = '', 0
        for line in git(cwd, 'show', '-m', '--first-parent', '--format=', '--unified=0', '--no-color', '--no-ext-diff', sha).splitlines():
            if line.startswith('diff --git '):
                path, number = line.rsplit(' b/', 1)[-1], 0
                hits += [f'{short} 파일 이름 {path}: {k}' for k in sorted(kinds(path, banned, allowed))]
            elif line.startswith('@@'):
                number = int(re.search(r'\+(\d+)', line).group(1))
            elif line.startswith('+') and number:
                hits += [f'{short} {path}:{number} {k}' for k in sorted(kinds(line[1:], banned, allowed))]
                number += 1
    return hits


def secrets(cwd, commits):
    """gitleaks 가 있으면 같은 커밋을 한 번 더 본다."""
    with tempfile.TemporaryDirectory() as tmp:
        report = os.path.join(tmp, 'r.json')
        try:
            r = subprocess.run(['gitleaks', 'git', cwd, '--no-banner', '--redact', '--exit-code', '0', '--report-path', report,
                                f'--log-opts=--no-walk {" ".join(commits)}'], capture_output=True, text=True)
        except FileNotFoundError:
            return []
        if r.returncode:
            raise RuntimeError('gitleaks 실패')
        return [f"{h['Commit'][:7]} {h['File']}:{h['StartLine']} 비밀 값" for h in json.load(open(report)) or []]


def lines(cwd, *args):
    """git 조회 결과의 줄들. 실패하거나 폴더를 모르면 빈 목록."""
    if cwd is None:
        return []
    return subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True).stdout.split('\n')[:-1]


def default_remotes(cwd, branch):
    """원격을 적지 않은 push 가 갈 곳. git-config 문서의 순서를 따른다. origin 도 없으면 확정할 수 없어 모두 돌려준다."""
    for key in (f'branch.{branch}.pushRemote', 'remote.pushDefault', f'branch.{branch}.remote'):
        name = lines(cwd, 'config', '--get', key)
        if name:
            return name
    names = lines(cwd, 'remote')
    return ['origin'] if 'origin' in names else names


def push_urls(cwd, remote):
    """원격 이름이 실제로 보내는 주소들. 등록되지 않은 이름이면 주소를 바로 적은 것으로 본다."""
    return lines(cwd, 'remote', 'get-url', '--push', '--all', remote) or ([remote] if re.search(r'[/:]', remote) else [])


def public_name(url):
    m = re.search(r'(?:github\.com\b.*|[:/]roottoapex)[:/]([^/\s:]+?)(?:\.git)?/*$', url, re.I)
    return m.group(1).lower() if m and m.group(1).lower() in PUBLIC_REPOS else None


def may_be_public(cwd, cmd):
    """읽지 못한 push 가 공개 저장소로 갈 수 있는지. 명령에 이름이 있거나 폴더의 원격이 공개 저장소면 그렇다고 본다."""
    return bool(PUBLIC_NAME.search(cmd)) or any(public_name(url) for r in lines(cwd, 'remote')
                                                for url in push_urls(cwd, r))


UNREAD = ('올리지 않았다. push 가 있는데 {} 훅이 풀어 읽지 못했고 공개용 저장소일 수 있다. '
          '고치는 법: `git -C /절대/경로 push <원격> <가지>` 처럼 변수 없이 한 명령으로 다시 실행한다.')


def time_over(*_):
    raise TimeoutError(f'{SECONDS}초 안에 끝나지 않음')


def check_push(cwd, args, new_commits, branch, head, cmd):
    """branch·head 는 push 할 때 있을 가지와, 그 커밋을 지금 가리키는 이름이다(같은 명령에서 옮겨 갈 수 있다)."""
    remote, refs, options = push_args(args)
    if options & {'-d', '--delete'}:
        return
    remotes = [remote] if remote else default_remotes(cwd, branch)
    urls = [url for r in remotes for url in push_urls(cwd, r)]
    if not urls or any(re.search(r'[$`]', url) for url in urls):
        if cwd is None or may_be_public(cwd, cmd):
            deny(UNREAD.format('폴더나 원격을'))
        return
    name = next((n for n in map(public_name, urls) if n), None)
    if not name:
        return
    if new_commits:
        deny(f'공개용 저장소 {name} 은 커밋과 push 를 한 명령에 이어 쓰면 새 커밋을 검사할 수 없다. 올리지 않았다. 두 명령으로 나눠 실행한다.')
    signal.signal(signal.SIGALRM, time_over)
    signal.alarm(SECONDS)
    try:
        # 같은 저장소에 이미 올라간 커밋만 뺀다. 다른(비공개) 원격에 있던 커밋은 여기서 처음 공개된다.
        # 받는 주소와 보내는 주소가 모두 이 저장소일 때만 원격 가지를 '이미 올라간 것'으로 믿는다.
        pushed = [f'--remotes={r}' for r in lines(cwd, 'remote') if {name} == {
            public_name(url) for way in ([], ['--push', '--all']) for url in lines(cwd, 'remote', 'get-url', *way, r)}]
        sources = [r.lstrip('+').split(':')[0] for r in refs if r != 'tag']
        if refs and not any(sources) and not {':', '+:'} & set(refs):
            return  # 원격 가지를 지우기만 한다
        # 이름을 안 적으면 설정에 따라 다른 가지까지 올라간다
        many = not refs and (lines(cwd, 'config', '--get', 'push.default') == ['matching'] or any(
            lines(cwd, 'config', '--get-all', f'remote.{r}.push') or lines(cwd, 'config', '--get', f'remote.{r}.mirror') == ['true']
            for r in remotes))
        if options & {'--all', '--branches', '--mirror', '--tags'} or many or (refs and not all(sources)) or '*' in ''.join(refs):
            refs = ['--all', '--tags']
        else:
            refs = [head if r in ('HEAD', '@') else r for r in sources] or [head]
        commits = git(cwd, 'rev-list', *refs, *(['--not', *pushed] if pushed else [])).split()
        if not commits:
            return
        hits = sorted(set(scan(cwd, commits) + secrets(cwd, commits)))
    except Exception as exc:
        deny(f'공개용 저장소라 올리기 전 검사를 끝내야 하는데 실패했다({type(exc).__name__}: {str(exc)[:80]}). 올리지 않았다.')
    if hits:
        more = f'\n외 {len(hits) - LIMIT}건' if len(hits) > LIMIT else ''
        deny(f'공개용 저장소 {name} 에 올리면 안 되는 것이 {len(hits)}건 있다. 올리지 않았다.\n' + '\n'.join(hits[:LIMIT]) + more +
             '\n고치는 법: 값을 지운 뒤 아직 올리지 않은 커밋을 다시 만든다. 다음 커밋에서 지우기만 하면 기록에 남는다.')


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    cmd = (data.get('tool_input') or {}).get('command') or ''
    if 'push' not in cmd:
        return
    try:
        if UNREADY:
            raise UNREADY
        check(cmd, data.get('cwd') or '.')
    except Exception as exc:
        if PUSH_TEXT.search(cmd):
            deny(f'올리지 않았다. push 검사 훅이 오류로 끝났다({type(exc).__name__}: {str(exc)[:120]}). '
                 'hooks 폴더에 shell_commands.py·secret_patterns.py 가 있는지 보고, 있으면 push 만 한 명령으로 다시 실행한다.')
        raise


def check(cmd, cwd):
    commands, unread = all_commands(cmd, cwd)
    new_commits, branches = False, Branches(lambda *args: '\n'.join(lines(*args)))
    for command in commands:
        call = git_call(command)
        if not call:
            continue
        d, sub, args, _ = call
        if sub == 'push':
            if not dry_run(command, args):
                check_push(d, args, new_commits, *branches.now(d), cmd)
        elif sub in ('checkout', 'switch'):
            branches.move(d, sub, args)
        elif sub in ('subtree', 'submodule', 'rebase', 'bisect') and re.search(r'\bpush\b', ' '.join(args)):
            unread.append(f'git {sub} push')
        new_commits = new_commits or sub in MAKES_COMMITS
    if any(PUSH_TEXT.search(text) for text in unread) and may_be_public(cwd, cmd):
        deny(UNREAD.format('다른 프로그램에 넘기는 글 안에 있어'))


if __name__ == '__main__':
    main()
