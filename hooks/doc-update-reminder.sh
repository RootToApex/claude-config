#!/bin/bash
# SessionEnd(/clear·종료)·PreCompact — "문서 갱신(메모 원재료 포함) 했나" 알림 (절차는 ~/Developer/HANDOFF/_규칙.md)
# 이 세션 동안 인계·결정 대장·작업 메모가 하나도 안 바뀌었을 때만, 그리고 짧은 세션이 아닐 때만 사용자에게 보인다(systemMessage).
# 세션 시작 시각 = 대화 기록 파일의 생성 시각. 막지 않는다(항상 exit 0).
command -v jq >/dev/null 2>&1 || exit 0
in=$(cat)
ev=$(jq -r '.hook_event_name // empty' <<<"$in"); tp=$(jq -r '.transcript_path // empty' <<<"$in")
cwd=$(jq -r '.cwd // empty' <<<"$in"); why=$(jq -r '.reason // .trigger // empty' <<<"$in")
case "$cwd" in "$HOME/Developer"*) ;; *) exit 0 ;; esac
[ -f "$tp" ] || exit 0
[ "$(stat -f %z "$tp")" -ge 30000 ] || exit 0   # 30KB 미만 = 짧은 세션, 알리지 않는다
start=$(stat -f %B "$tp")
last=$(find "$HOME/Developer/HANDOFF" "$HOME/Developer"/*/HANDOFF "$HOME/Developer/notes" -type f -name '*.md' -exec stat -f %m {} + 2>/dev/null | sort -rn | head -1)
[ "${last:-0}" -ge "${start:-0}" ] && exit 0
case "$ev" in
  PreCompact) m="문서 갱신 알림: 컨텍스트를 압축합니다(${why}). 이 세션에서 인계·결정 대장·작업 메모(notes)가 아직 안 바뀌었습니다. 압축 전에 \"문서 갱신해\" 를 하면 요약에서 사라질 결정을 지킬 수 있습니다." ;;
  *) m="문서 갱신 알림: 세션을 닫습니다(${why}). 이 세션에서 인계·결정 대장·작업 메모가 하나도 안 바뀌었습니다. 새로 정한 것·메모 원재료가 있으면 이어서 연 세션에서 \"문서 갱신해\" 를 하세요(방금 세션 기록은 /resume 으로 다시 열 수 있음)." ;;
esac
jq -n --arg m "$m" '{systemMessage:$m}'
exit 0
