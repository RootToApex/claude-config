#!/usr/bin/env python3
"""PreToolUse/Write|Edit|MultiEdit — git에 커밋된 DB 마이그레이션 파일을 고치지 못하게 한다.

이미 적용된 마이그레이션은 주석 한 줄만 바뀌어도 체크섬이 어긋나 DB 초기화가 멈춘다.
변경은 다음 버전 파일(V{N+1}__...)로 새로 만든다. 아직 커밋 전인 새 파일은 고쳐도 된다.
"""
import json
import os
import re
import subprocess
import sys

MIGRATION = re.compile(r'(^|/)(V\d+(_\d+)*__[^/]+\.sql|\d{4,}_[^/]+\.(up|down)\.sql)$')


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    path = (data.get('tool_input') or {}).get('file_path') or ''
    if not MIGRATION.search(path) or not os.path.exists(path):
        return
    d = os.path.dirname(path)
    r = subprocess.run(['git', '-C', d, 'ls-files', '--error-unmatch', os.path.basename(path)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return
    print(json.dumps({'hookSpecificOutput': {
        'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
        'permissionDecisionReason': f'{os.path.basename(path)} 는 이미 커밋된 마이그레이션이다. 주석 한 줄도 고치지 않는다'
                                    '(적용된 DB의 체크섬이 어긋난다). 다음 버전 파일을 새로 만든다.'}}, ensure_ascii=False))


if __name__ == '__main__':
    main()
