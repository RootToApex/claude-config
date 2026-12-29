#!/usr/bin/env python3
"""PreToolUse/Edit|Write|MultiEdit|NotebookEdit|Bash — 본 세션이 맡기지 않고 여러 파일을 직접 고치면 거절한다.

규칙은 CLAUDE.md §6: 본 세션은 원인이 확정된 기계적 수정으로 파일 한두 개만 직접 고친다. Bash 안의 파이썬으로도
파일을 고칠 수 있어 Bash 도 본다(명령이 고치는 파일은 edit_targets.py 가 찾는다).
- 세는 단위: 메시지 하나(prompt_id) 동안 고친 서로 다른 파일. 세 개째부터 거절한다.
- 세는 파일: git 저장소 안의 코드·문서·설정. 시험 파일, 임시 폴더, 메모리, 작업 메모(notes), HANDOFF 는 세지 않는다.
- 위임한 뒤 손질: 서브에이전트가 세 시간 안에 고친 저장소의 파일은 세지 않는다. Codex 하네스는 어느 저장소를 고쳤는지 보이지 않아
  작업을 보낸 뒤 세 시간 동안 통째로 세지 않는다. 가지를 합치다 난 충돌을 푸는 것도 세지 않는다.
- 서브에이전트의 호출은 입력에 agent_id 가 있다. session_id 는 본 세션과 같다. 막지 않고 고친 저장소만 적어 둔다.
- 입력이나 상태를 못 읽으면 통과시킨다. 상태는 세션마다 파일 하나이고 줄을 덧붙이기만 한다.
"""
import json
import os
import re
import sys
import time

from edit_targets import bash_targets

STATE = os.environ.get('DIRECT_EDIT_STATE') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'state')
HOME = os.path.expanduser('~')
LIMIT = 2
RECENT = 3 * 3600
COUNTED = re.compile(r'\.(java|kt|go|rs|c|cc|cpp|h|hpp|py|ipynb|ts|tsx|js|jsx|cs|sql|sh|swift|md|ya?ml|toml|html|css)$')
TEST = re.compile(r'(?i)(^|/)(tests?|__tests__)/|(^|/)test_|_test\.|\.(test|spec)\.|(?-i:Tests?)\.(java|kt|cs)$')
SKIP = ('/tmp/', '/private/tmp/', '/var/folders/', '/private/var/folders/',
        HOME + '/.claude/projects/', HOME + '/Developer/notes/', HOME + '/Developer/HANDOFF/')
HARNESS = re.compile(r'\bharness\.py["\']?\s+(start|resume)\b')
MERGING = ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply')


def repo_of(path):
    folder = os.path.dirname(path)
    while folder not in ('/', ''):
        if os.path.exists(os.path.join(folder, '.git')):
            return folder
        folder = os.path.dirname(folder)
    return ''


def merging(repo):
    git = os.path.join(repo, '.git')
    if os.path.isfile(git):  # 작업 가지 폴더는 .git 이 진짜 자리를 적은 파일이다
        with open(git, encoding='utf-8') as f:
            git = os.path.join(repo, f.read().split('gitdir:', 1)[-1].strip())
    return any(os.path.exists(os.path.join(git, name)) for name in MERGING)


def main():
    data = json.load(sys.stdin)
    tool, given, cwd = data['tool_name'], data['tool_input'], data.get('cwd') or ''
    session, prompt = re.sub(r'[^\w-]', '', data['session_id']), data.get('prompt_id')
    command = given['command'] if tool == 'Bash' else ''
    if tool == 'Bash':
        paths = bash_targets(command, cwd)
    else:
        paths = [os.path.normpath(os.path.join(cwd, os.path.expanduser(given.get('file_path') or given['notebook_path'])))]
    paths = [p for p in dict.fromkeys(paths) if not p.startswith(SKIP)]
    now, log = time.time(), os.path.join(STATE, 'direct-edit-%s.jsonl' % session)

    def record(kind, values):
        os.makedirs(STATE, exist_ok=True)
        with open(log, 'a', encoding='utf-8') as f:
            f.write(''.join(json.dumps([now, kind, v], ensure_ascii=False) + '\n' for v in values))

    if data.get('agent_id'):
        record('agent', {repo_of(p) for p in paths} - {''})
        return
    if HARNESS.search(command):
        record('harness', [''])
        return
    files = {p: repo_of(p) for p in paths if COUNTED.search(p)}
    files = {p: repo for p, repo in files.items() if repo and not TEST.search(p[len(repo):])}
    if not prompt or '<<<<<<<' in command or not files:
        return
    edited, delegated = [], set()
    if os.path.exists(log):
        with open(log, encoding='utf-8', errors='replace') as f:
            for line in f:
                try:
                    at, kind, value = json.loads(line)
                    if kind == prompt:
                        edited.append(value)
                    elif kind in ('agent', 'harness') and now - at < RECENT:
                        delegated.add(value or kind)
                except (ValueError, TypeError):
                    continue
    new = [p for p, repo in files.items() if p not in edited and repo not in delegated and not merging(repo)]
    if 'harness' in delegated or not new:
        return
    if len(edited) + len(new) <= LIMIT:
        record(prompt, new)
        return
    names = ', '.join(p.replace(HOME, '~', 1) for p in edited + new)
    print(json.dumps({'hookSpecificOutput': {
        'hookEventName': 'PreToolUse',
        'permissionDecision': 'deny',
        'permissionDecisionReason': (
            '이 메시지에서 맡기지 않고 직접 고치는 파일이 %d개째다(%s). 본 세션이 직접 고치는 것은 파일 두 개까지다(시험 파일은 빼고 센다, CLAUDE.md §6). '
            '남은 수정은 Agent 로 맡긴다. 서브에이전트가 고친 저장소의 마지막 손질은 막지 않는다. '
            '명령의 모양을 바꿔 다시 내지 않는다.' % (len(edited) + len(new), names))}}, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except Exception:  # 훅이 고장 나도 모든 편집을 막지는 않는다
        pass
