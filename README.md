# claude-config

Claude Code 전역 설정 폴더(`~/.claude`)에서 규칙·훅·스킬만 추린 저장소다.
글로 적은 규칙(`CLAUDE.md`), 도구 호출을 검사하는 훅(`hooks/`), 상황별 작업 절차(`skills/`), 훅을 등록하는 `settings.json` 이 들어 있다.

**하지 않는 것**

- 설치 스크립트가 없다. 필요한 훅과 스킬을 골라 직접 복사한다.
- **`settings.json` 은 그대로 쓸 수 없다.** 다른 컴퓨터의 절대 경로와 이 저장소에 없는 스크립트를 가리켜서, 그대로 복사하면 입력과 도구 호출이 막힌다([먼저 바꿀 값](#먼저-바꿀-값)).
- 훅은 실수를 줄이는 장치이지 보안 경계가 아니다. 명령을 글자로 보고 판정하므로 모양이 다른 명령은 놓치고, 문서 본문에 적힌 명령을 막기도 한다.

[첫 확인](#첫-확인) · [가져다 쓰기](#가져다-쓰기) · [훅](#훅) · [스킬](#스킬) · [작동 방식](#작동-방식) · [시험](#시험) · [빠진 것](#빠진-것)

| 자리 | 내용 |
| --- | --- |
| `CLAUDE.md` | 모든 프로젝트에 적용하는 행동 원칙. 묻는 기준, 확인하고 말하기, 위임, git 규칙 |
| `settings.json` | 권한 규칙, 훅 등록, 상태줄, 플러그인, 모델 |
| `hooks/` | 훅 스크립트와 시험(`hooks/tests/`), 스킬 호출 관찰 훅(`hooks/skill-gate/`) |
| `skills/` | 스킬 13개. 폴더마다 `SKILL.md` 와 필요한 참고 자료·스크립트 |

## 첫 확인

macOS, `bash`, `jq`, `git`, `/usr/bin/python3`(3.9 이상)가 필요하다. PR 합치기 검사는 `gh` 도 쓴다.
훅은 표준 입력으로 JSON 을 받는 스크립트라서 설치하지 않고 돌려 볼 수 있다. 저장소 최상위에서 실행한다.

```sh
echo '{"tool_input":{"subagent_type":"Explore"}}' | bash hooks/guard-agent-model.sh; echo "종료 코드 $?"
```

`[차단] Agent 호출에 model 파라미터가 없습니다.` 로 시작하는 안내와 `종료 코드 2` 가 나오면 된다. 이 명령은 파일을 바꾸지 않는다.

## 가져다 쓰기

`~/.claude` 를 통째로 덮지 말고 하나씩 옮긴다.

1. 훅 파일을 `~/.claude/hooks/` 에 복사한다. `guard-git.py` 는 `shell_commands.py` 와 함께, `skill-gate` 는 폴더째 옮긴다.
2. 자기 `~/.claude/settings.json` 의 `hooks` 에 등록을 더한다. 이벤트와 matcher 는 이 저장소의 `settings.json` 에서 같은 훅을 찾아 따른다.

   ```json
   {
     "hooks": {
       "PreToolUse": [
         {
           "matcher": "Bash",
           "hooks": [
             { "type": "command", "command": "/bin/bash \"$HOME/.claude/hooks/guard-push.sh\"" }
           ]
         }
       ]
     }
   }
   ```

3. 스킬은 폴더째 `~/.claude/skills/` 에 복사한다.
4. `CLAUDE.md` 는 필요한 절만 자기 파일에 옮긴다. 그 절에 나오는 스킬과 훅도 함께 가져온다.

### 먼저 바꿀 값

| 어디 | 바꿀 것 |
| --- | --- |
| `settings.json` 의 모든 `/Users/dev/…` | 자기 홈 경로 |
| `settings.json` 의 [빠진 것](#빠진-것) 등록 | 지운다. **없는 Python 파일을 부르면 종료 코드가 2 이고, Claude Code 는 이것을 막으라는 뜻으로 읽는다** |
| `settings.json` 의 `permissions.allow` | `python3` 명령을 묻지 않고 허용한다. 원하지 않으면 뺀다 |
| `settings.json` 의 `cleanupPeriodDays`, `model`, `theme`, `enabledPlugins` | 개인 취향 값이다 |
| `hooks/guard-git.py` 의 `is_team_repo()` | 자기 GitHub 소유자 이름(소문자). 그대로 두면 자기 GitHub 저장소가 팀 저장소로 분류돼 커밋·브랜치 형식 검사를 건너뛴다 |
| `hooks/guard-push.sh` 의 `keep-local-only-branch` | 절대 올리면 안 되는 자기 브랜치 이름. 없으면 그 검사를 뺀다 |
| `hooks/guard-agent-model.sh` | 별도 작업 하네스를 쓰지 않으면 `위임 예외:` 줄 검사를 뺀다. 그대로 두면 `model` 을 적어도 막힌다 |
| `hooks/handoff-index.sh` | `~/Developer` 와 검색 도구 경로 |

## 훅

**막기**는 호출을 거절하고 사유를 Claude 에게 돌려준다. **묻기**는 사용자에게 확인 창을 띄운다. **알리기**는 막지 않고 안내만 넣는다.

### 등록된 훅

시험 칸의 파일은 `hooks/tests/` 아래에 있다. "없음"은 이 저장소에 자동 시험이 없다는 뜻이다.

| 훅 | 걸리는 때 | 결과 | 시험 |
| --- | --- | --- | --- |
| `guard-push.sh` | Bash: push, `cat` | 막기: 강제 push, 지정한 브랜치 push, 60KB 넘는 파일을 `cat` 으로 통째로 읽기<br>묻기: `main` push, 현재 브랜치를 확인할 수 없는 push | `guard-push.test.sh`(push 만) |
| `guard-git.py` | Bash: 브랜치, 커밋, merge, push, `gh pr` | 막기: 브랜치 이름과 기준, 커밋 메시지 형식, 빌드 산출물, 비밀값과 내부 IP, 시험 없는 `feat`·`fix`, 여러 영역에 걸친 커밋<br>묻기: `main` merge, 대상이 `main` 이거나 확인되지 않는 PR, 시험을 끄는 커밋 | `test_guard_git.py` |
| `guard-commit-trailers.sh` | Bash: `git commit`, `gh pr create`·`edit` | 막기: AI 서명, 모델 이름, 세션 링크 | 없음 |
| `guard-agent-model.sh` | Agent | 막기: `model` 이나 위임 사유 줄이 없는 호출. `fork` 는 통과 | 없음 |
| `guard-read-size.sh` | Read | 막기: 구간 없이 60KB 넘는 파일 읽기, 안 바뀐 파일의 같은 구간을 세 번째 읽기 | 없음 |
| `guard-migration.py` | Write·Edit | 막기: 이미 커밋된 DB 마이그레이션 수정 | `test_guard_git.py` |
| `guard-memory-overwrite.py` | Write | 막기: 이미 있는 메모리 파일을 통째로 다시 쓰기 | `test_guard_memory_overwrite.py` |
| `warn-edit.py` | Write·Edit 뒤 | 알리기: mermaid 테마 선언 누락, 그림 없는 `docs/sa/` 문서 | `test_guard_git.py` |
| `guard-korean-reply.py` | 답변을 끝낼 때 | 막기: 영어 위주 답변을 한 번 되돌려 한국어로 다시 쓰게 한다 | `guard-korean-reply.test.sh` |
| `handoff-index.sh` | 세션 시작 | 알리기: 기록과 문서를 찾는 방법 | 없음 |
| `skill-gate/` | 입력, 모든 도구 앞, Skill 뒤, 답변을 끝낼 때 | 알리기: 필요한 스킬 안내. 호출 여부도 기록한다. `enforce` 로 바꾸면 막기 | `hooks/skill-gate/tests/` |
| `settings.json` 안의 한 줄 명령 | Slack 전송 | 묻기: 보내기 전 본문 확인 | 없음 |
| `settings.json` 안의 한 줄 명령 | Notion·Claude Docs 쓰기 | 막기: 본문에 Codex 가 언급된 경우 | 없음 |

- `guard-git.py` 는 PR 을 합치기 전에 `gh pr view` 로 대상 브랜치를 조회한다. 조회하지 못하면 묻는다.
- `guard-read-size.sh` 는 읽은 기록을, `guard-read-size.sh` 와 `guard-push.sh` 는 큰 파일을 막은 기록을 `~/.claude/hooks/state/` 에 남긴다.
- `skill-gate` 의 설정, 판정 범위, 저장하는 기록은 [skill-gate 문서](hooks/skill-gate/README.md)에 있다.

### 등록되지 않은 훅

파일은 있지만 `settings.json` 이 부르지 않는다. 쓰려면 직접 등록한다.

| 훅 | 등록할 이벤트 | 하는 일 | 시험 |
| --- | --- | --- | --- |
| `guard-notion-write.sh` | PreToolUse, Notion 도구 | 묻기: 대상마다 첫 쓰기 | `guard-notion-write.test.sh` |
| `record-notion-approval.sh` | PostToolUse, Notion 도구 | 승인된 대상을 기록해 다시 묻지 않게 한다 | 없음 |
| `clear-notion-approval.sh` | UserPromptSubmit | 다음 입력 때 승인 기록을 지운다 | 없음 |
| `doc-update-reminder.sh` | SessionEnd, PreCompact | 알리기: 이 세션에서 기록 문서가 안 바뀐 경우 | 없음 |

Notion 훅 셋은 한 묶음이다. `guard-notion-write.sh` 만 등록하면 승인이 기록되지 않아 쓸 때마다 묻는다.

## 스킬

Claude 가 요청을 보고 알맞은 스킬을 부른다. 부르는 조건은 각 `SKILL.md` 의 `description` 에 있다.
여러 개가 걸리면 `answer-intent` → `delegate-review` → 해당 절차 순서로 쓴다.

| 스킬 | 언제 쓰나 |
| --- | --- |
| [answer-intent](skills/answer-intent/SKILL.md) | 질문·지시·반박에 답하기 전, 무엇을 물었는지 확인할 때 |
| [delegate-review](skills/delegate-review/SKILL.md) | 조사·수정·구현을 다른 작업자에게 맡기고 결과를 검증할 때 |
| [brainstorming](skills/brainstorming/SKILL.md) | 만들기 전에 정할 설계 선택이 남았을 때 |
| [systematic-debugging](skills/systematic-debugging/SKILL.md) | 버그나 시험 실패를 고치기 전에 원인을 확정할 때 |
| [verification-before-completion](skills/verification-before-completion/SKILL.md) | "다 됐다"고 말하기 직전 |
| [receiving-code-review](skills/receiving-code-review/SKILL.md) | 받은 리뷰가 맞는지 코드로 확인하고 반영을 정할 때 |
| [codex-ask](skills/codex-ask/SKILL.md) | Codex 에 검토나 설계 반론을 맡길 때 |
| [full-check](skills/full-check/SKILL.md) | 정한 범위를 빠짐없이 조사할 때 |
| [git-convention](skills/git-convention/SKILL.md) | 브랜치·커밋·push·PR·이슈를 만들거나 문안을 쓸 때 |
| [design-docs](skills/design-docs/SKILL.md) | README 와 설계 문서를 쓰거나 고칠 때 |
| [doc-refresh](skills/doc-refresh/SKILL.md) | 세션을 닫기 전에 결정과 할 일을 정리할 때 |
| [source-check](skills/source-check/SKILL.md) | 외부 저장소·패키지·스킬을 설치하기 전에 악성 코드를 확인할 때 |
| [writing-skills](skills/writing-skills/SKILL.md) | 스킬을 만들거나 고치고 시험할 때 |

`source-check` 의 검사 스크립트는 따로 돌릴 수 있다. 대상 코드를 실행하지 않고 읽기만 한다.

```sh
python3 -I skills/source-check/scripts/check_source.py <폴더>
```

종료 코드는 0 걸린 것 없음, 1 읽고 판단할 것 있음, 2 위험 신호 있음, 3 검사 실패다. 0 도 안전하다는 보장은 아니다.

## 작동 방식

요청 하나가 도구를 거쳐 답변으로 끝날 때까지 훅이 끼어드는 자리다.

```mermaid
%%{init: {"theme": "neutral"}}%%
sequenceDiagram
  autonumber
  actor U as 사용자
  participant A as Claude
  participant C as Claude Code
  participant H as 훅
  participant T as 도구
  U->>C: 요청
  C->>H: UserPromptSubmit
  H-->>C: 필요한 스킬 안내
  C->>A: 요청과 안내
  loop 도구 호출마다
    A->>C: 도구 호출
    C->>H: PreToolUse, matcher 가 맞는 훅을 동시에 실행
    H-->>C: 막기, 묻기 또는 의견 없음
    alt 하나라도 막기
      C-->>A: 거절 사유
    else 막는 훅이 없음
      opt 묻는 훅이 있음
        C->>U: 확인 창
        U-->>C: 승인
      end
      C->>T: 실행
      T-->>C: 결과
      C->>H: PostToolUse
      H-->>C: 고칠 점
      C-->>A: 결과와 고칠 점
    end
  end
  A->>C: 답변
  C->>H: Stop
  alt 영어 위주 답변
    H-->>C: 되돌리기
    C-->>A: 한국어로 다시 쓰기
  else 통과
    C-->>U: 턴 종료
  end
```

- 같은 이벤트의 훅은 등록 순서대로가 아니라 동시에 돈다. 결과가 갈리면 막기가 묻기보다 우선한다([Claude Code 훅 문서](https://code.claude.com/docs/en/hooks)).
- 확인 창에서 거절하면 도구는 실행되지 않는다.
- 훅과 별개로 `permissions` 의 `deny` 와 `ask` 규칙도 적용된다. 강제 push 와 `main` push 는 양쪽에 모두 걸려 있다.
- 도구 호출을 막는 방법은 둘이다. JSON 으로 `deny` 를 내거나, 종료 코드 2 와 함께 표준 오류에 사유를 쓴다.

**이렇게 만든 이유**

- 글로 적은 규칙은 빠뜨릴 수 있어서, 기계가 판정할 수 있는 것은 훅으로 옮기고 판단이 필요한 절차는 스킬에 둔다.
- `guard-git.py` 는 `dev` 쪽 위반을 묻지 않고 거절하면서 고치는 법을 알려 준다. Claude 가 스스로 고쳐 다시 하고, 확인 창은 `main` 쪽 위주로 남는다.
- 큰 파일 읽기를 막는 것은 한 번 읽은 내용이 세션이 끝날 때까지 매 턴 사용량에 더해지기 때문이다.

## 시험

저장소 최상위에서 실행한다. 임시 폴더를 만들어 쓰고 끝나면 지운다. `skill-gate` 시험은 빈 `.harness-tmp/` 를 남긴다.

```sh
/usr/bin/python3 hooks/tests/test_guard_git.py
/usr/bin/python3 -m unittest hooks/tests/test_guard_memory_overwrite.py
bash hooks/tests/guard-notion-write.test.sh
/usr/bin/python3 -m unittest discover -s hooks/skill-gate/tests -t .
```

아래 둘은 저장소 파일이 아니라 **`~/.claude/hooks/` 에 설치된 훅**을 검사한다. 훅을 복사한 뒤에 돌린다.
`guard-push.test.sh` 는 홈 폴더에 `.pushguard-` 로 시작하는 임시 저장소를 만들었다가 지운다.

```sh
bash hooks/tests/guard-push.test.sh
bash hooks/tests/guard-korean-reply.test.sh
```

성공하면 종료 코드가 0 이고, 마지막 줄에 `실패 0`, `OK`, `통과` 중 하나가 나온다.

## 빠진 것

설정과 문서가 가리키지만 이 저장소에 없는 것이다.

| 가리키는 곳 | 없는 것 | 가져다 쓸 때 |
| --- | --- | --- |
| `settings.json` 훅 | `hooks/teamapp-session-rules.sh`, `hooks/teamapp-domain-guard.sh`, `hooks/guard-prod-release.sh` | 등록을 지운다 |
| `settings.json` 훅 | `codex-harness`, `brain`, `claude-buddy-clawd` 폴더의 스크립트 | 등록을 지운다. `codex-harness` 것은 Python 이라 남겨 두면 입력, Bash, 답변 끝내기가 막힌다 |
| `settings.json` 상태줄 | `statusline/usage-status.sh` | `statusLine` 을 지운다 |
| `CLAUDE.md`, 스킬 | `리뷰렌즈.md`, `doc-writing-rules.md`, `publish-checklist.md`, `~/Developer/HANDOFF/_규칙.md` | 자기 문서로 바꾸거나 그 줄을 뺀다 |
| `CLAUDE.md`, 스킬 | 기록 명령 `rec`·`recall`·`brain`·`brain-rec`, 작업 하네스 `harness.py` | `doc-refresh`, `delegate-review`, `codex-ask` 는 이 도구 없이는 그대로 쓸 수 없다 |
| `delegate-review` | `~/.local/share/pytools-venv/` 의 ruff·vulture | 자기 도구 경로로 바꾸거나 그 줄을 뺀다 |
| 스킬 | `report-writing`, `prod-release`, `ask`, `note-verify` 스킬 | 다른 스킬이 이름만 언급한다. 그 줄을 뺀다 |
| `systematic-debugging`, `brainstorming` | `root-cause-tracing.md`, `defense-in-depth.md`, `condition-based-waiting.md`, `find-polluter.sh`, `spec-document-reviewer-prompt.md` 같은 보조 파일 | [obra/superpowers](https://github.com/obra/superpowers) 의 같은 이름 스킬에서 가져오거나 그 줄을 뺀다 |

외부 글을 참고해 고쳐 쓴 스킬의 출처와 허가 고지는 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)에 있다.
