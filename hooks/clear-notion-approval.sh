#!/bin/bash
# 노션 승인 초기화 (UserPromptSubmit)
# 새 사용자 입력 = 새 작업 국면 → 노션 쓰기 승인 기록을 지운다.
# 결과: 승인 1번의 유효 범위 = 그 승인으로 시작한 작업 묶음 하나뿐.
session=$(cat | jq -r '.session_id // "nosession"')
rm -f "$HOME/.claude/hooks/state/notion-approved-$session"
exit 0
