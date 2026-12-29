#!/bin/bash
# PreToolUse/Read — 큰 파일 통독·같은 파일 재읽기 차단
#
# 왜: 한 번 컨텍스트에 들어간 내용은 그 세션이 끝날 때까지 매 턴 cache_read 로 재과금된다.
#     큰 파일과 되풀이해 읽은 파일이 사용량의 큰 부분을 차지한다.
MAX_BYTES=61440            # 60KB. 느슨하게 가려면 여기만 올린다
STATE_DIR="$HOME/.claude/hooks/state"

input=$(cat)
command -v jq >/dev/null 2>&1 || exit 0

fp=$(printf '%s' "$input" | jq -r '.tool_input.file_path // empty')
lim=$(printf '%s' "$input" | jq -r '.tool_input.limit // empty')
off=$(printf '%s' "$input" | jq -r '.tool_input.offset // empty')
pages=$(printf '%s' "$input" | jq -r '.tool_input.pages // empty' | tr -d '[:space:]')   # PDF 는 쪽으로 나눠 읽는다
sid=$(printf '%s' "$input" | jq -r '.session_id // "nosession"')
# 서브에이전트 안에서만 오는 값이다. session_id 는 부모와 같아 이것으로 나눠 센다(agent_type 은 --agent 로 연 본 세션에도 온다)
aid=$(printf '%s' "$input" | jq -r '.agent_id // empty' | tr -cd 'a-zA-Z0-9_-')
[ -z "$fp" ] && exit 0
[ -f "$fp" ] || exit 0

DENY_LOG="$STATE_DIR/denies.tsv"
deny() {   # $1=사유 문구  $2=종류(size|dup)  $3=부가값
  mkdir -p "$STATE_DIR" 2>/dev/null
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$sid" "${2:-?}" "$fp" "${size:-0}" "${3:-}" \
    >> "$DENY_LOG" 2>/dev/null
  jq -n --arg r "$1" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:$r}}'
  exit 0
}

# 이미지·PDF·노트북은 Read 로만 읽힌다 — 크기 가드에서 뺀다
lower=$(printf '%s' "$fp" | tr '[:upper:]' '[:lower:]')
case "$lower" in
  *.png|*.jpg|*.jpeg|*.gif|*.webp|*.bmp|*.svg|*.pdf|*.ipynb) SKIP_SIZE=1 ;;
  *) SKIP_SIZE=0 ;;
esac

size=$(wc -c < "$fp" 2>/dev/null | tr -d ' ')
[ -z "$size" ] && exit 0
mtime=$(stat -f %m "$fp" 2>/dev/null || echo 0)

# ── 1) 크기 가드 — 구간 지정(limit) 없이 큰 파일 통독은 막는다 ────────────
if [ "$SKIP_SIZE" = 0 ] && [ -z "$lim" ] && [ "$size" -gt "$MAX_BYTES" ] 2>/dev/null; then
  kb=$(( size / 1024 ))
  deny "큰 파일 통독 차단 — ${fp##*/} 는 ${kb}KB(약 $(( size / 4 / 1000 ))k 토큰)다. 한 번 넣으면 이 세션 남은 모든 턴에서 재과금된다.
이렇게 하라:
  1) grep -n '찾을것' \"$fp\"  로 위치부터 찾고
  2) sed -n 'A,Bp' \"$fp\"     로 그 구간만 읽어라
  꼭 Read 를 써야 하면 offset/limit 을 지정하라.
파일 전체가 정말 필요하면 서브에이전트에 넘기고 결론만 받아라." "size"
fi

# ── 2) 중복 읽기 가드 — 이 세션(서브에이전트는 저마다)에서 같은 구간을 이미 읽었으면 막는다 ──────
SF="$STATE_DIR/reads-$sid${aid:+-$aid}.tsv"
mkdir -p "$STATE_DIR" 2>/dev/null
key=$(printf '%s\t%s\t%s\t%s' "$fp" "${off:-0}" "${lim:-0}" "${pages:-0}")
# 2회까지는 봐준다 — auto-compact 로 내용이 밀려나면 한 번 더 읽는 게 정당하다.
# 3회째부터 막는다.
if [ -f "$SF" ]; then
  same=$(grep -F "$key	$mtime" "$SF" 2>/dev/null | wc -l | tr -d ' ')
  if [ "${same:-0}" -ge 2 ] 2>/dev/null; then
    deny "재읽기 차단 — ${fp##*/} 를 이 세션에서 이미 ${same}번 읽었고 파일은 그대로다.
같은 내용을 또 넣으면 남은 모든 턴에서 그만큼 재과금된다. 위 대화에서 찾거나,
꼭 필요하면 grep -n / sed -n 으로 필요한 줄만 집어라." "dup" "$same"
  fi
fi
printf '%s\t%s\n' "$key" "$mtime" >> "$SF" 2>/dev/null
exit 0
