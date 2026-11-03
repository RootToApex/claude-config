"""두 스킬의 호출만 관찰한다. 본문이나 실제 검증 성공을 저장하지 않는다."""
import fcntl
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import uuid


ANSWER = "answer-intent"
VERIFY = "verification-before-completion"
SKILLS = (ANSWER, VERIFY)
PASSIVE_TOOLS = {"AskUserQuestion", "TodoWrite", "TaskCreate", "TaskUpdate",
                 "TaskGet", "TaskList", "EnterPlanMode", "ExitPlanMode"}
NOTIFICATION = re.compile(
    r"^\s*(?:<task-notification\b|\[SYSTEM NOTIFICATION\]|"
    r"Stop hook feedback\b|<stop-hook-feedback\b|<system-notification\b)", re.I)


def visible(text):
    text = re.sub(r"```[^\n]*\n.*?(?:```|\Z)", " ", text, flags=re.S)
    text = re.sub(r"`[^`\n]*`", "CODE", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"^\s*>.*$", " ", text, flags=re.M)
    text = re.sub(r"<(data|quoted-text|task-notification)\b[^>]*>.*?</\1>",
                  " ", text, flags=re.S | re.I)
    # 출처가 명시된 인용만 제거한다. 실제 질문을 감싼 따옴표는 보존한다.
    text = re.sub(r'(?:자료\s*안의|코드\s*안의|문서\s*안의)\s*[“"].*?[”"]',
                  " ", text)
    text = re.sub(r'[“"].*?[”"]\s*(?:라는?\s*)?(?:예시|번역|인용)', " ", text)
    return text.strip()


def decision(status, reason):
    return {"status": status, "reason": reason}


def classify(prompt):
    text = visible(prompt)
    result = {ANSWER: decision("unknown", "unclassified"),
              VERIFY: decision("not_required", "no_verification_request")}
    verification = (
        re.search(r"(?:테스트|검사|빌드|동작|실행).*(?:통과|성공|되는지|됐는지|검증|확인)", text)
        or re.search(r"(?:고쳐|수정|완료|끝난|됐는지).*(?:확인|검증|맞아|봐줘)", text)
        or re.search(r"(?:상대|다른\s*사람|에이전트|보고).*(?:검증|확인)", text)
    )
    if verification:
        result[VERIFY] = decision("required", "verification_request")
    if re.search(r"추천|비교|설명|정리|어떻게|왜|어느\s*쪽|뭐가\s*나아|좋을지|"
                 r"내가\s*물은|딴소리|그게\s*아니|다시\s*말|설계|구현|만들어", text):
        result[ANSWER] = decision("required", "judgment_or_scope")
    elif re.fullmatch(r"[“\"]?(?:현재\s*)?(?:버전(?:\s*번호)?|포트(?:\s*번호)?|파일\s*경로)"
                      r"(?:가|는|이|은)?\s*(?:뭐야|무엇이야|몇이야|알려줘)[?？.!”\"]*", text):
        result[ANSWER] = decision("exempt", "single_fact")
    elif re.fullmatch(r"(?:이\s*줄의|지정한\s*줄의)\s+\S+(?:를|을)\s+\S+(?:로|으로)"
                      r"\s*(?:바꿔|변경해)(?:줘)?[.!]*", text):
        result[ANSWER] = decision("exempt", "specified_edit")
    elif not text:
        result[ANSWER] = decision("exempt", "quoted_or_code_only")
    return result


def completion_claim(message, artifact=False):
    text = visible(message)
    # 절 단위로 부정/미래를 제외한다. '안 돌렸지만 수정은 끝났다'는 뒷절을 검사한다.
    for clause in re.split(r"[.!?。\n]|지만|그러나|그런데", text):
        if re.search(r"예시|번역|인용|라고\s*(?:상대|보고)|"
                     r"못했|못했습니다|않았|않습니다|미검증|미완료|실패|"
                     r"안\s*(?:돌|했|통과)|하겠습니다|시키겠습니다|할\s*예정|계획", clause):
            continue
        concrete = re.search(r"코드|수정|구현|설정|버그|오류|빌드|테스트|검사|회귀|기능", clause)
        if not concrete and re.search(r"(?:조사|보고서|문서|정리).*(?:작성|완료)", clause):
            continue
        positive = re.search(r"완료(?:했|됐|되었습니다|했습니다|입니다)?|끝났|고쳤|수정했|"
                             r"통과(?:했|합니다|됐)|성공(?:했|입니다)|"
                             r"정상\s*동작|동작(?:합니다|해요)", clause)
        if positive and (concrete or artifact):
            return True
    return False


