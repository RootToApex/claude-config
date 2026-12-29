#!/usr/bin/env python3
# PreToolUse·Stop 훅: 이번 턴에 사용자에게 보인 글이 영어 위주면 다음 도구 호출 또는 턴 끝에서 되돌린다.
# 글로 적은 규칙만으로는 빠뜨릴 수 있어 훅으로 막는다.
# 코드 블록·인라인 코드·주소·경로는 셈에서 뺀다.
# 턴 중간 글은 같은 글로 두 번 막지 않고, 마지막 답은 다시 써도 영어면 또 막는다. 둘 다 요청 하나에 정한 횟수까지만 막는다.
# 서브에이전트의 글은 사용자가 보지 않으므로 입력에 agent_id 가 있으면 보지 않는다(--agent 로 연 본 세션에는 agent_type 만 있다).
import hashlib
import json
import os
import re
import sys

MIN_ENGLISH_WORDS = 8     # 영어 낱말이 이보다 적은 글은 보지 않는다
MAX_ENGLISH_SHARE = 0.6   # 한국어+영어 낱말 중 영어 비율이 이보다 크면 영어 위주로 본다
# 식별자는 영어 문장으로 세지 않는다: 하이픈·밑줄·점·숫자가 섞인 말(sample-job), 전부 대문자(SKIPPED·PR), 낙타 표기(SampleWidget)
MAX_TOOL_BLOCKS = 3       # 요청 하나에서 도구 호출을 막는 횟수. 새 영어 글을 계속 붙여도 도구가 영영 막히지 않게 한다
MAX_STOP_BLOCKS = 3       # 요청 하나에서 턴 끝을 막는 횟수. Claude Code 는 Stop 훅 전체가 연달아 8번 막으면 강제로 끝낸다
TAIL = 256 * 1024         # 기록 파일을 끝에서부터 이만큼씩 읽는다
TOOL_READ_LIMIT = 4 * TAIL  # 도구 호출 때 읽는 상한. 턴 끝에는 턴 시작까지 읽는다
STATE = os.environ.get("KOREAN_REPLY_STATE") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "state")
ENGLISH_WORD = re.compile(r"^(?:[a-z]{2,}|[A-Z][a-z]+)(?:'[a-z]+)?$")


def strip_noise(text):
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"`[^`\n]*`", " ", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"(?:~|\.{1,2})?/[\w.\-/~]+", " ", text)
    text = re.sub(r"\b[\w.\-]+\.(?:md|py|sh|json|tsx?|mjs|jsx?|ya?ml|java|txt)\b", " ", text)
    text = re.sub(r"#\d+|\b[0-9a-f]{7,40}\b", " ", text)
    return text


def english_heavy(text):
    tokens = re.split(r"[\s,;:!?()\[\]{}\"“”‘’|*<>=+]+", strip_noise(text))
    korean = sum(1 for t in tokens if re.search(r"[가-힣]", t))
    english = sum(1 for t in tokens if ENGLISH_WORD.match(t.strip(".")))
    if english < MIN_ENGLISH_WORDS:
        return False
    return english / (korean + english) > MAX_ENGLISH_SHARE


def is_turn_start(entry):
    if entry.get("type") != "user":
        return False
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        return True
    if isinstance(content, list):
        return not any(isinstance(c, dict) and c.get("type") == "tool_result" for c in content)
    return False


def parse(line):
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    return entry if isinstance(entry, dict) and not entry.get("isSidechain") else None


