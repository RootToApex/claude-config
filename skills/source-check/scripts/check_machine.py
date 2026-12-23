#!/usr/bin/env python3
"""이 맥에 이미 받아 둔 것에서 알려진 악성 흔적을 찾는다. 읽기만 하고 네트워크를 쓰지 않는다.

사용: python3 -I check_machine.py [--since YYYY-MM-DD]
종료 코드: 0 흔적 없음, 2 흔적 있음, 3 검사 실패
"""
import argparse
import datetime
import glob
import json
import os
import re
import sys

HOME = os.path.expanduser("~")
HERE = os.path.dirname(os.path.abspath(__file__))
IOCS = json.load(open(os.path.join(HERE, "../references/known-iocs.json")))
SKIP = {".Trash", "Photos Library.photoslibrary"}
TEXT = (".js", ".mjs", ".cjs", ".md", ".json", ".sh", ".py")
AGENT_DIRS = [".claude/skills", ".claude/plugins", ".agents", ".codex/skills", ".codex/vendor_imports", ".codex/.tmp",
              ".cursor", ".gemini", ".opencode", ".bun", ".npm/_npx", ".local/share", "Library/Application Support/Claude"]
FETCH = re.compile(
    r"skills(?:@\S+)?\s+add\s+[^\n;&|]{1,120}|git clone[^\n;&|]{0,160}|gh repo clone[^\n;&|]{0,120}"
    r"|claude (?:plugin (?:install|marketplace add)|mcp add)[^\n;&|]{0,120}|(?:npm|bun|pnpm)\s+(?:i|install|add)\s+(?:-g|--global)[^\n;&|]{0,100}"
    r"|brew (?:install|tap)\s[^\n;&|]{0,100}|(?:curl|wget)[^\n|]{0,160}\|\s*(?:sudo )?(?:ba|z)?sh\b")


def commands(node):
    if isinstance(node, dict):
        kind = node.get("type")
        if kind == "tool_use" and node.get("name") == "Bash":
            yield str(node.get("input", {}).get("command", ""))
        elif kind in ("function_call", "local_shell_call", "custom_tool_call"):
            yield str(node.get("arguments") or node.get("input") or node.get("action") or "")
        else:
            for value in node.values():
                yield from commands(value)
    elif isinstance(node, list):
        for value in node:
            yield from commands(value)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--since", default=(datetime.date.today() - datetime.timedelta(days=30)).isoformat())
    since = parser.parse_args().since
    try:
        cutoff = datetime.datetime.strptime(since, "%Y-%m-%d").timestamp()
    except ValueError:
        print(f"검사 실패: 날짜 형식은 YYYY-MM-DD 다 ({since})")
        return 3
    hits = []
    for rel in IOCS["home_paths"]:
        if os.path.lexists(os.path.join(HOME, rel)):
            hits.append(("알려진 악성 경로", os.path.join(HOME, rel)))
    for base in (".vscode/extensions", ".cursor/extensions"):
        for name in os.listdir(os.path.join(HOME, base)) if os.path.isdir(os.path.join(HOME, base)) else []:
            if name.startswith(tuple(IOCS["vscode_extensions"])):
                hits.append(("알려진 악성 확장", os.path.join(HOME, base, name)))

    seen_dirs = 0
    fresh = []
    packages = set(IOCS["packages"])
    for root, dirs, files in os.walk(HOME):
        dirs[:] = [d for d in dirs if d not in SKIP]
        seen_dirs += 1
        parent = os.path.basename(root)
        if parent == "node_modules":
            hits += [("알려진 가짜 패키지", os.path.join(root, d)) for d in dirs if d in packages]
        if parent == "@tsconfig":
            for d in dirs:
                bad = [f for f in os.listdir(os.path.join(root, d)) if f.endswith((".js", ".mjs", ".cjs"))]
                hits += [("설정 전용 패키지에 실행 코드", os.path.join(root, d, f)) for f in bad]
        for known in IOCS["files"]:
            folder, name = os.path.split(known)
            if name in files and root.endswith("/" + folder):
                hits.append(("알려진 악성 파일 경로", os.path.join(root, name)))
        if "SKILL.md" in files and "node_modules" not in root:
            try:
                if os.stat(root).st_birthtime >= cutoff:
                    fresh.append(root)
            except OSError:
                pass

    own = os.path.dirname(HERE)
    read = 0
    for rel in AGENT_DIRS:
        for root, dirs, files in os.walk(os.path.join(HOME, rel)):
            if root.startswith(own):
                continue
            for name in files:
                path = os.path.join(root, name)
                if not name.endswith(TEXT) or os.path.islink(path):
                    continue
                try:
                    if os.path.getsize(path) > 8_000_000:
                        continue
                    text = open(path, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                read += 1
                hits += [("알려진 악성 문자열", f"{path} ({word})") for word in IOCS["strings"] if word in text]

    ran = {}
    logs = 0
    for pattern in (".claude/projects/**/*.jsonl", ".codex/sessions/**/*.jsonl"):
        for path in glob.glob(os.path.join(HOME, pattern), recursive=True):
            if os.path.getmtime(path) < cutoff:
                continue
            logs += 1
            for line in open(path, errors="replace"):
                if '"tool_use"' not in line and '_call"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                day = str(record.get("timestamp", ""))[:10] if isinstance(record, dict) else ""
                if day and day < since:
                    continue
                for command in commands(record):
                    for found in FETCH.findall(command):
                        ran.setdefault(" ".join(found.split())[:170], day)
    history = os.path.join(HOME, ".zsh_history")
    if os.path.exists(history):
        for line in open(history, errors="replace"):
            for found in FETCH.findall(line):
                ran.setdefault("(터미널) " + " ".join(found.split())[:160], "")

    print(f"악성 목록 기준일 {IOCS['updated']} · 확인 기간 {since} 이후")
    print(f"폴더 {seen_dirs:,} · 스킬·플러그인 파일 {read:,} · 대화 기록 {logs:,}개")
    print(f"\n## 악성 흔적 {len(hits)}건")
    for label, where in hits:
        print(f"- {label}: {where}")
    print(f"\n## 기간 안에 새로 생긴 스킬 폴더 {len(fresh)}개")
    groups = {}
    for path in fresh:
        groups.setdefault(os.sep.join(os.path.relpath(path, HOME).split(os.sep)[:5]), []).append(path)
    for prefix, paths in groups.items():
        if len(paths) > 5:
            print(f"- ~/{prefix}/ 아래 {len(paths)}개")
        else:
            for path in paths:
                print("-", path)
    print(f"\n## 실제로 실행된 외부 설치·내려받기 명령 {len(ran)}개")
    for command, day in sorted(ran.items(), key=lambda item: item[1]):
        print("-", day or "날짜 없음", command)
    print("\n확인하지 않은 곳: 다른 사용자 계정의 홈, 휴지통, 8MB 넘는 파일, 목록에 없는 수법")
    return 2 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