def skill_success(data):
    response = data.get("tool_response")
    containers = [data]
    if isinstance(response, dict):
        containers.append(response)
    # 명시적 오류가 success=true보다 우선한다. 응답 본문은 분석/복제하지 않는다.
    for value in containers:
        if value.get("is_error") or value.get("isError") or value.get("error"):
            return False
        if value.get("success") is False or value.get("status") in ("failed", "error", "denied", "cancelled"):
            return False
    for value in containers:
        if value.get("success") is True or value.get("status") in ("success", "completed", "ok"):
            return True
    return None


def load_config():
    path = Path(os.environ.get("SKILL_GATE_CONFIG", str(Path(__file__).with_name("config.json"))))
    config = {"mode": "observe", "skills": dict.fromkeys(SKILLS, True)}
    if path.exists():
        with path.open(encoding="utf-8") as stream:
            supplied = json.load(stream)
        if not isinstance(supplied, dict):
            raise ValueError("config")
        config.update(supplied)
        enabled = dict.fromkeys(SKILLS, True)
        if not isinstance(config["skills"], dict):
            raise ValueError("skills")
        enabled.update(config["skills"])
        config["skills"] = enabled
    if config["mode"] not in ("observe", "enforce") or any(
            type(config["skills"][skill]) is not bool for skill in SKILLS):
        raise ValueError("config")
    return config


def state_dir():
    return Path(os.environ.get("SKILL_GATE_STATE_DIR", str(Path.home() / ".local/state/skill-gate")))


