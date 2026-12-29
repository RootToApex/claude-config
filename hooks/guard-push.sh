#!/bin/bash
# push·통독 게이트 — 강제 push·keep-local-only-branch push 는 deny, main push 는 ask, 큰 파일 cat 통독은 deny.
# 꼭 필요한 금지·묻기만 모았다. 그 외(일반 push·rm·reset)는 건드리지 않는다.
# 훅의 deny/ask 는 settings allow 규칙(git push * 등)과 무관하게 걸리므로 어느 세션에서도 막힌다.
# cat 통독은 60KB 를 넘는 파일만 막는다 (리다이렉트·필터 파이프 예외).
input=$(cat)
# 입력을 못 읽으면(jq 없음·JSON 깨짐) 빈 명령으로 보지 않는다. jq 없이 원문에서 git push 가 보일 때만 묻는다.
ask_raw() { printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"ask","permissionDecisionReason":"%s"}}' "$1"; exit 0; }
if ! cmd=$(printf '%s' "$input" | jq -r '.tool_input.command // empty' 2>/dev/null); then
  printf '%s' "$input" | grep -qE 'git([[:space:]]+-[^;&|]*)?[[:space:]]+push([^a-zA-Z0-9_-]|$)' \
    && ask_raw "명령 내용을 읽지 못했는데 git push 가 들어 있습니다. main에 올리거나 강제로 덮어쓰는 명령이 아닌지 확인하고 허용하세요."
  exit 0
fi
cwd=$(printf '%s' "$input" | jq -r '.cwd // empty')
[ -z "$cmd" ] && exit 0
deny() { printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}' "$1"; exit 0; }
ask()  { jq -nc --arg r "$1" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"ask",permissionDecisionReason:$r}}' 2>/dev/null || ask_raw "main에 올리는 명령입니다. 내용을 확인하고 허용하세요."; exit 0; }

# main 확인 창에 보일 글: 어느 저장소에 어떤 커밋이 올라가는지. 원격에 묻지 않고 마지막으로 받은 상태와 견준다.
main_reason() { # 저장소 폴더, 명령에 적은 원격(비면 git 이 고르는 기본 원격), 올릴 커밋(비면 main 삭제), 종류(all|unknown|빈 값), 명령 안에서 옮겨 간 가지
  local r="$2" br="$5" url name count
  if [ -z "$r" ]; then
    [ -z "$br" ] && br=$(git -C "$1" rev-parse --abbrev-ref HEAD 2>/dev/null)
    r=$(git -C "$1" config "branch.$br.pushRemote" 2>/dev/null || git -C "$1" config remote.pushDefault 2>/dev/null \
      || git -C "$1" config "branch.$br.remote" 2>/dev/null || echo origin)
  fi
  if ! url=$(git -C "$1" remote get-url --push "$r" 2>/dev/null); then
    case "$r" in *'$'*|*'`'*) ;; *[:/]*) url="$r" ;; esac   # 원격 자리에 주소를 바로 적은 경우
  fi
  # 주소에 든 계정·토큰은 보이지 않게 먼저 지운다
  name=$(printf '%s' "$url" | sed -E 's#^([a-zA-Z+]+://)[^/]*@#\1#; s#/+$##; s#\.git$##; s#^.*[:/]([^/:]+/[^/:]+)$#\1#')
  case "$4" in
    unknown) printf 'main에 올리는 명령인지 확인하지 못했습니다\n저장소: %s\n지금 가지를 읽을 수 없어 묻습니다. main이 아니면 허용해도 됩니다.' "${name:-확인하지 못함}"; return ;;
    all) printf 'main까지 모든 가지 올리기 확인\n' ;;
    *) [ -z "$3" ] && { printf '원격의 main 가지 삭제 확인\n저장소: %s\n허용하면 원격에서 main 가지가 지워집니다.' "${name:-확인하지 못함}"; return; }
       printf 'main에 올리기 확인\n' ;;
  esac
  printf '저장소: %s\n%s새로 올라갈 커밋: ' "${name:-확인하지 못함}" "${4:+main에 }"
  if count=$(git -C "$1" rev-list --count "refs/remotes/$r/main..$3" -- 2>/dev/null); then
    if [ "$count" = 0 ]; then printf '없음(마지막으로 받아 온 원격 main 기준)\n'; else printf '%s개\n' "$count"; fi
    git -C "$1" log -5 --no-show-signature --format='· %s' "refs/remotes/$r/main..$3" -- 2>/dev/null
    [ "$count" -gt 5 ] && printf '· 그 밖에 %s개\n' "$((count-5))"
  else
    printf '확인하지 못함\n'
  fi
  printf '%s' "$cmd" | grep -qE 'git[[:space:]]([^;&|]*[[:space:]])?(commit|merge|pull|rebase|cherry-pick|revert|am|fetch|checkout|switch|reset)([[:space:]]|$)' \
    && printf '이 명령이 올리기 전에 새로 만들거나 바꾸는 커밋은 위에 반영되지 않았습니다.\n'
  printf 'main에 배포가 연결된 저장소면 배포까지 시작됩니다.'
}

