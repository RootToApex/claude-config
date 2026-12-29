#!/bin/bash
# Agent(서브에이전트) 호출 시 model 파라미터 누락을 차단한다.
# 적지 않으면 부모 모델을 그대로 물려받으므로 훅으로 막는다. 규칙은 ~/.claude/CLAUDE.md 에도 있다.
# 기본 위임처는 ~/.claude/subscription.json 이 정한다(판정은 subscription.py 한 곳).
# claude 면 예외 줄 없이 통과하고, codex 면 예외 사유 줄 `위임 예외:` 없는 Agent 호출을 막는다.
# 예외: subagent_type="fork"는 부모 모델을 강제 상속하므로 model 지정이 무시된다.

input=$(cat)

subagent_type=$(printf '%s' "$input" | jq -r '.tool_input.subagent_type // ""' 2>/dev/null)
model=$(printf '%s' "$input" | jq -r '.tool_input.model // ""' 2>/dev/null)

# fork는 model 지정 자체가 무시되는 타입 → 통과
if [ "$subagent_type" = "fork" ]; then
  exit 0
fi

if [ -z "$model" ] || [ "$model" = "null" ]; then
  cat >&2 <<'EOF'
[차단] Agent 호출에 model 파라미터가 없습니다. 작업에 맞는 모델을 명시하세요.

  수집·정리·단순 대조 (웹 조사, 파일 훑기, 형식 변환 확인)  → model: "sonnet"
  설계·리뷰·복잡한 추론 (아키텍처 판단, 코드 리뷰, 전략)    → model: "opus"
  기계적 변환 (형식만 바꾸기, 단순 추출)                    → model: "haiku"

상속에 맡기지 말고 매번 명시할 것. (예외: subagent_type="fork")
EOF
  exit 2
fi

# 도구용 내장 에이전트는 위임 예외 검사 대상이 아님
case "$subagent_type" in
  claude-code-guide|statusline-setup) exit 0 ;;
esac

# 기본 위임처 판정은 subscription.py 한 곳. claude 면 예외 줄 없이 통과한다.
worker=$(/usr/bin/python3 "$HOME/.claude/hooks/subscription.py" worker 2>/dev/null)
case "$worker" in
  claude) exit 0 ;;
  codex) ;;
  *) worker=unknown ;;
esac

# 기본 위임처가 Codex 하네스일 때 → 프롬프트에 `위임 예외:` 줄(허용 사유 포함) 필수
prompt=$(printf '%s' "$input" | jq -r '.tool_input.prompt // ""' 2>/dev/null)
# '사용자 지정'은 같은 줄에 사용자 원문 인용(따옴표)이 있어야 통과한다
exc=$(printf '%s\n' "$prompt" | grep -E '^[[:space:]]*위임 예외:')
ok=0
if printf '%s\n' "$exc" | grep -qE 'Claude 전용 도구|일꾼 접근 불가 경로|Codex 한도 바닥|다른 공급사 검사'; then
  ok=1
elif printf '%s\n' "$exc" | grep -E '사용자 지정' | grep -qE "['\"‘’“”]"; then
  ok=1
fi
if [ "$ok" -ne 1 ]; then
  if [ "$worker" = "unknown" ]; then
    echo "[주의] 구독 파일을 읽지 못해 Codex 기본 규칙으로 검사했습니다. ~/.claude/subscription.json 을 고치세요(codex: none/plus/pro, claude: none/pro/max/ultra)." >&2
  fi
  cat >&2 <<'EOF'
[차단] Claude 서브에이전트 호출에 위임 예외 사유가 없습니다.

실제 작업(조사·수정·구현·문서)은 Codex 일꾼 하네스로 보내세요.
  README: ~/Developer/projects/codex-harness/README.md
  흐름: harness.py start --request-id <새 ID> -> wait <작업 ID> (Bash run_in_background) -> result -> apply/close (--request-id·--expect-revision, 위 README 의 '작업 맡기기')

예외라면 프롬프트에 아래 형식의 줄을 쓰세요.
  위임 예외: <다섯 중 하나> (구체 사유)

  Claude 전용 도구    : 슬랙·노션·지메일·아티팩트·크롬 등 Claude 쪽 도구가 필요한 일
  일꾼 접근 불가 경로 : ~/.claude, 하네스 상태 폴더, 하네스가 없는 다른 기기 등 일꾼이 읽을 수 없는 경로가 필요한 일
  Codex 한도 바닥     : Codex 사용 한도가 소진되어 일꾼을 쓸 수 없을 때
  다른 공급사 검사   : 구현과 검사는 다른 공급사 — Codex 가 구현한 것을 Claude 가 독립 검토할 때
  사용자 지정          : 사용자가 이 일의 모델·공급사를 Claude 로 지정했거나 Codex 를 쓰지 말라고 했을 때. 날짜와 사용자 원문을 따옴표로 인용해야 통과
                       예) 위임 예외: 사용자 지정 (MM-DD 사용자 "다른 모델로 해")
EOF
  exit 2
fi

exit 0