def append_event(path, event):
    record = (json.dumps(dict(time=time.time(), **event), ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, record)
    finally:
        os.close(fd)


class Session:
    def __init__(self, session_id):
        if not isinstance(session_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", session_id):
            raise ValueError("session_id")
        self.root = state_dir()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.session_id = session_id
        self.path = self.root / (session_id + ".json")
        self.log = self.root / (session_id + ".jsonl")
        self.state = None

    def __enter__(self):
        fd = os.open(str(self.root / (self.session_id + ".lock")), os.O_CREAT | os.O_RDWR, 0o600)
        self.lock = os.fdopen(fd, "a")
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        return self

    def __exit__(self, *args):
        self.lock.close()

    def load(self):
        if not self.path.exists():
            return
        with self.path.open(encoding="utf-8") as stream:
            value = json.load(stream)
        if not isinstance(value, dict) or value.get("version") != 1:
            raise ValueError("state")
        if not isinstance(value.get("turn_id"), str) or type(value.get("turn_index")) is not int:
            raise ValueError("turn")
        for name in ("artifact", "work_started", "answer_intent_late", "stop_blocked"):
            if type(value.get(name)) is not bool:
                raise ValueError("state_flag")
        for skill in SKILLS:
            item = value["decisions"][skill]
            if item["status"] not in ("required", "exempt", "unknown", "not_required", "disabled"):
                raise ValueError("decision")
            call = value["calls"][skill]
            if any(type(call[key]) is not bool for key in ("success", "unknown")):
                raise ValueError("call")
        self.state = value

    def save(self):
        if self.state is None:
            return
        fd, name = tempfile.mkstemp(prefix=".state-", dir=str(self.root))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(self.state, stream, ensure_ascii=False)
                stream.write("\n")
            os.replace(name, str(self.path))
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def event(self, event, **fields):
        identity = {} if self.state is None else {
            "turn_id": self.state["turn_id"], "turn_index": self.state["turn_index"]}
        append_event(self.log, dict(event=event, **identity, **fields))


def required(state, config):
    return [skill for skill in SKILLS if config["skills"][skill]
            and state["decisions"][skill]["status"] == "required"]


def satisfaction(state, skill):
    call = state["calls"][skill]
    if call["success"]:
        return True
    return None if call["unknown"] else False


def handle(event, data, session, config):
    state = session.state
    mode = config["mode"]
    if event == "UserPromptSubmit":
        prompt = data.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            session.event("boundary_unknown", source=event)
            return None
        if NOTIFICATION.match(prompt):
            session.event("prompt_ignored", reason="notification")
            return None
        decisions = classify(prompt)
        for skill in SKILLS:
            if not config["skills"][skill]:
                decisions[skill] = decision("disabled", "config_disabled")
        session.state = state = {
            "version": 1, "turn_id": uuid.uuid4().hex,
            "turn_index": 1 if state is None else state["turn_index"] + 1,
            "decisions": decisions,
            "artifact": bool(re.search(r"코드|파일|설정|버그|수정|구현|테스트|빌드|고쳐", visible(prompt))),
            "calls": {skill: {"success": False, "unknown": False} for skill in SKILLS},
            "work_started": False, "answer_intent_late": False, "stop_blocked": False}
        needed = required(state, config)
        session.event("prompt_classified", mode=mode, decisions=decisions, required=needed)
        if needed:
            return {"hookSpecificOutput": {"hookEventName": event, "additionalContext":
                    "스킬 안내 (" + mode + "): " + ", ".join(needed)
                    + ". answer-intent는 실질 도구 전에, verification-before-completion은 성공 주장 전에 호출하세요."}}
        return None

    tool = data.get("tool_name")
    if state is None:
        session.event("boundary_unknown", source=event)
        return permission("allow") if event == "PreToolUse" and tool == "Skill" else None

    if event == "PostToolUse":
        if tool != "Skill":
            return None
        supplied = data.get("tool_input")
        name = supplied.get("skill") if isinstance(supplied, dict) else None
        name = name.rsplit(":", 1)[-1] if isinstance(name, str) else None
        if name not in SKILLS:
            session.event("skill_unrecognized")
            return None
        success = skill_success(data)
        call = state["calls"][name]
        late = name == ANSWER and state["work_started"] and not call["success"]
        call["success"] = call["success"] or success is True
        call["unknown"] = call["unknown"] or success is None
        if success is True and late:
            state["answer_intent_late"] = True
        session.event("skill_observed", mode=mode, skill=name, success=success, late=late)
        return None

    if event == "PreToolUse":
        if tool == "Skill":
            session.event("pretool_checked", mode=mode, tool_kind="skill", denied=False)
            return permission("allow")
        if not isinstance(tool, str) or not tool:
            session.event("boundary_unknown", source=event)
            return None
        substantive = tool not in PASSIVE_TOOLS
        missing = ANSWER in required(state, config) and satisfaction(state, ANSWER) is False
        would_deny = substantive and missing
        denied = mode == "enforce" and would_deny
        if substantive and not denied:
            state["work_started"] = True
            if missing:
                state["answer_intent_late"] = True
        session.event("pretool_checked", mode=mode, tool_kind="substantive" if substantive else "passive",
                      would_deny=would_deny, denied=denied)
        if denied:
            return permission("deny", "먼저 Skill로 answer-intent를 호출하세요. 호출 성공을 관찰한 뒤 계속할 수 있습니다.")
        return None

    if event == "Stop":
        message = data.get("last_assistant_message")
        if not isinstance(message, str):
            session.event("boundary_unknown", source=event)
            return None
        claim = completion_claim(message, state["artifact"])
        needed = required(state, config)
        if claim and config["skills"][VERIFY] and VERIFY not in needed:
            needed.append(VERIFY)
        missing = [skill for skill in needed if satisfaction(state, skill) is False]
        unknown = [skill for skill in needed if satisfaction(state, skill) is None]
        unverified = not claim and bool(re.search(r"미검증|검사.{0,20}(?:금지|못|않)|검증.{0,20}(?:불가|못)", visible(message)))
        blocking = [skill for skill in missing if not (skill == VERIFY and unverified)]
        active = bool(data.get("stop_hook_active"))
        blocked = mode == "enforce" and bool(blocking) and not state["stop_blocked"] and not active
        if blocked:
            state["stop_blocked"] = True
        session.event("stop_checked", mode=mode, required=needed, missing=missing, unknown=unknown,
                      completion_claim=claim, unverified_report=unverified,
                      answer_intent_late=state["answer_intent_late"], stop_hook_active=active,
                      would_block=bool(blocking), blocked=blocked)
        if blocked:
            return {"decision": "block", "reason": "필요 스킬 호출이 빠졌습니다: " + ", ".join(blocking)
                    + ". 호출 후 답변을 다시 확인하세요. 검사를 할 수 없다면 미검증으로 보고하세요."}
    return None


def permission(value, reason=None):
    output = {"hookEventName": "PreToolUse", "permissionDecision": value}
    if reason:
        output["permissionDecisionReason"] = reason
    return {"hookSpecificOutput": output}


def run(event):
    session = None
    stage = "input"
    try:
        data = json.load(sys.stdin)
        if not isinstance(data, dict):
            raise ValueError("input")
        stage = "session"
        session = Session(data.get("session_id"))
        with session:
            stage = "config"
            config = load_config()
            stage = "state"
            session.load()
            stage = "handler"
            output = handle(event, data, session, config)
            stage = "save"
            session.save()
        if output:
            print(json.dumps(output, ensure_ascii=False))
    except Exception as exc:
        # 예외 메시지에는 입력이 섞일 수 있으므로 유형과 실패 단계만 기록한다.
        try:
            root = state_dir()
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            path = session.log if session is not None else root / "_errors.jsonl"
            append_event(path, {"event": "hook_error", "source": event,
                                "stage": stage, "error_type": type(exc).__name__})
        except Exception:
            print("skill-gate: 오류 기록 불가, fail-open", file=sys.stderr)
    return 0
