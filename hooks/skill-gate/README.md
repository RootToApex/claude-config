# 두 스킬 호출 관찰 훅

Python 3.9 표준 라이브러리만 사용한다. 기본값은 `observe`다. 관찰 모드는 안내와 기록만 남기며 도구와 Stop을 차단하지 않는다. 실제 사용자 요청마다 명시적인 Skill 호출 성공을 새로 관찰하는 정책이다. 이전 턴의 호출이나 이미 문맥에 남은 스킬 본문을 이번 턴의 호출 증거로 세지 않는다.

이 폴더를 만들었다고 설치되는 것은 아니다. 실제 `~/.claude`나 기존 설정은 변경하지 않는다.

## 설정

같은 폴더의 `config.json` 하나로 모드와 대상 스킬을 정한다.

```json
{
  "mode": "observe",
  "skills": {
    "answer-intent": true,
    "verification-before-completion": true
  }
}
```

강제 모드는 `mode`를 `enforce`로 바꾼다. 스킬별 `false`는 안내와 차단 대상에서 제외한다. 설정 변경은 새 실제 사용자 턴부터 적용하는 것을 기준으로 한다. `SKILL_GATE_CONFIG`로 설정 파일 경로를 바꿀 수 있다. 설정 파일이 없으면 observe와 두 스킬 켜기를 사용하며, 잘못된 설정은 오류를 기록하고 통과한다.

먼저 약 30턴을 observe로 운영하고 사람이 누락과 오탐을 대조하는 것이 설계안의 도입 순서다. 30턴은 측정 결과나 충분성 보장이 아니다.

## settings.json 등록 예시

`/absolute/project`를 실제 프로젝트의 절대경로로 바꾼다. 해석기는 네 명령 모두 **`/usr/bin/python3`**다. 아래 조각을 기존 이벤트 배열에 합친다. 기존 Stop 훅은 보존한다. 한국어 훅은 함께 등록하는 모양만 보였으며, 이미 있다면 중복 등록하지 않는다.

```json
{
  "hooks": {
    "UserPromptSubmit": [
      {
        "hooks": [
          {"type": "command", "command": "/usr/bin/python3 /absolute/project/hooks/skill-gate/prompt_hint.py"}
        ]
      }
    ],
    "PreToolUse": [
      {
        "matcher": "*",
        "hooks": [
          {"type": "command", "command": "/usr/bin/python3 /absolute/project/hooks/skill-gate/pretool_gate.py"}
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Skill",
        "hooks": [
          {"type": "command", "command": "/usr/bin/python3 /absolute/project/hooks/skill-gate/observe_skill.py"}
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {"type": "command", "command": "/usr/bin/python3 /absolute/project/hooks/guard-korean-reply.py"},
          {"type": "command", "command": "/usr/bin/python3 /absolute/project/hooks/skill-gate/stop_check.py"}
        ]
      }
    ]
  }
}
```

두 Stop 훅은 서로의 파일이나 실행 결과를 읽지 않는다. 실행 순서도 기대하지 않는다. `stop_check.py`는 자기 상태로 턴당 한 번만 block하고, 공통 입력의 `stop_hook_active`가 참이면 다른 훅이 재시켰더라도 다시 막지 않는다. 이때 누락 재평가와 기록은 계속한다. 따라서 이미 보인 답변이나 모든 누락의 교정을 보장하지는 않는다.

## 이벤트 계약과 판정 범위

| 이벤트 | 읽는 주요 입력 | 동작 |
| --- | --- | --- |
| UserPromptSubmit | `session_id`, `prompt` | 이번 실제 요청의 필요 스킬을 상태에 적고 짧은 `additionalContext`를 전달한다. |
| PreToolUse | `session_id`, `tool_name` | answer-intent가 확실히 필요한데 성공 호출이 없을 때 enforce에서 실질 도구를 deny한다. Skill은 항상 허용한다. |
| PostToolUse | `session_id`, `tool_name`, `tool_input.skill`, `tool_response` | 대상 스킬의 호출과 성공/실패/불명을 기록한다. |
| Stop | `session_id`, `last_assistant_message`, `stop_hook_active` | 최신 답변의 긍정 완료 주장과 필요한 스킬 누락을 판정한다. enforce에서 턴당 한 번만 block한다. |

`prompt`가 최신 요청의 유일한 출처다. transcript를 열거나 과거 사용자 메시지로 대체하지 않는다. 세션 ID는 영문·숫자·밑줄·하이픈 1~128자만 받는다. 입력 모양이나 턴 경계를 알 수 없으면 unknown을 기록하고 통과한다.

`<task-notification>`, `[SYSTEM NOTIFICATION]`, `Stop hook feedback`, `<stop-hook-feedback>`, `<system-notification>`으로 시작하는 알림은 턴을 만들거나 기존 턴의 호출·재시도 예산을 초기화하지 않는다. 코드 블록·인라인 코드·URL·줄 인용과 출처가 명시된 자료 인용은 판정에서 구분한다. 사용자 자신의 질문을 감싼 따옴표는 무조건 제거하지 않는다.

비교·추천·설명·정리·반박·구현 범위 요청은 answer-intent 대상이다. 현재 버전 하나 질문, 이 줄의 foo를 bar로 바꾸는 지정 잔손질은 예외다. 불확실한 표현은 unknown이며 강제 차단하지 않는다. 검증 요청은 사실 하나 예외와 별도로 verification 대상이다.

Stop은 실제 코드·설정·테스트 등에 대한 성공 주장을 대상으로 한다. 실패·미검증·미래 계획·진행 보고·예시·번역·단순 조사 보고 작성 완료는 성공 주장으로 세지 않는다. 부정어가 있어도 “테스트는 안 돌렸지만 수정은 끝났습니다”의 뒷절은 별도로 본다. 검사가 금지되거나 불가해 미검증으로 보고하면 verification 호출 누락은 기록하되 그것 때문에 차단하지 않는다. answer-intent 누락은 별도다.

