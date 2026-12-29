#!/usr/bin/python3
"""구독 파일(~/.claude/subscription.json)을 읽어 기본 위임처를 판정한다.

기본 위임처 판정은 이 파일에만 있다. 훅·시작 안내가 이 출력을 쓴다.
  worker : claude / codex / unknown 한 낱말
  line   : 세션 시작 안내용 한 줄
파일 경로는 환경 변수 CLAUDE_SUBSCRIPTION_FILE 로 바꿀 수 있다(시험용).
어떤 경우에도 종료 코드는 0이다.
"""
import json
import os
import sys

DEFAULT_PATH = os.path.expanduser("~/.claude/subscription.json")
CODEX_VALUES = ("none", "plus", "pro")
CLAUDE_VALUES = ("none", "pro", "max", "ultra")
CODEX_LABEL = {"none": "없음", "plus": "Plus", "pro": "Pro"}
CLAUDE_LABEL = {"none": "없음", "pro": "Pro", "max": "Max", "ultra": "Ultra"}


def path():
    return os.environ.get("CLAUDE_SUBSCRIPTION_FILE") or DEFAULT_PATH


def load():
    """(값 dict, 오류 문구) 중 하나만 채워 돌려준다."""
    p = path()
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None, "구독 파일이 없다(%s)" % p
    except (OSError, ValueError) as e:
        return None, "구독 파일을 읽지 못했다(%s): %s" % (p, e)
    if not isinstance(data, dict):
        return None, "구독 파일 최상위가 객체가 아니다(%s)" % p
    codex, claude = data.get("codex"), data.get("claude")
    if codex not in CODEX_VALUES:
        return None, "codex 값 %r 은 허용되지 않는다. none/plus/pro 중 하나(%s)" % (codex, p)
    if claude not in CLAUDE_VALUES:
        return None, "claude 값 %r 은 허용되지 않는다. none/pro/max/ultra 중 하나(%s)" % (claude, p)
    return data, None


def worker(data):
    return "codex" if data["codex"] == "pro" else "claude"


def main(argv):
    mode = argv[1] if len(argv) > 1 else ""
    data, err = load()
    if mode == "worker":
        print(worker(data) if data else "unknown")
    elif mode == "line":
        if err:
            print("[구독] 판독 실패: %s → 기본 위임처 알 수 없음. ~/.claude/subscription.json 을 고친다" % err)
        else:
            w = "Codex 하네스" if worker(data) == "codex" else "Claude 서브에이전트"
            print("[구독] 클로드 %s · 코덱스 %s → 기본 위임처: %s "
                  "(바뀌면 ~/.claude/subscription.json 만 고친다)"
                  % (CLAUDE_LABEL[data["claude"]], CODEX_LABEL[data["codex"]], w))
    else:
        print("사용법: subscription.py worker|line", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
