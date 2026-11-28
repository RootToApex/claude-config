#!/usr/bin/env python3
"""PreToolUse/Write — 이미 있는 메모리 파일을 통째로 다시 쓰는 것을 막는다.

여러 세션이 같은 메모리 파일을 고친다. 세션은 시작 때 읽은 내용을 기억하고 다른 세션의
수정을 모르므로, 통째로 다시 쓰면 다른 세션이 넣은 내용이 옛 내용으로 덮인다.
- 대상: ~/.claude/projects/<폴더>/memory/ 아래의 이미 있는 파일
- 새 파일 만들기와 Edit(해당 줄만 고치기)는 막지 않는다
- 판정은 도구가 준 파일 경로만 본다(명령 문자열을 해석하지 않는다)
"""
import json
import os
import sys

MEMORY_ROOT = os.path.realpath(os.path.expanduser('~/.claude/projects'))


def is_memory_file(path):
    real = os.path.realpath(os.path.expanduser(path))
    if not real.startswith(MEMORY_ROOT + os.sep):
        return False
    parts = real[len(MEMORY_ROOT) + 1:].split(os.sep)
    return len(parts) >= 3 and parts[1] == 'memory'


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    if data.get('tool_name') != 'Write':
        return
    path = (data.get('tool_input') or {}).get('file_path') or ''
    if not path or not is_memory_file(path) or not os.path.isfile(os.path.expanduser(path)):
        return
    print(json.dumps({'hookSpecificOutput': {
        'hookEventName': 'PreToolUse',
        'permissionDecision': 'deny',
        'permissionDecisionReason': (
            '이미 있는 메모리 파일은 통째로 다시 쓰지 않는다(다른 세션의 수정이 덮인다). '
            '파일을 다시 읽고 Edit 로 해당 줄만 더하거나 바꾼다. '
            '파일 내용이 이 세션에서 확인한 사실과 어긋나면 덮지 말고 사용자에게 묻는다.')}},
        ensure_ascii=False))


if __name__ == '__main__':
    main()