def turn_texts(transcript_path, limit=None):
    """이번 턴의 글을 순서대로. 파일 끝에서부터 턴 시작이 나올 때까지(또는 limit 바이트까지) 읽는다.
    턴 시작을 못 만나면 읽은 부분은 모두 이번 턴이다."""
    texts = []
    try:
        with open(transcript_path, "rb") as f:
            pos = end = f.seek(0, os.SEEK_END)
            rest = []  # 앞부분을 아직 못 읽은 줄의 조각들(뒤쪽 조각이 먼저)
            while pos > 0 and (limit is None or end - pos < limit):
                step = min(TAIL, pos)
                pos -= step
                f.seek(pos)
                chunk = f.read(step)
                head, newline, tail = chunk.partition(b"\n")
                if pos > 0 and not newline:
                    rest.append(chunk)
                    continue
                whole = (tail if pos > 0 else chunk) + b"".join(reversed(rest))
                rest = [head] if pos > 0 else []
                for line in reversed(whole.split(b"\n")):
                    entry = parse(line)
                    if entry is None:
                        continue
                    if is_turn_start(entry):
                        return texts[::-1]
                    if entry.get("type") != "assistant":
                        continue
                    for c in reversed((entry.get("message") or {}).get("content") or []):
                        if isinstance(c, dict) and c.get("type") == "text" and c.get("text", "").strip():
                            texts.append(c["text"])
    except OSError:
        pass
    return texts[::-1]


def text_id(text):
    return hashlib.sha1(text.strip().encode("utf-8", "replace")).hexdigest()[:16]


class Record:
    """세션마다 이미 막은 글과 요청별로 막은 횟수. 한 줄 = 요청 번호, 막은 자리, 글 식별값들."""

    def __init__(self, data):
        session = re.sub(r"[^\w-]", "", str(data.get("session_id") or ""))
        self.path = os.path.join(STATE, "korean-reply-" + session + ".txt") if session else None
        self.prompt = re.sub(r"[^\w-]", "", str(data.get("prompt_id") or "")) or "-"
        self.rows = []
        if self.path:
            try:
                with open(self.path, encoding="utf-8") as f:
                    self.rows = [line.split() for line in f if line.strip()]
            except (OSError, ValueError):
                pass
        self.seen = {t for row in self.rows for t in row[2:]}

    def count(self, event):
        return sum(1 for row in self.rows if row[:2] == [self.prompt, event])

    def add(self, event, texts):
        """남겼으면 True. 못 남기면 횟수를 셀 수 없으므로 부르는 쪽이 되풀이해 막지 않는다."""
        if not self.path:
            return False
        try:
            os.makedirs(STATE, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(" ".join([self.prompt, event] + [text_id(t) for t in texts]) + "\n")
            return True
        except OSError:
            return False


def sample_of(text):
    return text.strip().splitlines()[0][:80]


def before_tool(data):
    record = Record(data)
    if record.count("tool") >= MAX_TOOL_BLOCKS:
        return
    texts = turn_texts(data.get("transcript_path") or "", TOOL_READ_LIMIT)
    bad = [t for t in texts if text_id(t) not in record.seen and english_heavy(t)]
    if not bad or not record.add("tool", bad):
        return
    reason = (
        "도구를 부르기 전에 쓴 글이 영어 위주입니다(예: \"" + sample_of(bad[-1]) + "\"). "
        "사용자는 한국어 글만 받습니다. 같은 내용을 한국어 존댓말로 짧게 다시 쓴 뒤 같은 도구 호출을 그대로 다시 하세요. "
        "도구 호출 자체에는 문제가 없습니다. 이 글로는 다시 막지 않습니다."
    )
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}, ensure_ascii=False))


def at_stop(data):
    record = Record(data)
    if record.count("stop") >= MAX_STOP_BLOCKS:
        return
    last = data.get("last_assistant_message")
    last = last if isinstance(last, str) and last.strip() else ""
    bad = [t for t in turn_texts(data.get("transcript_path") or "")
           if text_id(t) not in record.seen and t.strip() != last.strip() and english_heavy(t)]
    if last and english_heavy(last):  # 마지막 답은 전에 막은 글과 같아도 다시 막는다
        bad.append(last)
    if not bad:
        return
    if not record.add("stop", bad) and data.get("stop_hook_active"):
        return
    reason = (
        "사용자에게 보인 글이 영어 위주입니다(예: \"" + sample_of(bad[0]) + "\"). "
        "사용자는 한국어 보고만 받습니다. 같은 내용을 한국어 존댓말로 짧게 다시 써서 턴을 닫으세요. "
        "코드·명령·경로는 그대로 두어도 됩니다."
    )
    print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    if not isinstance(data, dict) or data.get("agent_id"):
        return 0
    if data.get("hook_event_name") == "PreToolUse":
        before_tool(data)
    else:
        at_stop(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
