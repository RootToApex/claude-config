#!/usr/bin/env python3
"""PostToolUse/Write|Edit|MultiEdit — 쓴 파일을 보고 클로드에게 고칠 것을 알린다.

- 마크다운의 mermaid 그림에 테마를 고정했으면 → 빼라고(어두운 화면에서 선과 글자가 안 보인다)
- docs/sa/ 문서에 mermaid 그림이 하나도 없으면 → 구조도를 넣으라고
exit 2 + stderr 는 PostToolUse 에서 막지 않고 클로드에게 전달된다.
"""
import json
import os
import re
import sys

FIXED_THEME = re.compile(r'%%\{\s*init\s*:.*?theme["\']?\s*:', re.S)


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
    if norm.endswith('.md'):
        blocks = re.findall(r'```mermaid\s*\n(.*?)```', text, re.S)
        bad = [b for b in blocks if FIXED_THEME.search(b)]
        if bad:
            msgs.append(f'{path} 의 mermaid 그림 {len(bad)}개에 테마가 고정돼 있다. 어두운 화면에서 안 보이므로 init 줄의 theme 을 뺀다.')
        if '/docs/sa/' in norm and not blocks:
            msgs.append(f'{path} 는 시스템 구조 문서인데 mermaid 그림이 없다. 구성·배치는 flowchart, 흐름은 sequenceDiagram 으로 넣는다.')
    if msgs:
        sys.stderr.write('\n'.join(msgs) + '\n')
        sys.exit(2)


if __name__ == '__main__':
    main()
