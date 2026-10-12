#!/bin/bash
# guard-notion-write.sh 시험 — 임시 허용 파일(NOTION_ALLOW_FILE)과 임시 HOME 만 쓴다.
HOOK="$(cd "$(dirname "$0")/.." && pwd)/guard-notion-write.sh"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
export HOME="$T/home"; mkdir -p "$HOME"
export NOTION_ALLOW_FILE="$T/allow.txt"
ID_H="12345678-abcd-4ef0-9876-0123456789ab"; ID_N="12345678abcd4ef098760123456789ab"
OTHER="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
pass=0; fail=0
run() { jq -n --arg t "$1" --arg p "$2" '{tool_name:$t,session_id:"t",tool_input:{page_id:$p}}' | "$HOOK"; }
check() { # 이름 기대(none|ask) 도구 id
  local out dec
  out=$(run "$3" "$4"); dec=$(printf '%s' "$out" | jq -r '.hookSpecificOutput.permissionDecision // empty' 2>/dev/null)
  [ -z "$out" ] && dec=none
  if [ "$dec" = "$2" ]; then pass=$((pass+1)); echo "PASS $1 -> $dec"; else fail=$((fail+1)); echo "FAIL $1 기대=$2 실제=$dec 출력=$out"; fi
}
W=mcp__claude_ai_Notion__notion-update-page
printf '# 주석\n\n%s # 메모\n' "$ID_H" > "$NOTION_ALLOW_FILE"
check "a 읽기 도구" none mcp__claude_ai_Notion__notion-fetch "$OTHER"
check "b 허용 ID 하이픈" none "$W" "$ID_H"
check "c 하이픈 없는 형태" none "$W" "$ID_N"
check "d 허용 안 된 ID" ask "$W" "$OTHER"
rm -f "$NOTION_ALLOW_FILE"
check "e 허용 파일 없음" ask "$W" "$ID_H"
printf '# 주석만\n\n   \n# 또 주석 %s\n' "$ID_H" > "$NOTION_ALLOW_FILE"
check "f 주석·빈 줄만" ask "$W" "$ID_H"
echo "통과 $pass / 실패 $fail"; [ $fail = 0 ]
