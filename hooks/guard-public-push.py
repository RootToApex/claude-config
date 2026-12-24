#!/usr/bin/env python3
"""PreToolUse/Bash — 공개용 저장소로 push 하기 전에, 새로 올라갈 커밋에 나가면 안 되는 것이 있으면 거절한다.

보는 것: 개인 홈 경로, 이메일, 전화·주민번호, 사설 IP, 토큰, 내부 기록 번호, 비공개 낱말, 작성자 이메일,
         커밋 메시지의 모델명·세션 링크, gitleaks(설치돼 있을 때).
거절 사유에는 커밋·파일·줄과 종류만 적고, 찾은 값은 적지 않는다.
검사를 끝내지 못해도 거절한다. 터미널에서 직접 하는 push 는 이 훅을 거치지 않는다.
"""
import getpass
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile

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
    '사설 IP': re.compile(r'(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?![\d.])'),
    '토큰': re.compile(r'(?:sk-|gh[pousr]_|github_pat_|xox[abpr]-|AKIA|AIza|gsk_|ntn_|secret_)[A-Za-z0-9_-]{16,}'),
    '내부 기록 번호': re.compile(r'\b(?:DEC|TSK|KNW)-\d{3,}\b'),
}
HOME_PATH = re.compile(r'/(?:Users|home)/([A-Za-z0-9._-]+)')
AI_TRACE = re.compile(r'(?i)claude\.ai/code/session|Claude-Session|Generated with \[|Claude (?:Fable|Opus|Sonnet|Haiku)')
LIMIT = 8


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


def check_push(cwd, args):
    if any(a in ('-d', '--delete') for a in args):
        return
    pos = [a for a in args if not a.startswith('-') and not re.search(r'[<>]', a)]
    target = pos[0] if pos else 'origin'
    url = target if '/' in target else subprocess.run(['git', '-C', cwd, 'remote', 'get-url', target],
                                                      capture_output=True, text=True).stdout.strip()
    m = re.search(r'github\.com[:/]+[^/\s]+/([^/\s]+?)(?:\.git)?/?$', url)
    if not m or m.group(1).lower() not in PUBLIC_REPOS:
        return
    try:
        if '--all' in args or '--mirror' in args or '--tags' in args:
            refs = ['--all', '--tags']
        else:
            refs = [r.lstrip('+').split(':')[0] for r in pos[1:] if not r.startswith(':')] or ['HEAD']
        commits = git(cwd, 'rev-list', *refs, '--not', '--remotes').split()
        if not commits:
            return
        hits = sorted(set(scan(cwd, commits) + secrets(cwd, commits)))
    except Exception as exc:
        deny(f'공개용 저장소라 올리기 전 검사를 끝내야 하는데 실패했다({type(exc).__name__}: {str(exc)[:80]}). 올리지 않았다.')
    if hits:
        more = f'\n외 {len(hits) - LIMIT}건' if len(hits) > LIMIT else ''
        deny(f'공개용 저장소 {m.group(1)} 에 올리면 안 되는 것이 {len(hits)}건 있다. 올리지 않았다.\n' + '\n'.join(hits[:LIMIT]) + more +
             '\n고치는 법: 값을 지운 뒤 아직 올리지 않은 커밋을 다시 만든다. 다음 커밋에서 지우기만 하면 기록에 남는다.')


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    cmd = (data.get('tool_input') or {}).get('command') or ''
    if 'git' not in cmd or 'push' not in cmd:
        return
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location('guard_git', os.path.join(os.path.dirname(os.path.realpath(__file__)), 'guard-git.py'))
    guard_git = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard_git)
    cwd = data.get('cwd') or '.'
    for toks in guard_git.segments(cmd):
        if toks[0] == 'cd' and len(toks) > 1:
            cwd = os.path.join(cwd, os.path.expanduser(toks[1]))
        parsed = guard_git.git_sub(toks, cwd)
        if parsed and parsed[1] == 'push':
            check_push(os.path.expanduser(parsed[0]), parsed[2])


if __name__ == '__main__':
    main()
