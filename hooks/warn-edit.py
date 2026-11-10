#!/usr/bin/env python3
"""PostToolUse/Write|Edit|MultiEdit — 쓴 파일을 보고 클로드에게 고칠 것을 알린다.

- 소스 파일 400줄 초과 → 책임별로 나누라고
- 마크다운의 mermaid 그림에 neutral 테마 선언이 없으면 → 붙이라고
- docs/sa/ 문서에 mermaid 그림이 하나도 없으면 → 구조도를 넣으라고
exit 2 + stderr 는 PostToolUse 에서 막지 않고 클로드에게 전달된다.
"""
import json
import os
import re
import sys

LIMIT = 400
SRC = re.compile(r'\.(java|kt|go|rs|c|cc|cpp|h|hpp|py|ts|tsx|js|cs)$')
SKIP = re.compile(r'(?i)(^|/)(tests?|__tests__|node_modules|vendor|build|target|dist|generated)/|src/test/|'
                  r'_test\.(go|py)$|(?-i:Tests?)\.(java|kt|cs)$|\.(test|spec)\.|(^|/)test_|\.min\.js$|_pb2\.py$')
NEUTRAL = '%%{init: {"theme": "neutral"}}%%'


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    path = (data.get('tool_input') or {}).get('file_path') or ''
    if not path or not os.path.isfile(path):
        return
    norm = path.replace('\\', '/')
    msgs = []
    try:
        text = open(path, encoding='utf-8', errors='replace').read()
    except OSError:
        return
    if SRC.search(norm) and not SKIP.search(norm):
        n = text.count('\n') + (0 if text.endswith('\n') or not text else 1)
        if n > LIMIT:
            msgs.append(f'{path} 가 {n}줄이다(상한 {LIMIT}). 책임별로 클래스·파일을 나눈다. 나누지 않을 이유가 있으면 사용자에게 말한다.')
    if norm.endswith('.md'):
        blocks = re.findall(r'```mermaid\s*\n(.*?)```', text, re.S)
        bad = [b for b in blocks if not b.lstrip().startswith(NEUTRAL)]
        if bad:
            msgs.append(f'{path} 의 mermaid 그림 {len(bad)}개에 테마 선언이 없다. 첫 줄에 {NEUTRAL} 를 넣는다.')
        if '/docs/sa/' in norm and not blocks:
            msgs.append(f'{path} 는 시스템 구조 문서인데 mermaid 그림이 없다. 구성·배치는 flowchart, 흐름은 sequenceDiagram 으로 넣는다.')
    if msgs:
        sys.stderr.write('\n'.join(msgs) + '\n')
        sys.exit(2)


if __name__ == '__main__':
    main()
