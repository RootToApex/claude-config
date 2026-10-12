#!/bin/bash
# SessionStart — 작업 인계 파일의 "목차만" 주입한다
#
# 왜 목차만인가: 세션은 보통 상위 폴더에서 연다.
#   cwd 로는 어느 축 얘기인지 갈리지 않는다.
#   그래서 본문을 미리 넣지 않는다 — 대화에서 축이 정해진 뒤 그 파일 하나만 읽는다.
#   목차는 ~150 토큰, 본문 4개를 다 넣으면 수천 토큰이 매 세션 낭비된다.
command -v jq >/dev/null 2>&1 || exit 0
HOOK_IN=$(cat 2>/dev/null); TP=$(jq -r '.transcript_path // empty' <<<"$HOOK_IN" 2>/dev/null)
case "$PWD" in
  "$HOME/Developer"*) ;;
  *) exit 0 ;;
esac

LIST=""
OWNER=""
# 최상위(가로지르는 주제) 먼저, 그다음 축별 폴더
for d in "$HOME/Developer/HANDOFF" "$HOME/Developer"/*/HANDOFF; do
  [ -d "$d" ] || continue
  for f in "$d"/*.md; do
    [ -f "$f" ] || continue
    name=$(basename "$f" .md)
    upd=$(stat -f "%Sm" -t "%m-%d" "$f" 2>/dev/null)
    # '지금 하는 일' 칸의 첫 내용 한 줄 — 비면 표시 안 한다
    head=$(awk '/^## 지금 하는 일/{f=1;next} /^## /{f=0} f&&NF&&!/^<!--/{print;exit}' "$f" 2>/dev/null | cut -c1-60)
    LIST="${LIST}  ${name} — ${f}  (갱신 ${upd})"
    [ -n "$head" ] && LIST="${LIST}
      └ ${head}"
    LIST="${LIST}
"
    # '④ 사용자가 정할 것' 절의 항목 첫 줄만 (항목당 1줄·120자). 옛 틀 인계(④ 없음)는 건너뛴다
    items=$(awk '/^## .*사용자가 정할 것/{f=1;next} /^## /{f=0} f&&/^- /{print}' "$f" 2>/dev/null \
      | perl -Mutf8 -CSDA -pe 's/^- //; $_=substr($_,0,120)."…\n" if length($_)>121' | sed 's/^/    · /')
    [ -n "$items" ] && OWNER="${OWNER}  [${name}]
${items}
"
  done
done
[ -z "$LIST" ] && exit 0
# 미룬 일 정본 대조 요약 — 캐시 만료면 백그라운드 갱신, 이번엔 "갱신 중"
DEFERRED_FILES=("$HOME/Developer/HANDOFF/미룬일.md")
DEFERRED=""
for df in "${DEFERRED_FILES[@]}"; do
  [ -f "$df" ] || continue
  line=$(~/Developer/projects/brain/bin/deferred-check "$df" --summary --cache 3600 --cache-only 2>/dev/null)
  if [ -z "$line" ]; then
    ( ~/Developer/projects/brain/bin/deferred-check "$df" --summary --cache 3600 >/dev/null 2>&1 & )
    line="미룬 일 $(basename "$df"): 갱신 중 (다음 세션에 표시)"
  fi
  DEFERRED="${DEFERRED}  ${line}
"
done
( ~/Developer/projects/brain/bin/brain index --embed >/dev/null 2>&1 & )  # 색인 갱신(0.3초, 백그라운드)

jq -n --arg c "[작업 인계 — 목차만. 본문은 축이 정해진 뒤에 읽어라]
지금 대화가 어느 축인지 먼저 판단하고, **그 축 파일 하나만** 읽는다. 미리 다 읽지 마라.
$LIST
${OWNER:+[사용자가 정할 것 (축별) — 각 인계 ④ 첫 줄만. 항목 없는 축은 생략]
$OWNER
}${DEFERRED:+[미룬 일 정본 — 대조 필요] 인계 갱신 때 deferred-check 출력으로 판정 (_규칙.md §2)
$DEFERRED
}규칙:
· 판단이 확정되면 그 자리에서 해당 파일 '확정된 판단' 칸에 append 한다. 세션 끝에 몰아쓰지 않는다.
· '열린 질문' 칸이 비면 세션을 끊어도 안전하다는 뜻이다.
$(~/Developer/projects/brain/bin/brain notify 2>/dev/null)
· 문서·메모리·인계·아이디어를 찾을 땐 파일을 통째로 열기 전에 ~/Developer/projects/brain/bin/brain search '<질문>' 부터 돌린다. 나온 '경로:시작줄-끝줄' 범위만 Read(offset/limit)한다.
${TP:+· 이 세션의 대화 기록 파일: $TP — 문서 갱신 검사는 brain audit --transcript 에 이 경로를 준다(--latest 는 다른 세션을 집을 수 있어 쓰지 않는다).
}· 컨텍스트가 150k 를 넘으면(상태줄 '맥락' 줄이 노랑/빨강) 인계를 적고 세션을 새로 여는 것을 먼저 제안한다." \
  '{hookSpecificOutput:{hookEventName:"SessionStart",additionalContext:$c}}'
