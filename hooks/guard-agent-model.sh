#!/bin/bash
# Agent(서브에이전트) 호출 시 model 파라미터 누락을 차단한다.
# 적지 않으면 부모 모델을 그대로 물려받으므로 훅으로 막는다. 규칙은 ~/.claude/CLAUDE.md 에도 있다.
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

exit 0
