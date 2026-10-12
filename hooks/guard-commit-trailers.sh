#!/bin/bash
# PreToolUse/Bash — git commit 메시지에 AI 트레일러·모델명·세션 정보가 들어가면 막는다 (exit 2).
input=$(cat)
cmd=$(printf '%s' "$input" | jq -r '.tool_input.command // ""' 2>/dev/null)
case "$cmd" in
  *"git commit"*|*"git -c "*"commit"*|*"gh pr create"*|*"gh pr edit"*) ;;
  *) exit 0 ;;
esac
if printf '%s' "$cmd" | grep -qiE 'Co-Authored-By|Claude-Session|Generated with \[Claude Code\]|claude\.ai/code/session|Claude (Fable|Opus|Sonnet|Haiku)|claude-(fable|opus|sonnet|haiku)|noreply@anthropic\.com'; then
  echo "커밋·PR 본문에 AI 트레일러(Co-Authored-By/Claude-Session)·모델명·세션 링크를 넣지 않는다. 한 줄 메시지로 다시." >&2
  exit 2
fi
exit 0