# 1) git push
# 명령은 shell_commands.py 가 읽는다. 실행되지 않는 글(파일에 쓰는 글, echo·grep 인자, 커밋 메시지)의 push 와 연습 push(--dry-run)는 오지 않는다.
# 다른 언어의 코드 글에서만 찾은 push 는 묻지 않고 막는다. 예문인 때가 많은데, 확인 창은 누를 때까지 작업을 세운다.
ASK_MAIN=""
FORBIDDEN="차단: chore/keep-local-only-branch 브랜치는 push 절대 금지"
case "$cmd" in *push*)
  read_ok=""
  while IFS= read -r -d '' dir; do
    [ -z "$dir" ] && { read_ok=1; break; }
    # 명령 안에서 옮겨 간 가지(안 옮겼으면 빈 값), 그때의 HEAD 를 지금 가리키는 이름, 코드 글이면 1, 인자 수
    IFS= read -r -d '' moved && IFS= read -r -d '' head && IFS= read -r -d '' code && IFS= read -r -d '' n || break
    w=(); while [ ${#w[@]} -lt "$n" ] && IFS= read -r -d '' t; do w+=("$t"); done
    i=0
    case "${w[*]}" in *keep-local-only-branch*) deny "$FORBIDDEN" ;; esac
    pos=0; need_branch=0; mainhit=0; from_head=0; remote=""; src="$head"; kind=""; del=0
    while [ $i -lt $n ]; do
      t="${w[$i]}"; i=$((i+1))
      case "$t" in
        --force|--force=*|--force-with-lease|--force-with-lease=*|--force-if-includes) deny "강제 push 금지 — 원격 기록을 덮어씁니다." ;;
        --mirror) deny "차단: --mirror 는 원격 가지를 강제로 맞추고, 로컬에 없는 원격 가지를 지웁니다." ;;
        --all|--branches) mainhit=1; kind=all; src=refs/heads/main ;;
        --delete|-d) del=1 ;;
        --repo=*) remote="${remote:-${t#--repo=}}" ;;
        --repo) remote="${remote:-${w[$i]}}"; i=$((i+1)) ;;
        -o|--push-option|--receive-pack|--exec|">"|">>"|[0-9]">"|[0-9]">>") i=$((i+1)) ;;   # 옵션 값·(글 속 push 의) 출력 파일을 원격·가지로 세지 않는다
        -[!-]*) case "$t" in *f*) deny "강제 push 금지 — 원격 기록을 덮어씁니다." ;; esac ;;
        -*|[0-9]*">"*|">"*) ;;
        +*) deny "강제 push 금지 — 원격 기록을 덮어씁니다." ;;
        *) pos=$((pos+1))
           [ $pos = 1 ] && remote="$t"
           if [ $pos -ge 2 ]; then
             dst="${t##*:}"; dst="${dst#refs/heads/}"
             [ "$dst" = "main" ] && { mainhit=1; [ -z "$kind" ] && src="${t%%:*}"; case "$src" in HEAD*) src="$head${src#HEAD}" ;; @) src="$head" ;; esac; [ "$del" = 1 ] && src=""; }
             case "$t" in HEAD|@) need_branch=1 ;; HEAD*|@*) from_head=1 ;; esac
           fi ;;
      esac
    done
    [ $pos -lt 2 ] && need_branch=1
    # 금지 가지를 체크아웃한 채 대상을 안 적거나 HEAD 로 적어도 이름을 적은 것과 같다
    if [ "$need_branch" = 1 ] || [ "$from_head" = 1 ]; then
      br="${moved:-$(git -C "$dir" rev-parse --abbrev-ref HEAD 2>/dev/null)}"
      case "$br" in *keep-local-only-branch*) deny "$FORBIDDEN" ;; esac
    fi
    # 대상 브랜치를 안 적었거나 HEAD push — 지금 브랜치가 main 이거나 확인 불가면 묻는다
    if [ "$mainhit" = 0 ] && [ "$need_branch" = 1 ]; then
      [ -z "$br" ] && { mainhit=1; kind=unknown; }
      [ "$br" = "main" ] && mainhit=1
    fi
    if [ "$mainhit" = 1 ]; then
      [ "$code" = 1 ] && deny "실행하지 않았습니다. 파이썬 같은 다른 언어의 코드 글 안에 main에 올릴 수 있는 git push 가 있습니다. 고치는 법: 예문이면 파일에 적어 두고 그 파일을 실행합니다. 정말 올릴 것이면 git 명령으로 직접 실행합니다."
      why=$(main_reason "$dir" "$remote" "$src" "$kind" "$moved")
      case "$ASK_MAIN" in *"$why"*) ;; *) ASK_MAIN="${ASK_MAIN:+$ASK_MAIN

}$why" ;; esac
    fi
  done < <(/usr/bin/python3 "${BASH_SOURCE[0]%/*}/shell_commands.py" push "$cmd" "$cwd" 2>/dev/null)
  [ -z "$read_ok" ] && printf '%s' "$cmd" | grep -qE 'git([[:space:]]+-[^;&|]*)?[[:space:]]+push([^a-zA-Z0-9_-]|$)' \
    && ask_raw "push 명령을 해석하지 못했습니다(shell_commands.py 오류). main에 올리거나 강제로 덮어쓰는 명령이 아닌지 확인하고 허용하세요."
  [ -n "$ASK_MAIN" ] && ask "$ASK_MAIN" ;;
esac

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
