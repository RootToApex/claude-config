#!/bin/bash
# 노션 승인 기록 (PostToolUse)
# PostToolUse는 도구가 실제 실행됐을 때만 돈다 = 게이트에서 사용자가 승인을 눌렀다는 뜻.
# 쓰기: 그 호출이 향한 대상 id(page_id/block_id/parent db·page id)를 승인 목록에 기록.
# 읽기: 조회 결과 중 부모가 "이미 승인된 DB"인 페이지의 id를 자동 등록(하위 상속) —
#       승인된 DB의 행 80개를 채우는 작업이 행마다 다시 묻지 않게 하기 위함.
# 기록은 clear-notion-approval.sh(UserPromptSubmit)가 사용자 다음 입력 때 지운다.
input=$(cat)
tool=$(printf '%s' "$input" | jq -r '.tool_name // empty')
case "$tool" in mcp__notion*|mcp__claude_ai_Notion__*) ;; *) exit 0 ;; esac

session=$(printf '%s' "$input" | jq -r '.session_id // "nosession"')
dir="$HOME/.claude/hooks/state"; mkdir -p "$dir"
state="$dir/notion-approved-$session"

add() { grep -qxF "$1" "$state" 2>/dev/null || printf '%s\n' "$1" >> "$state"; }

case "$tool" in
  *retrieve*|*API-get-*|*query*|*post-search*|*notion-search*|*notion-fetch*|\
  *get-comments*|*get-teams*|*get-users*|*get-self*|*get-async-task*|\
  *list-data-source-templates*|*download-attachment*|\
  *notion-list-*|*get-session-status*|*get-tool-access*|*read-session-event*|*download-skill*|*search-sessions*|*search-agents*|*wait-session*)
    # 하위 상속: 부모(DB/데이터소스/페이지)가 이미 승인된 항목만 등록
    # MCP 응답은 {content:[{type:"text",text:"<JSON문자열>"}]} 래퍼로 오기도 하므로
    # ① tool_response 자체 ② 그 안의 모든 문자열 중 JSON으로 파싱되는 것, 둘 다 훑는다.
    [ -s "$state" ] || exit 0
    printf '%s' "$input" \
      | jq -r '([.tool_response | objects]
                + [.tool_response | .. | strings | fromjson? | objects])
               | .[] | .. | objects | select(has("id") and has("parent"))
               | "\(.id)\t\(.parent.database_id // .parent.data_source_id // .parent.page_id // "")"' 2>/dev/null \
      | sort -u \
      | while IFS=$'\t' read -r pid parent; do
          [ -z "$parent" ] && continue
          grep -qxF "$parent" "$state" 2>/dev/null && add "$pid"
        done
    ;;
  *)
    # 쓰기 실행됨 = 승인됨: 대상 필드만 좁게 기록 (본문 속 무관한 링크 id는 등록 금지)
    printf '%s' "$input" \
      | jq -r '.tool_input
               | [ .page_id?, .block_id?,
                   .parent?.database_id?, .parent?.page_id?, .parent?.data_source_id? ]
               | .[] | select(. != null and . != "")' 2>/dev/null \
      | while IFS= read -r id; do add "$id"; done
    ;;
esac

# 오래된 세션 기록 정리 (7일)
find "$dir" -name 'notion-approved-*' -mtime +7 -delete 2>/dev/null
exit 0
