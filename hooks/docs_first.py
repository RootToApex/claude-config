#!/usr/bin/env python3
"""문서 먼저: 설계 문서가 있는 저장소에서 문서 없이 코드만 바뀌는 것을 잡는다.

- PreToolUse/Edit|Write|MultiEdit 로 직접 실행하면: 세션마다 저장소별로 한 번, 문서부터 보라고 알린다. 막지 않는다.
- guard-git.py 가 commit_problem() 을 부르면: 코드만 바뀐 커밋의 거절 사유를 돌려준다.
  문서와 상관없는 변경은 `git -c docs.none="이유" commit …` 로 통과하고, 이유를 state/docs-first.jsonl 에 남긴다.
문서 내용이 의도와 맞는지는 판정하지 못한다. 문서가 같이 바뀌었는지만 본다.
"""
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.environ.get('DOCS_FIRST_STATE') or os.path.join(HERE, 'state')
SRC = re.compile(r'\.(java|kt|go|rs|c|cc|cpp|h|hpp|py|ts|tsx|js|jsx|cs|sql|sh|swift)$')
TEST = re.compile(r'(?i)(^|/)(tests?|__tests__)/|src/test/|(^|/)test_|_test\.|\.(test|spec)\.|(?-i:Tests?)\.(java|kt|cs)$')
DOC = re.compile(r'^(docs/(?!features\.md$).+\.md|README\.md)$')
KINDS = ('policy', 'sa', 'erd', 'api')
TYPES = ('feat', 'fix', 'refactor', 'perf')
RECENT = 5  # dev·main 에 바로 커밋할 때, 문서가 먼저 들어갔는지 거슬러 볼 커밋 수


def git(cwd, *args):
    try:
        r = subprocess.run(['git', '-C', cwd, '-c', 'core.quotepath=off', *args], capture_output=True, text=True, timeout=10)
        return r.stdout if r.returncode == 0 else ''
    except Exception:
        return ''


def design_root(cwd):
    """설계 문서 폴더가 있는 저장소의 맨 위 경로. 없으면 None."""
    top = git(cwd, 'rev-parse', '--show-toplevel').strip()
    return top if top and any(os.path.isdir(os.path.join(top, 'docs', k)) for k in KINDS) else None


def docs_committed_before(top):
    """이 작업에서 문서 커밋이 먼저 있었는지. 작업 가지면 dev 에서 갈라진 뒤, dev·main 이면 최근 커밋 몇 개를 본다."""
    branch = git(top, 'rev-parse', '--abbrev-ref', 'HEAD').strip()
    span = ['-%d' % RECENT]
    if branch not in ('dev', 'main', 'master'):
        for base in ('origin/dev', 'dev', 'origin/main', 'main'):
            fork = git(top, 'merge-base', 'HEAD', base).strip()
            if fork:
                span = [fork + '..HEAD']
                break
    return any(DOC.match(f) for f in git(top, 'log', '--name-only', '--format=', *span, '--').splitlines())


def record(row):
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(os.path.join(STATE, 'docs-first.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps(dict(at=time.strftime('%Y-%m-%dT%H:%M:%S'), **row), ensure_ascii=False) + '\n')
    except OSError:
        pass


def commit_problem(cwd, kind, staged, reason, message=''):
    """코드만 바뀐 커밋이면 거절 사유, 아니면 None."""
    code = [f for f in staged if SRC.search(f) and not TEST.search(f)]
    if kind not in TYPES or not code or any(DOC.match(f) for f in staged):
        return None
    top = design_root(cwd)
    if not top or docs_committed_before(top):
        return None
    if reason is not None and len(re.sub(r'\s', '', reason)) >= 5:
        record({'event': 'exempt', 'repo': os.path.basename(top), 'message': message, 'reason': reason})
        return None
    record({'event': 'deny', 'repo': os.path.basename(top), 'message': message, 'files': code[:5]})
    return ('문서 먼저: 설계 문서가 있는 저장소인데 코드만 바뀌었다(' + ', '.join(code[:3]) + '). '
            '동작·인터페이스·구조·데이터가 바뀌면 docs/ 의 해당 문서를 먼저 고쳐 같은 커밋이나 앞선 커밋에 넣는다(design-docs 스킬). '
            '문서에 적힌 대로 맞추는 버그 수정처럼 문서가 바뀔 일이 없으면 `git -c docs.none="이유" commit -m …` 로 이유를 적는다. 이유는 기록되어 나중에 검토한다.')


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    path = (data.get('tool_input') or {}).get('file_path') or ''
    if not SRC.search(path) or TEST.search(path):
        return
    folder = os.path.dirname(path)
    while folder and not os.path.isdir(folder):  # 새 폴더에 새 파일을 쓰는 경우
        folder = os.path.dirname(folder)
    top = design_root(folder) if folder else None
    session = re.sub(r'[^\w-]', '', str(data.get('session_id') or ''))
    if not top or not session:
        return
    if any(DOC.match(l[3:]) for l in git(top, 'status', '--porcelain', '--untracked-files=all', '--', 'docs', 'README.md').splitlines()) or docs_committed_before(top):
        return
    os.makedirs(STATE, exist_ok=True)
    mark = os.path.join(STATE, 'docs-first-' + session + '.txt')
    seen = open(mark, encoding='utf-8').read().splitlines() if os.path.exists(mark) else []
    if top in seen:
        return
    with open(mark, 'a', encoding='utf-8') as f:
        f.write(top + '\n')
    record({'event': 'remind', 'repo': os.path.basename(top), 'files': [os.path.relpath(path, top)]})
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'additionalContext':
          '문서 먼저: 이 저장소에는 설계 문서(docs/)가 있고 이번 작업에서 아직 문서를 고치지 않았다. 이 변경이 동작·인터페이스·구조·데이터를 '
          '바꾸면 코드를 더 쓰기 전에 design-docs 스킬을 불러 해당 문서부터 고친다. 도중에 기능이 추가되거나 바뀔 때도 같다. '
          '문서에 적힌 대로 맞추는 수정이면 그대로 진행한다. 코드만 바뀐 커밋은 이유 없이는 거절된다.'}}, ensure_ascii=False))


if __name__ == '__main__':
    main()
