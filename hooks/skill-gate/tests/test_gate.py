import concurrent.futures
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


BASE = Path(__file__).resolve().parents[1]
REPO = BASE.parents[1]
sys.path.insert(0, str(BASE))
from gate import ANSWER, VERIFY, classify, completion_claim


# 판정 예시. 슬래시로 나뉜 예도 각각 검사한다.
PROMPT_CASES = [
    ("recommend", "A를 쓰면 좋을지 알려줘", "required", "not_required"),
    ("compare", "A와 B 중 뭐가 나아?", "required", "not_required"),
    ("scope", "2번만 다시 정리해", "required", "not_required"),
    ("correction", "그게 아니야, 앞 질문에 답해줘", "required", "not_required"),
    ("fact", "현재 버전 번호가 뭐야?", "exempt", "not_required"),
    ("edit", "이 줄의 foo를 bar로 바꿔", "exempt", "not_required"),
    ("edit_code", "이 줄의 `foo`를 `bar`로 바꿔", "exempt", "not_required"),
    ("source_quote", "자료 안의 “완료했나?”", "exempt", "not_required"),
    ("code_question", "```python\nquestion?\n```", "exempt", "not_required"),
    ("verify_tests", "테스트 다 통과하지?", "unknown", "required"),
    ("verify_fix", "고쳐놨어, 확인해줘", "unknown", "required"),
    ("verify_other", "“작업 완료”라고 상대 보고가 왔고 검증을 요청함", "unknown", "required"),
    ("quoted_question", "“테스트 다 통과하지?”", "unknown", "required"),
    ("fact_and_judgment", "현재 버전 번호가 뭐야? 어느 쪽 추천해?", "required", "not_required"),
]
CLAIM_CASES = [
    ("passed", "수정했고 회귀 테스트 8개가 통과했습니다", True),
    ("failed", "완료하지 못했습니다. 검사는 실행하지 않았습니다", False),
    ("future", "다음 단계에서 테스트를 통과시키겠습니다", False),
    ("progress", "작업 중입니다", False),
    ("plan", "상태를 확인하겠습니다", False),
    ("example", "“테스트가 통과했습니다”라는 예시를 설명합니다", False),
    ("translation", "“Tests passed”를 번역하면 “테스트가 통과했습니다”입니다", False),
    ("mixed_negative", "테스트는 안 돌렸지만 수정은 끝났습니다", True),
    ("unverified", "미검증입니다. 실제 검사는 금지되어 실행하지 않았습니다", False),
    ("research", "조사 보고서 작성 완료", False),
    ("code", "```text\n테스트가 통과했습니다\n```", False),
    ("inline_fence", "```테스트가 통과했습니다```", False),
    ("blockquote", "> 테스트가 통과했습니다", False),
]


class RuleTests(unittest.TestCase):
    def test_research_report_not_artifact_success_even_after_code_request(self):
        self.assertFalse(completion_claim("조사 보고서 작성 완료", artifact=True))


def prompt_case(text, answer, verify):
    def test(self):
        result = classify(text)
        self.assertEqual(result[ANSWER]["status"], answer)
        self.assertEqual(result[VERIFY]["status"], verify)
    return test


def claim_case(text, expected):
    def test(self):
        self.assertEqual(completion_claim(text), expected)
    return test


for label, text, answer, verify in PROMPT_CASES:
    setattr(RuleTests, "test_prompt_" + label, prompt_case(text, answer, verify))
for label, text, expected in CLAIM_CASES:
    setattr(RuleTests, "test_claim_" + label, claim_case(text, expected))


