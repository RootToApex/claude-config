#!/bin/bash
# guard-korean-reply.py 회귀 시험: 영어 보고는 막고, 식별자가 많은 한국어 보고·코드 블록은 통과
set -u
H="/usr/bin/python3 $HOME/.claude/hooks/guard-korean-reply.py"
T=$(mktemp -d /private/tmp/korean-guard.XXXXXX); trap 'rm -r "$T"' EXIT
fail=0
mk() { /usr/bin/python3 -c 'import json,sys; print(json.dumps({"type":"user","message":{"content":"진행해"}})); print(json.dumps({"type":"assistant","message":{"content":[{"type":"text","text":sys.argv[1]}]}}, ensure_ascii=False))' "$1" > "$T/t.jsonl"; }
check() { mk "$2"; out=$(printf '{"transcript_path":"%s"}' "$T/t.jsonl" | $H); if [ "$1" = block ] && ! grep -q '"block"' <<<"$out"; then echo "실패(막아야 함): $2"; fail=1; elif [ "$1" = pass ] && [ -n "$out" ]; then echo "실패(통과해야 함): $2"; fail=1; fi; }
check block "I opened the sample pull request, #123 (help page), and the checks are running on it. Both sample requests are now waiting."
check block "The sample worker can't run these tests in its sandbox, so I'll reproduce the failure myself first."
check pass "도움말 문서 PR #123 를 올렸고 검사가 돌고 있습니다."
check pass "필수 검사는 sample-job, unit-check, schema-check, page-build, style-check, page-check, image-build 입니다. 문서만 바꾸면 SKIPPED 로 끝나고 all-checks SUCCESS 면 통과입니다."
check pass $'확인했습니다.\n```\nconsole.log("this is a long english code block that should not count at all here")\n```'
mk "Finished the sample change and reading the new test results right now for you."
out=$(printf '{"transcript_path":"%s","stop_hook_active":true}' "$T/t.jsonl" | $H); [ -z "$out" ] || { echo "실패: 되돌린 뒤엔 다시 막지 않아야 함"; fail=1; }
[ $fail = 0 ] && echo "통과 6/6"; exit $fail
