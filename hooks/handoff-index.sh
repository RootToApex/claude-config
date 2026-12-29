#!/bin/bash
# SessionStart — 짧은 안내만
#
# 옛 동작(인계 목차·④ 사용자 몫·미룬 일 정본 요약)은 모두 brain.record 시작 훅(rec-hook.sh session-start)이
# 로컬 DB 에서 주입하는 것으로 대체됐다: 작업자 상태 + 전역·항상 읽기 결정 + recall 안내.
# 여기 남긴 것은 그 훅이 안 하는 것뿐이라 내용이 겹치지 않는다(중복 주입 금지):
#   · 옛 인계는 읽기 전용이라는 한 줄  · brain search 사용 안내  · brain notify(정리 리포트 알림)
# 문서 색인 갱신은 launchd brain.maintain --auto(매일, 24시간 지나면 재색인)가 맡아 여기서 안 한다.
command -v jq >/dev/null 2>&1 || exit 0
case "$PWD" in "$HOME/Developer"*) ;; *) exit 0 ;; esac
NOTE=$("$HOME/Developer/projects/brain/bin/brain" notify 2>/dev/null)
# 구독·기본 위임처 한 줄(실패해도 기존 출력은 그대로 나간다)
SUB=$(/usr/bin/python3 "$HOME/.claude/hooks/subscription.py" line 2>/dev/null) || SUB=""
jq -n --arg n "$NOTE" --arg s "$SUB" '{hookSpecificOutput:{hookEventName:"SessionStart",additionalContext:
("[인계 폴더 안내] HANDOFF/*.md(옛 인계·결정 대장·미룬 일 정본)는 읽기 전용 사본이다. 결정·할 일은 \"기록 체계\" 주입과 recall 로 찾고, 새로 정한 것은 rec 로 남긴다(~/Developer/HANDOFF/_규칙.md).\n· 문서·메모리·아이디어를 찾을 땐 파일을 통째로 열기 전에 ~/Developer/projects/brain/bin/brain search \"<질문>\" 부터 돌리고, 나온 경로:시작줄-끝줄 범위만 Read 한다.\n· 컨텍스트가 150k 를 넘으면(상태줄 노랑/빨강) rec 누락을 확인하고 세션을 새로 여는 것을 먼저 제안한다."
 + (if $n != "" then "\n" + $n else "" end)
 + (if $s != "" then "\n" + $s else "" end))}}'
