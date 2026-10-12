#!/bin/bash
# 노션 쓰기 승인 게이트
# 읽기 도구는 통과. 쓰기 도구는 "대상 단위" 승인 — 한 번 승인한 대상(DB/페이지와 그
# 하위 행)에 대한 이어지는 쓰기는 같은 작업 묶음 동안 다시 묻지 않는다.
# 승인 기록은 사용자의 다음 입력(UserPromptSubmit)에서 초기화된다 — 승인 1번 = 작업 1묶음.
input=$(cat)
tool=$(printf '%s' "$input" | jq -r '.tool_name // empty')

case "$tool" in
  # ---- 읽기 전용: 통과 ----
  *retrieve*|*API-get-*|*query*|*post-search*|*notion-search*|*notion-fetch*|\
  *get-comments*|*get-teams*|*get-users*|*get-self*|*get-async-task*|\
  *list-data-source-templates*|*download-attachment*|\
  *notion-list-*|*get-session-status*|*get-tool-access*|*read-session-event*|*download-skill*|*search-sessions*|*search-agents*|*wait-session*)
    exit 0 ;;
esac

# ---- 영구 허용 목록(기록용)에 있는 대상이면 통과 ----
# 한 줄에 노션 ID 하나, # 주석·빈 줄 무시. 하이픈 유무·대소문자 무시(정규화 후 32자 hex만 비교).
allow_file="${NOTION_ALLOW_FILE:-$HOME/.claude/hooks/notion-allow-permanent.txt}"
if [ -s "$allow_file" ]; then
  payload_n=$(printf '%s' "$input" | jq -r '.tool_input | tostring' | tr -d '-' | tr 'A-F' 'a-f')
  while IFS= read -r line; do
    id=$(printf '%s' "${line%%#*}" | tr -d '[:space:]-' | tr 'A-F' 'a-f')
    [ ${#id} -eq 32 ] || continue
    printf '%s' "$payload_n" | grep -qF -- "$id" && exit 0
  done < "$allow_file"
fi

# ---- 이번 작업 묶음에서 이미 승인된 대상이면 통과 ----
session=$(printf '%s' "$input" | jq -r '.session_id // "nosession"')
state="$HOME/.claude/hooks/state/notion-approved-$session"
if [ -s "$state" ]; then
  payload=$(printf '%s' "$input" | jq -r '.tool_input | tostring')
  while IFS= read -r id; do
    [ -z "$id" ] && continue
    printf '%s' "$payload" | grep -qF -- "$id" && exit 0
  done < "$state"
fi

# ---- 그 외(생성·수정·삭제·이동·댓글 등 쓰기): ask ----
printf '%s' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"ask","permissionDecisionReason":"노션 쓰기 게이트 — 이 대상에 쓰는 첫 요청입니다. 어디에 무엇을 쓰는지 확인 후 승인하세요. (승인하면 같은 대상·하위 항목은 이번 작업 동안 다시 묻지 않습니다)"}}'
