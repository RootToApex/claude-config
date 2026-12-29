#!/bin/bash
# guard-push.sh 회귀 시험: 운영 가지·강제 전송은 계속 막고, cd ~/... 뒤 대상 없는 전송은 실제 가지로 판정한다
# 막으려는 결함: cd 경로의 ~ 를 안 풀어 가지 확인이 실패 → fix/ 가지 전송을 운영 가지로 오판(ask)
# 시험 명령은 guard-push.cases 에 둔다(배포 관문 훅이 실행 스크립트 본문의 배포성 문장을 막기 때문).
# 이 시험 옆의 훅을 실행하고, 가짜 홈·저장소는 모두 임시 폴더 아래에 둔다. 다른 훅을 대보려면 GUARD_PUSH 에 경로를 준다.
set -u
D=$(cd "$(dirname "$0")" && pwd)
H="${GUARD_PUSH:-$D/../guard-push.sh}"
C="$D/guard-push.cases"
T=$(mktemp -d /private/tmp/pushguard.XXXXXX); TH="$T/home"
trap 'rm -rf "$T"' EXIT
mk() { mkdir -p "$1"; git -C "$1" init -q -b "$2"; git -C "$1" commit -q --allow-empty -m x; }
mk "$T" main; mk "$TH/probe" main; mk "$TH/feature" fix/probe; mk "$TH/banned" chore/keep-local-only-branch
# 원격이 있는 저장소: 마지막으로 받은 원격보다 커밋 7개 앞섬
R="$TH/shop"; mk "$R" main
git -C "$R" remote add origin https://github.com/acme/shop.git
git -C "$R" remote add backup https://user:secret-token@example.test/solo.git
git -C "$R" update-ref refs/remotes/origin/main HEAD
git -C "$R" branch same
for n in 1 2 3 4 5; do git -C "$R" commit -q --allow-empty -m "커밋 $n"; done
git -C "$R" commit -q --allow-empty -m '따옴표 "안" '\''밖'\'' \n 100% $HOME'
git -C "$R" commit -q --allow-empty -m $'feat: 한글 제목\n\n본문은 안 보인다'
# 지금은 dev 이고, 원격보다 커밋 2개 앞선 main 과 금지 가지가 따로 있는 저장소
M="$TH/both"; mk "$M" main; git -C "$M" remote add origin https://github.com/acme/both.git
git -C "$M" update-ref refs/remotes/origin/main HEAD; git -C "$M" branch dev; git -C "$M" branch chore/keep-local-only-branch
for n in 1 2; do git -C "$M" commit -q --allow-empty -m "main 커밋 $n"; done
git -C "$M" switch -q dev
fail=0; total=0
result() { # 기대 실제 이름
  total=$((total+1))
  if [ "$2" = "$1" ]; then echo "OK   $1 ← $3"; else echo "틀림 기대=$1 실제=$2 ← $3"; fail=1; fi
}
verdict() { case "$1" in *'"ask"'*) echo ask;; *'"deny"'*) echo deny;; '') echo pass;; *) echo "모르는 출력";; esac; }
raw() { printf '%s' "$1" | HOME="$TH" PATH="${2:-$PATH}" /bin/bash "$H" 2>/dev/null; } # 입력 원문, 훅이 쓸 PATH
json() { jq -n --arg c "$1" '{tool_name:"Bash",tool_input:{command:$c},cwd:"/tmp"}'; }
while IFS=$'\t' read -r want c texts; do
  case "$want" in ''|'#'*) continue ;; esac
  c=${c//@F@/feature}; c=${c//@P@/probe}; c=${c//@B@/banned}; c=${c//@R@/shop}; c=${c//@M@/both}; c=${c//@T@/$T}; c=${c//@\$@/$$}; c=${c//@N@/$'\n'}
  out=$(raw "$(json "$c")")
  result "$want" "$(verdict "$out")" "$c"
  [ -z "$texts" ] && continue
  reason=$(printf '%s' "$out" | jq -r '.hookSpecificOutput.permissionDecisionReason')
  while IFS= read -r x; do
    case "$x" in !*) want=없음; x="${x#!}" ;; *) want=있음 ;; esac
    case "$reason" in *"$x"*) got=있음 ;; *) got=없음 ;; esac
    result "$want" "$got" "  문구 '$x' — $c"
  done <<< "${texts//¦/$'\n'}"
done < "$C"

# 입력을 못 읽는 경우: jq 가 없는 PATH, 깨진 JSON
mkdir "$T/bin"; for b in cat grep sed git head tr wc; do ln -s "$(type -P $b)" "$T/bin/$b"; done
out=$(raw "$(json 'git push origin x')" "$T/bin"); result ask "$(verdict "$out")" "jq 없음: 전송 명령"
printf '%s' "$out" | jq -e .hookSpecificOutput >/dev/null 2>&1; result 0 $? "jq 없음: 응답이 올바른 JSON"
result ask "$(verdict "$(raw "$(json 'git -C "/a b" push')" "$T/bin")")" "jq 없음: 폴더를 적은 전송"
result pass "$(verdict "$(raw "$(json 'ls -la')" "$T/bin")")" "jq 없음: 관계없는 명령"
result pass "$(verdict "$(raw "$(json 'git stash push')" "$T/bin")")" "jq 없음: stash"
result ask "$(verdict "$(raw '{"tool_input":{"command":"git push origin x')")" "깨진 JSON: 전송 명령"
result pass "$(verdict "$(raw '{"tool_input":{"command":"ls')")" "깨진 JSON: 관계없는 명령"
result pass "$(verdict "$(raw '{"tool_input":{"command":""},"note":"git push"}')")" "정상인 빈 명령"
# 해석기가 없으면 push 가 든 명령만 묻는다
cp "$H" "$T/alone.sh"; H="$T/alone.sh"
result ask "$(verdict "$(raw "$(json 'git push origin x')")")" "해석기 없음: 전송 명령"
result pass "$(verdict "$(raw "$(json 'ls -la')")")" "해석기 없음: 관계없는 명령"
[ $fail = 0 ] && echo "통과 $total/$total"; exit $fail
