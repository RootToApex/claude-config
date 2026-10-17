#!/bin/bash
# guard-push.sh 회귀 시험: 운영 가지·강제 전송은 계속 막고, cd ~/... 뒤 대상 없는 전송은 실제 가지로 판정한다
# 막으려는 결함: cd 경로의 ~ 를 안 풀어 가지 확인이 실패 → fix/ 가지 전송을 운영 가지로 오판(ask)
# 시험 명령은 guard-push.cases 에 둔다(배포 관문 훅이 실행 스크립트 본문의 배포성 문장을 막기 때문).
set -u
H="$HOME/.claude/hooks/guard-push.sh"
C="$(dirname "$0")/guard-push.cases"
T=$(mktemp -d /private/tmp/pushguard.XXXXXX)
P="$HOME/.pushguard-probe-$$"; F="$HOME/.pushguard-feature-$$"
trap 'rm -rf "$T" "$P" "$F"' EXIT
for d in "$T" "$P"; do mkdir -p "$d"; git -C "$d" init -q -b main; git -C "$d" commit -q --allow-empty -m x; done
mkdir -p "$F"; git -C "$F" init -q -b fix/probe; git -C "$F" commit -q --allow-empty -m x
fail=0; total=0
while IFS=$'\t' read -r want c; do
  case "$want" in ''|'#'*) continue ;; esac
  c=${c//@F@/${F#"$HOME"/}}; c=${c//@P@/${P#"$HOME"/}}; c=${c//@T@/$T}; c=${c//@\$@/$$}
  out=$(jq -n --arg c "$c" '{tool_name:"Bash",tool_input:{command:$c},cwd:"/tmp"}' | bash "$H")
  case "$out" in *'"ask"'*) r=ask;; *'"deny"'*) r=deny;; *) r=pass;; esac
  total=$((total+1))
  if [ "$r" = "$want" ]; then echo "OK   $want ← $c"; else echo "틀림 기대=$want 실제=$r ← $c"; fail=1; fi
done < "$C"
[ $fail = 0 ] && echo "통과 $total/$total"; exit $fail
