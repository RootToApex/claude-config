#!/bin/bash
# guard-read-size.sh 시험 — 이 시험 옆의 훅을 실행하고, 읽기 기록은 임시 홈 아래에만 쓴다.
# 다른 훅을 대보려면 GUARD_READ 에 경로를 준다.
set -u
D=$(cd "$(dirname "$0")" && pwd)
H="${GUARD_READ:-$D/../guard-read-size.sh}"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
echo hello > "$T/small.txt"; echo other > "$T/other.txt"; head -c 70000 /dev/zero | tr '\0' a > "$T/big.txt"
fail=0; total=0
check() { # 이름 기대 세션 서브에이전트 agent_type 파일 [limit] [pages]
  local out r=pass
  out=$(jq -n --arg s "$3" --arg a "$4" --arg y "$5" --arg f "$6" --arg l "${7:-}" --arg p "${8:-}" \
    '{session_id:$s,tool_name:"Read",tool_input:({file_path:$f} + if $l=="" then {} else {limit:($l|tonumber)} end + if $p=="" then {} else {pages:$p} end)}
     + (if $a=="" then {} else {agent_id:$a} end) + (if $y=="" then {} else {agent_type:$y} end)' \
    | HOME="$T/home" /bin/bash "$H")
  case "$out" in *'"deny"'*) r=deny ;; ?*) r="모르는 출력" ;; esac
  total=$((total+1))
  if [ "$r" = "$2" ]; then echo "OK   $1 -> $r"; else echo "틀림 $1 기대=$2 실제=$r"; fail=1; fi
}
S="$T/small.txt"
check "본 세션 1번째" pass s1 "" "" "$S"
check "본 세션 2번째" pass s1 "" "" "$S"
check "본 세션 3번째" deny s1 "" "" "$S"
check "서브에이전트 가 1번째(본 세션이 이미 다 씀)" pass s1 aaa Explore "$S"
check "서브에이전트 가 2번째" pass s1 aaa Explore "$S"
check "서브에이전트 가 3번째" deny s1 aaa Explore "$S"
check "서브에이전트 나 1번째" pass s1 bbb Explore "$S"
check "다른 파일은 따로 셈" pass s1 aaa Explore "$T/other.txt"
check "다른 본 세션은 따로 셈" pass s2 "" "" "$S"
# --agent 로 연 본 세션에는 agent_type 만 온다. 본 세션으로 센다
check "agent_type 만 있으면 본 세션과 함께 셈" deny s1 "" reviewer "$S"
check "큰 파일 통독" deny s3 "" "" "$T/big.txt"
check "큰 파일 통독(서브에이전트)" deny s3 aaa Explore "$T/big.txt"
check "큰 파일 구간 읽기" pass s3 "" "" "$T/big.txt" 10
P="$T/책.pdf"; head -c 70000 /dev/zero > "$P"
for p in 1-5 6-10 11-15 1-5; do check "PDF $p 쪽" pass s4 "" "" "$P" "" "$p"; done
check "PDF 같은 쪽 3번째" deny s4 "" "" "$P" "" "1-5"
check "PDF 다른 쪽은 계속 읽음" pass s4 "" "" "$P" "" "6-10"
echo changed-longer > "$S"; touch -t 203001010000 "$S"
check "파일이 바뀌면 다시 읽을 수 있음" pass s1 aaa Explore "$S"
check "경로 글자가 든 식별값은 폴더를 벗어나지 않음" pass s1 ../../x Explore "$S"
[ -z "$(find "$T" -name '*.tsv' ! -path "$T/home"/".claude/hooks/state/*")" ] || { echo "틀림 기록 위치"; fail=1; }
[ $fail = 0 ] && echo "통과 $total/$total"; exit $fail