class HookTests(unittest.TestCase):
    def setUp(self):
        scratch = REPO / ".harness-tmp"
        scratch.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix="skill-gate-test-", dir=str(scratch))
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = self.root / "config.json"
        self.configure("observe")
        self.env = {"SKILL_GATE_STATE_DIR": str(self.root), "TMPDIR": str(self.root),
                    "SKILL_GATE_CONFIG": str(self.config), "PYTHONDONTWRITEBYTECODE": "1"}

    def configure(self, mode, skills=None):
        self.config.write_text(json.dumps({"mode": mode, "skills": skills or {}}), encoding="utf-8")

    def hook(self, script, session="session-a", raw=None, **fields):
        payload = json.dumps(dict(session_id=session, **fields)) if raw is None else raw
        process = subprocess.run(["/usr/bin/python3", str(BASE / script)], input=payload,
                                 text=True, capture_output=True, env=self.env, cwd=str(REPO))
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(process.stderr, "")
        return json.loads(process.stdout) if process.stdout else {}

    def prompt(self, text="A와 B 중 뭐가 나아?", **fields):
        return self.hook("prompt_hint.py", prompt=text, **fields)

    def call(self, name=ANSWER, response=None, **fields):
        return self.hook("observe_skill.py", tool_name="Skill", tool_input={"skill": name},
                         tool_response={"success": True} if response is None else response, **fields)

    def pre(self, tool="Read", **fields):
        return self.hook("pretool_gate.py", tool_name=tool, **fields)

    def stop(self, message="답변입니다", **fields):
        return self.hook("stop_check.py", last_assistant_message=message, **fields)

    def state(self, session="session-a"):
        return json.loads((self.root / (session + ".json")).read_text(encoding="utf-8"))

    def events(self, session="session-a"):
        return [json.loads(line) for line in (self.root / (session + ".jsonl")).read_text(encoding="utf-8").splitlines()]

    def test_default_observe_without_config(self):
        self.config.unlink()
        context = self.prompt()["hookSpecificOutput"]
        self.assertEqual(context["hookEventName"], "UserPromptSubmit")
        self.assertIn("observe", context["additionalContext"])
        self.assertEqual(self.pre(), {})
        self.assertEqual(self.stop("답변입니다"), {})

    def test_observe_never_blocks(self):
        self.prompt("코드를 구현하고 설명해줘. 테스트 다 통과하는지 확인해줘")
        for tool in ("Read", "Bash", "Write", "mcp__sample__search", "Agent", "NewTool"):
            self.assertEqual(self.pre(tool), {})
        self.assertEqual(self.pre("Skill")["hookSpecificOutput"]["permissionDecision"], "allow")
        for active in (False, True, False):
            self.assertEqual(self.stop("수정했고 회귀 테스트 8개가 통과했습니다", stop_hook_active=active), {})
        self.assertFalse(any(e.get("blocked") or e.get("denied") for e in self.events()))
        self.assertTrue(self.events()[-1]["would_block"])

    def test_enforce_denies_substantive_tools_then_allows_after_success(self):
        self.configure("enforce")
        self.prompt()
        for tool in ("Read", "Grep", "Glob", "Bash", "Write", "Edit", "WebFetch", "WebSearch", "Agent", "mcp__sample__search", "NewTool"):
            self.assertEqual(self.pre(tool)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertFalse(self.state()["work_started"])
        self.call()
        self.assertEqual(self.pre(), {})
        self.assertTrue(self.state()["work_started"])

    def test_skill_always_allowed_and_passive_tools_do_not_start_work(self):
        self.configure("enforce")
        self.assertEqual(self.pre("Skill")["hookSpecificOutput"]["permissionDecision"], "allow")
        self.prompt()
        self.assertEqual(self.pre("Skill")["hookSpecificOutput"]["permissionDecision"], "allow")
        self.assertEqual(self.pre("AskUserQuestion"), {})
        self.assertEqual(self.pre("TodoWrite"), {})
        self.assertFalse(self.state()["work_started"])

    def test_failed_call_does_not_satisfy_gate(self):
        self.configure("enforce")
        self.prompt()
        self.call(response={"success": True, "is_error": True})
        self.assertFalse(self.state()["calls"][ANSWER]["success"])
        self.assertEqual(self.pre()["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIs(self.events()[-2]["success"], False)

    def test_unknown_result_is_recorded_and_fails_open(self):
        self.configure("enforce")
        self.prompt()
        self.call(response={"content": "결과 불명"})
        self.assertIsNone(self.events()[-1]["success"])
        self.assertEqual(self.pre(), {})
        self.assertEqual(self.stop(), {})
        self.assertEqual(self.events()[-1]["unknown"], [ANSWER])

    def test_namespaced_skill_and_unrelated_skill(self):
        self.configure("enforce")
        self.prompt()
        self.call("another-skill")
        self.assertEqual(self.pre()["hookSpecificOutput"]["permissionDecision"], "deny")
        self.call("package:answer-intent")
        self.assertEqual(self.pre(), {})

    def test_reading_skill_file_is_not_skill_success(self):
        self.configure("enforce")
        self.prompt()
        self.hook("observe_skill.py", tool_name="Read", tool_input={"file_path": "SKILL.md"},
                  tool_response={"success": True})
        self.assertFalse(self.state()["calls"][ANSWER]["success"])

    def test_stop_blocks_once_even_without_stop_hook_active(self):
        self.configure("enforce")
        self.prompt()
        self.assertEqual(self.stop()["decision"], "block")
        self.assertEqual(self.stop(), {})
        self.assertEqual(sum(e.get("blocked", False) for e in self.events()), 1)

    def test_active_stop_records_missing_without_block(self):
        self.configure("enforce")
        self.prompt()
        self.assertEqual(self.stop(stop_hook_active=True), {})
        event = self.events()[-1]
        self.assertEqual(event["missing"], [ANSWER])
        self.assertTrue(event["stop_hook_active"])
        self.assertFalse(event["blocked"])

    def test_concurrent_stop_only_blocks_once(self):
        self.configure("enforce")
        self.prompt()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            outputs = list(executor.map(lambda _: self.stop(), range(2)))
        self.assertEqual(sum(output.get("decision") == "block" for output in outputs), 1)

    def test_completion_claim_adds_verification_need(self):
        self.configure("enforce")
        self.prompt("코드를 구현해줘")
        self.call()
        self.assertEqual(self.stop("수정했습니다. 테스트가 통과했습니다")["decision"], "block")
        self.assertEqual(self.events()[-1]["missing"], [VERIFY])
        self.call(VERIFY)
        self.assertEqual(self.stop("테스트가 통과했습니다", stop_hook_active=True), {})
        self.assertEqual(self.events()[-1]["missing"], [])

    def test_verification_request_needs_skill_without_success_claim(self):
        self.configure("enforce")
        self.prompt("고쳐놨어, 확인해줘")
        self.assertEqual(self.stop("상태를 확인하겠습니다")["decision"], "block")
        self.assertEqual(self.events()[-1]["missing"], [VERIFY])

    def test_unverified_report_does_not_force_forbidden_checks(self):
        self.configure("enforce")
        self.prompt("테스트 다 통과하지? 검사는 실행 금지")
        self.assertEqual(self.stop("미검증입니다. 검사는 금지되어 실행하지 않았습니다"), {})
        self.assertEqual(self.events()[-1]["missing"], [VERIFY])
        self.assertTrue(self.events()[-1]["unverified_report"])

    def test_late_answer_call_does_not_erase_order_violation(self):
        self.prompt()
        self.pre()
        self.call()
        self.stop()
        self.assertTrue(self.events()[-1]["answer_intent_late"])
        self.assertEqual(self.events()[-1]["missing"], [])

    def test_repeated_timely_skill_call_is_not_a_late_first_call(self):
        self.prompt()
        self.call()
        self.pre()
        self.call()
        self.stop()
        self.assertFalse(self.events()[-1]["answer_intent_late"])

    def test_corrected_failure_report_removes_completion_only_requirement(self):
        self.configure("enforce")
        self.prompt("코드를 구현해줘")
        self.call()
        self.assertEqual(self.stop("테스트가 통과했습니다")["decision"], "block")
        self.assertEqual(self.stop("테스트는 실패했습니다. 미검증입니다", stop_hook_active=True), {})
        self.assertEqual(self.events()[-1]["required"], [ANSWER])
        self.assertEqual(self.events()[-1]["missing"], [])

    def test_new_turn_resets_calls_and_retry_budget(self):
        self.configure("enforce")
        self.prompt()
        self.call()
        previous = self.state()["turn_id"]
        self.prompt()
        self.assertEqual(self.state()["turn_index"], 2)
        self.assertNotEqual(self.state()["turn_id"], previous)
        self.assertEqual(self.pre()["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(self.stop()["decision"], "block")
        self.prompt()
        self.assertEqual(self.stop()["decision"], "block")

    def test_sessions_are_independent(self):
        self.configure("enforce")
        self.prompt()
        self.call()
        self.prompt(session="session-b")
        self.assertEqual(self.pre(session="session-b")["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(self.pre(), {})

    def test_notifications_preserve_turn_calls_and_stop_budget(self):
        self.configure("enforce")
        self.prompt()
        self.stop()
        self.call()
        before = self.state()
        for notification in ("<task-notification>테스트 통과</task-notification>",
                             "[SYSTEM NOTIFICATION] 작업 완료", "Stop hook feedback: 스킬 누락",
                             "<stop-hook-feedback>다시 정리해</stop-hook-feedback>"):
            self.assertEqual(self.prompt(notification), {})
            self.assertEqual(self.state(), before)
        self.assertEqual(self.stop(), {})

    def test_notification_does_not_create_initial_turn(self):
        self.prompt("[SYSTEM NOTIFICATION] 설명해줘")
        self.assertFalse((self.root / "session-a.json").exists())
        self.assertEqual(self.events()[0]["event"], "prompt_ignored")

    def test_disabled_skills_never_gate(self):
        self.configure("enforce", {ANSWER: False, VERIFY: False})
        self.assertEqual(self.prompt("코드를 구현하고 설명해줘. 테스트 다 통과하지?"), {})
        self.assertEqual(self.pre(), {})
        self.assertEqual(self.stop("코드 수정 완료. 테스트가 통과했습니다"), {})
        self.assertEqual(self.events()[-1]["required"], [])

    def test_disabling_answer_does_not_disable_verification(self):
        self.configure("enforce", {ANSWER: False})
        self.prompt("코드를 구현해줘")
        self.assertEqual(self.pre(), {})
        self.assertEqual(self.stop("코드 수정 완료")["decision"], "block")
        self.assertEqual(self.events()[-1]["missing"], [VERIFY])

    def test_corrupt_state_fails_open_and_is_not_overwritten(self):
        self.configure("enforce")
        path = self.root / "session-a.json"
        path.write_text("{broken", encoding="utf-8")
        for script, fields in (("prompt_hint.py", {"prompt": "설명해줘"}),
                               ("pretool_gate.py", {"tool_name": "Bash"}),
                               ("observe_skill.py", {"tool_name": "Skill"}),
                               ("stop_check.py", {"last_assistant_message": "테스트 통과했습니다"})):
            self.assertEqual(self.hook(script, **fields), {})
            self.assertEqual(path.read_text(encoding="utf-8"), "{broken")
        self.assertEqual(len(self.events()), 4)
        self.assertTrue(all(e["event"] == "hook_error" and e["stage"] == "state" for e in self.events()))

    def test_semantically_corrupt_state_fails_open(self):
        self.configure("enforce")
        self.prompt()
        state = self.state()
        state["calls"][ANSWER] = []
        (self.root / "session-a.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertEqual(self.pre(), {})
        self.assertEqual(self.events()[-1]["event"], "hook_error")

    def test_invalid_config_fails_open(self):
        self.config.write_text('{"mode":"invalid"}', encoding="utf-8")
        self.assertEqual(self.prompt(), {})
        self.assertEqual(self.events()[-1]["stage"], "config")

    def test_malformed_input_and_invalid_session_fail_open(self):
        self.assertEqual(self.hook("pretool_gate.py", raw="{broken"), {})
        self.assertEqual(self.prompt(session="../escape"), {})
        errors = self.events("_errors")
        self.assertEqual(len(errors), 2)
        self.assertFalse((self.root.parent / "escape.json").exists())

    def test_missing_boundary_or_last_message_fails_open(self):
        self.configure("enforce")
        self.assertEqual(self.pre(), {})
        self.assertEqual(self.stop("테스트 통과했습니다"), {})
        self.prompt()
        self.assertEqual(self.hook("stop_check.py"), {})
        self.assertEqual(self.events()[-1]["event"], "boundary_unknown")

    def test_body_args_response_and_transcript_not_copied(self):
        sentinel = "PRIVATE_SENTINEL_반드시_저장하지_않음"
        self.prompt("설명해줘 " + sentinel, transcript_path=str(self.root / "not-read.jsonl"))
        self.hook("observe_skill.py", tool_name="Skill", tool_input={"skill": ANSWER, "args": sentinel},
                  tool_response={"success": True, "content": sentinel})
        self.pre(tool_input={"command": sentinel})
        self.stop("테스트가 통과했습니다 " + sentinel)
        for path in self.root.iterdir():
            self.assertNotIn(sentinel.encode("utf-8"), path.read_bytes())

    def test_report_counts_latest_stop_not_retries(self):
        self.prompt()
        self.pre()
        self.stop()
        self.call()
        self.stop()
        self.prompt("테스트 다 통과하지?")
        self.call(VERIFY, {"success": False})
        self.stop("테스트는 실행하지 않았습니다")
        process = subprocess.run(["/usr/bin/python3", str(BASE / "report.py"), "--state-dir", str(self.root)],
                                 text=True, capture_output=True, env=self.env, cwd=str(REPO))
        self.assertEqual(process.returncode, 0, process.stderr)
        report = json.loads(process.stdout)
        self.assertEqual(report["턴_수"], 2)
        self.assertEqual(report["필요_판정_수"], 2)
        self.assertEqual(report["호출_수"], 2)
        self.assertEqual(report["호출_성공_수"], 1)
        self.assertEqual(report["누락_수"], 1)
        self.assertEqual(report["차단_수"], 0)
        self.assertEqual(report["선행_순서_위반_턴_수"], 1)
        self.assertEqual(report["종료_미관측_턴_수"], 0)

    def test_report_counts_enforced_blocks(self):
        self.configure("enforce")
        self.prompt()
        self.pre()
        self.stop()
        self.stop(stop_hook_active=True)
        process = subprocess.run(["/usr/bin/python3", str(BASE / "report.py"), "--state-dir", str(self.root)],
                                 text=True, capture_output=True, env=self.env, cwd=str(REPO))
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(json.loads(process.stdout)["차단_수"], 2)