실질 도구는 Skill과 `AskUserQuestion`, `TodoWrite`, `TaskCreate`, `TaskUpdate`, `TaskGet`, `TaskList`, `EnterPlanMode`, `ExitPlanMode`를 제외한 모든 도구다. Read·검색·Bash·쓰기·웹·Agent·MCP와 새 도구 이름도 포함한다. 관찰 중 실질 도구가 먼저 사용됐다면 뒤늦은 Skill 성공으로 선행 순서 위반을 지우지 않는다.

대상 스킬의 정규 이름 및 `package:answer-intent` 같은 콜론 접두어를 인정한다. 다른 이름이나 단순 본문 언급·SKILL.md Read는 성공 호출로 인정하지 않는다. 성공 판정은 이벤트 또는 `tool_response` 객체의 `success: true` 또는 `status: success|completed|ok`를 사용한다. 명시 오류(`is_error`, `isError`, `error`, `success: false`, `status: failed|error|denied|cancelled`)가 우선한다. 그 외 결과는 불명이며 관문을 통과한다. 응답 본문을 문자열 검색해 성공을 추측하지 않는다.

실제 Claude Code 버전의 입력·성공 필드·스킬 이름·실행 중 내부 도구 순서는 아직 현장에서 확인하지 않았다. PostToolUse까지 오지 않은 실패는 성공으로 기록되지 않는다. 일반 자연어 의미나 붙여넣은 자료의 경계를 완전히 알아내는 분류기는 아니다.

## 상태와 개인정보

기본 위치는 `~/.local/state/skill-gate/<session_id>.json`과 같은 이름의 `.jsonl`이다. `SKILL_GATE_STATE_DIR`로 폴더를 바꾼다. 상태에는 현재 사용자 턴 ID·순번, 판정과 고정 사유 코드, 스킬 성공/불명, 작업 시작·순서 위반·Stop 차단 여부만 저장한다. 새 실제 요청은 같은 세션의 현재 상태를 초기화하고 과거 사건은 jsonl에 남긴다.

로그 사건은 판정, 호출 결과, 차단했을 조건과 실제 차단, Stop 누락/불명/교정 결과, 무시한 알림, 오류다. 사용자 본문·도구 인수·도구 응답 본문·답변·transcript·경로를 복제하지 않는다. 오류도 입력이 섞일 수 있는 예외 메시지 대신 단계와 예외 유형만 남긴다. 알 수 없는 스킬 이름은 원문을 저장하지 않는다.

파일은 새로 만들 때 0600, 상태 폴더는 0700을 요청한다. 세션별 잠금과 원자적 교체로 동시 Stop의 중복 차단을 막는다. 상태 손상은 덮어쓰지 않고 `hook_error`를 남긴 뒤 통과한다. 복구 전에는 해당 세션을 강제하지 않는다. 세션 ID조차 없으면 `_errors.jsonl`에 기록한다. 로그를 쓸 수 없으면 고정된 오류 한 줄을 stderr에 쓰고 통과한다.

**Skill 호출 성공은 실제 테스트 통과 증거가 아니다.** 이 훅은 호출 준수와 순서만 관찰하며, 마지막 변경 이후 실제 검사가 성공했는지 판정하거나 임의의 검사를 실행하지 않는다. 실제 검증 출력과 성공 주장의 일치는 별도로 확인해야 한다.

## 관찰 결과 집계

```sh
/usr/bin/python3 /absolute/project/hooks/skill-gate/report.py
/usr/bin/python3 /absolute/project/hooks/skill-gate/report.py --state-dir /absolute/isolated/state
```

집계는 jsonl만 읽으며 파일을 바꾸지 않는다.

- `턴_수`: 실제 사용자 요청으로 생성된 고유 턴 수.
- `필요_판정_수`: prompt 또는 Stop에서 필요하다고 판정한 고유 (턴, 스킬) 수.
- `호출_수`: 대상 스킬 호출 사건 수. 실패·불명도 포함한다. 성공·불명 수는 따로 출력한다.
- `누락_수`: 각 턴의 마지막 Stop에서 명확히 성공 호출이 빠진 스킬 수. 재시도로 중복 계산하지 않으며 불명은 누락으로 세지 않는다. 미검증 보고로 허용된 누락도 포함한다.
- `차단_수`: 실제 PreToolUse deny와 Stop block 사건 수. observe의 차단했을 조건은 포함하지 않는다.
- `선행_순서_위반_턴_수`, `종료_미관측_턴_수`, `오류_수`: 늦은 호출·미완료 표본·신뢰 한계를 구분한다.

이 숫자는 기계 판정이며 사람이 확인한 오탐률·미탐률이 아니다. 턴 순번·시각·판정 사유·차단했을 조건을 기존 대화와 사람이 대조해야 '빠진 경우/잘못 걸린 경우'를 셀 수 있다. 이 도구는 그 대화를 읽거나 별도 복제하지 않는다.

## 시험

프로젝트 루트에서 지시된 명령 그대로 실행한다.

```sh
/usr/bin/python3 -m unittest discover -s hooks/skill-gate/tests -t .
```

시험은 판정 예시와 관찰 모드 비차단, 강제 모드 도구 차단/Skill 허용, Stop 재진입·동시 실행, 알림·세션·턴 분리, 설정·상태 손상, 개인정보 비복제, 집계를 검사한다. 임시 상태·설정과 해석기 캐시는 격리 작업 폴더의 `.harness-tmp/skill-gate-test-*` 안에 두고 정리한다. 실제 홈 상태나 Claude 설정은 사용하지 않는다.
