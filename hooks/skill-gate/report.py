#!/usr/bin/python3
"""본문 없이 남긴 사건을 읽어 관찰 수를 집계한다. 파일을 바꾸지 않는다."""
import argparse
import json
from pathlib import Path

from gate import state_dir


def summarize(root):
    turns = set()
    judgments = set()
    latest = {}
    calls = successes = unknown_calls = blocks = errors = 0
    for path in sorted(Path(root).glob("*.jsonl")):
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                    if not isinstance(event, dict):
                        raise ValueError("event")
                    kind = event.get("event")
                    turn = (path.name, event.get("turn_id"))
                    if kind == "prompt_classified":
                        turns.add(turn)
                    if kind in ("prompt_classified", "stop_checked"):
                        judgments.update((turn, skill) for skill in event.get("required", []))
                    if kind == "skill_observed":
                        calls += 1
                        successes += event.get("success") is True
                        unknown_calls += event.get("success") is None
                    if kind == "stop_checked":
                        latest[turn] = event
                    blocks += event.get("denied") is True or event.get("blocked") is True
                    errors += kind == "hook_error"
                except (ValueError, TypeError):
                    errors += 1
    return {
        "턴_수": len(turns),
        "필요_판정_수": len(judgments),
        "호출_수": calls,
        "호출_성공_수": successes,
        "호출_결과_불명_수": unknown_calls,
        "누락_수": sum(len(event.get("missing", [])) for event in latest.values()),
        "차단_수": blocks,
        "선행_순서_위반_턴_수": sum(event.get("answer_intent_late") is True for event in latest.values()),
        "종료_미관측_턴_수": len(turns - latest.keys()),
        "오류_수": errors,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, default=state_dir())
    args = parser.parse_args()
    print(json.dumps(summarize(args.state_dir), ensure_ascii=False, indent=2))
