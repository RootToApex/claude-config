#!/usr/bin/env python3
# Stop 훅: 이번 턴에 사용자에게 보인 글이 영어 위주면 끝내지 못하게 되돌린다.
# 글로 적은 규칙만으로는 빠뜨릴 수 있어 훅으로 막는다.
# 코드 블록·인라인 코드·주소·경로는 셈에서 뺀다. 한 번 되돌린 뒤(stop_hook_active)엔 다시 막지 않는다.
import json
import re
import sys

MIN_ENGLISH_WORDS = 8     # 영어 낱말이 이보다 적은 글은 보지 않는다
MAX_ENGLISH_SHARE = 0.6   # 한국어+영어 낱말 중 영어 비율이 이보다 크면 영어 위주로 본다
# 식별자는 영어 문장으로 세지 않는다: 하이픈·밑줄·점·숫자가 섞인 말(sample-job), 전부 대문자(SKIPPED·PR), 낙타 표기(SampleWidget)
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


def turn_texts(transcript_path):
    try:
        with open(transcript_path, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []
    entries = []
    for line in lines:
        try:
            entries.append(json.loads(line))
        except ValueError:
            continue
    start = 0
    for i in range(len(entries) - 1, -1, -1):
        if is_turn_start(entries[i]):
            start = i + 1
            break
    texts = []
    for e in entries[start:]:
        if e.get("type") != "assistant":
            continue
        for c in (e.get("message") or {}).get("content") or []:
            if isinstance(c, dict) and c.get("type") == "text" and c.get("text", "").strip():
                texts.append(c["text"])
    return texts


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    if data.get("stop_hook_active"):
        return 0
    texts = turn_texts(data.get("transcript_path") or "")
    last = data.get("last_assistant_message")
    if isinstance(last, str) and last.strip():
        texts.append(last)
    bad = [t for t in texts if english_heavy(t)]
    if not bad:
        return 0
    sample = bad[0].strip().splitlines()[0][:80]
    reason = (
        "사용자에게 보인 글이 영어 위주입니다(예: \"" + sample + "\"). "
        "사용자는 한국어 보고만 받습니다. 같은 내용을 한국어 존댓말로 짧게 다시 써서 턴을 닫으세요. "
        "코드·명령·경로는 그대로 두어도 됩니다."
    )
    print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
