#!/usr/bin/env python3
"""PreToolUse/Edit|Write|MultiEdit|NotebookEdit — 하위 폴더에서 연 세션이 공용 파일을 고치면 거절한다.

규칙은 CLAUDE.md §10: ~/.claude 의 hooks·skills·settings.json·CLAUDE.md 는 ~/Developer 최상위에서 연 세션만 고친다.
- 세션을 연 자리는 transcript_path 의 프로젝트 폴더 이름으로 안다. cwd 는 세션 도중 cd 하면 바뀐다.
- 서브에이전트의 기록도 띄운 세션의 프로젝트 폴더 아래에 있어, 최상위 세션이 띄운 서브에이전트는 통과한다.
- 메모리와 리뷰렌즈.md 는 대상이 아니다. Bash 로 고치는 것은 보지 않는다.
- 입력을 못 읽거나 연 자리를 모르면 통과시킨다.
"""
import json
import os
import re
import sys

CLAUDE = os.path.expanduser('~/.claude')
SHARED = [os.path.join(CLAUDE, name) for name in ('hooks', 'skills', 'settings.json', 'CLAUDE.md')]
TOP = re.sub(r'[^A-Za-z0-9]', '-', os.path.expanduser('~/Developer'))


def main():
    data = json.load(sys.stdin)
    given = data['tool_input']
    projects = os.path.join(CLAUDE, 'projects') + os.sep
    transcript = data['transcript_path']
    if not transcript.startswith(projects) or transcript[len(projects):].split(os.sep)[0] == TOP:
        return
    path = os.path.join(data.get('cwd') or '', os.path.expanduser(given.get('file_path') or given['notebook_path']))
    # 공용 폴더 안의 링크를 거치는 경로와 밖에서 링크로 들어오는 경로를 모두 본다
    spellings = {os.path.normpath(path), os.path.realpath(path)}
    roots = SHARED + [os.path.realpath(root) for root in SHARED]
    if not any(s == root or s.startswith(root + os.sep) for s in spellings for root in roots):
        return
    print(json.dumps({'hookSpecificOutput': {
        'hookEventName': 'PreToolUse',
        'permissionDecision': 'deny',
        'permissionDecisionReason': (
            '공용 파일이라 막았다: %s. 훅·전역 스킬·settings.json·CLAUDE.md 는 모든 세션이 같이 쓰므로 ~/Developer 최상위에서 연 세션만 고친다'
            '(CLAUDE.md §10). 다른 방법으로 고치지 말고, 하려던 수정과 훅 이름(guard-shared-files.py), 이 사유를 사용자에게 알린다.' % path)}},
        ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except Exception:  # 훅이 고장 나도 모든 편집을 막지는 않는다
        pass
