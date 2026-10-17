#!/bin/bash
# push·통독 게이트 — 강제 push·keep-local-only-branch push 는 deny, main push 는 ask, 큰 파일 cat 통독은 deny.
# 꼭 필요한 금지·묻기만 모았다. 그 외(일반 push·rm·reset)는 건드리지 않는다.
# 훅의 deny/ask 는 settings allow 규칙(git push * 등)과 무관하게 걸리므로 어느 세션에서도 막힌다.
# cat 통독은 60KB 를 넘는 파일만 막는다 (리다이렉트·필터 파이프 예외).
input=$(cat)
cmd=$(printf '%s' "$input" | jq -r '.tool_input.command // empty')
cwd=$(printf '%s' "$input" | jq -r '.cwd // empty')
[ -z "$cmd" ] && exit 0
deny() { printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}' "$1"; exit 0; }
ask()  { printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"ask","permissionDecisionReason":"%s"}}' "$1"; exit 0; }

# 1) git push
chunks=$(printf '%s' "$cmd" | grep -oE 'git([[:space:]]+(-C|-c|--git-dir|--work-tree)[[:space:]]+[^[:space:];&|]+|[[:space:]]+-{1,2}[^[:space:];&|]+)*[[:space:]]+push([[:space:]][^;&|]*)?')
ASK_MAIN=""
if [ -n "$chunks" ]; then
  cd_dir=$(printf '%s' "$cmd" | sed -nE 's/(^|.*[;&|][[:space:]]*)cd[[:space:]]+([^[:space:];&|]+).*/\2/p' | head -1)
  # cd ~/... 의 ~ 를 안 풀어 git -C 가 실패 → 가지 확인 불가로 main 오판(ask)하던 것. -C 와 같이 푼다
  cd_dir="${cd_dir//[\"\']/}"
  case "$cd_dir" in "~") cd_dir="$HOME" ;; "~/"*) cd_dir="$HOME/${cd_dir#\~/}" ;; esac
  case "$cd_dir" in ""|/*) ;; *) cd_dir="${cwd%/}/$cd_dir" ;; esac
  while IFS= read -r chunk; do
    [ -z "$chunk" ] && continue
    printf '%s' "$chunk" | grep -q 'keep-local-only-branch' && \
      deny "차단: chore/keep-local-only-branch 브랜치는 push 절대 금지"
    read -r -a w <<< "$chunk"
    dir="$cwd"; [ -n "$cd_dir" ] && dir="$cd_dir"
    i=1; n=${#w[@]}
    while [ $i -lt $n ] && [ "${w[$i]}" != "push" ]; do
      case "${w[$i]}" in
        -C) i=$((i+1)); d="${w[$i]//[\"\']/}"; case "$d" in "~/"*) d="$HOME/${d#\~/}" ;; esac
            case "$d" in /*) dir="$d" ;; *) dir="${dir%/}/$d" ;; esac ;;
        -c|--git-dir|--work-tree) i=$((i+1)) ;;
      esac
      i=$((i+1))
    done
    i=$((i+1))
    pos=0; need_branch=0; mainhit=0
    while [ $i -lt $n ]; do
      t="${w[$i]//[\"\']/}"; i=$((i+1))
      case "$t" in
        --force|--force=*|--force-with-lease|--force-with-lease=*|--force-if-includes) deny "강제 push 금지 — 원격 기록을 덮어씁니다." ;;
        --all|--mirror) mainhit=1 ;;
        -[!-]*) case "$t" in *f*) deny "강제 push 금지 — 원격 기록을 덮어씁니다." ;; esac ;;
        -*|[0-9]*">"*|">"*) ;;
        +*) deny "강제 push 금지 — 원격 기록을 덮어씁니다." ;;
        *) pos=$((pos+1))
           if [ $pos -ge 2 ]; then
             dst="${t##*:}"; dst="${dst#refs/heads/}"
             [ "$dst" = "main" ] && mainhit=1
             [ "$t" = "HEAD" ] && need_branch=1
           fi ;;
      esac
    done
    [ $pos -lt 2 ] && need_branch=1
    # 대상 브랜치를 안 적었거나 HEAD push — 지금 브랜치가 main 이거나 확인 불가면 묻는다
    if [ "$mainhit" = 0 ] && [ "$need_branch" = 1 ]; then
      case "$chunk" in *--all*|*--mirror*) ;; *)
        br=$(git -C "$dir" rev-parse --abbrev-ref HEAD 2>/dev/null)
        { [ -z "$br" ] || [ "$br" = "main" ]; } && mainhit=1 ;;
      esac
    fi
    [ "$mainhit" = 1 ] && ASK_MAIN=1
  done <<< "$chunks"
  [ -n "$ASK_MAIN" ] && ask "main push 확인 — main 은 운영 배포로 이어집니다. 승인하면 진행합니다."
fi

# 2) 큰 파일 통독 — Read 가드를 cat 으로 우회하는 것을 막는다.
CAT_MAX=61440   # 60KB — guard-read-size.sh 의 MAX_BYTES 와 같은 값으로 유지할 것
if printf '%s' "$cmd" | grep -qE '(^|[;&|(][[:space:]]*)cat[[:space:]]'; then
  if ! printf '%s' "$cmd" | grep -qE '>|\|[[:space:]]*(grep|head|tail|sed|awk|jq|wc|sort|uniq|cut|column|python3?|less)'; then
    cat_args=$(printf '%s' "$cmd" | grep -oE '(^|[;&|(][[:space:]]*)cat[[:space:]][^;&|)]*' \
               | sed -E 's/^[;&|([:space:]]*cat[[:space:]]+//' | tr ' ' '\n' | grep -vE '^-|^$')
    while IFS= read -r f; do
      [ -z "$f" ] && continue
      f=${f//\"/}; f=${f//\'/}
      case "$f" in "~/"*) f="$HOME/${f#\~/}" ;; esac
      [ -f "$f" ] || continue
      fsz=$(wc -c < "$f" 2>/dev/null | tr -d ' ')
      [ -z "$fsz" ] && continue
      if [ "$fsz" -gt "$CAT_MAX" ] 2>/dev/null; then
        mkdir -p "$HOME/.claude/hooks/state" 2>/dev/null
        printf '%s\t%s\t%s\t%s\t%s\t\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
          "$(printf '%s' "$input" | jq -r '.session_id // "?"')" "cat" "$f" "$fsz" \
          >> "$HOME/.claude/hooks/state/denies.tsv" 2>/dev/null
        deny "큰 파일 통독 차단 — ${f##*/} 는 $(( fsz / 1024 ))KB(약 $(( fsz / 4 / 1000 ))k 토큰)다. cat 으로 통째로 읽으면 이 세션 남은 모든 턴에서 재과금된다. grep -n 으로 위치를 찾고 sed -n 'A,Bp' 로 구간만 읽어라."
      fi
    done <<< "$cat_args"
  fi
fi

exit 0
