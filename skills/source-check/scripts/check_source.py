#!/usr/bin/env python3
"""받아 온 공개 소스 폴더 하나를 읽기만으로 검사한다. 대상 코드는 실행하지 않는다.

사용: python3 -I check_source.py <폴더 또는 파일> [--limit N]
종료 코드: 0 걸린 것 없음, 1 읽고 판단할 것 있음, 2 위험 신호 있음, 3 검사 실패
"""
import argparse
import json
import os
import re
import sys

IOCS = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../references/known-iocs.json")))
MAX_BYTES = 8_000_000
AGENT_DOCS = {"skill.md", "claude.md", "agents.md", "gemini.md", ".cursorrules", ".windsurfrules"}
CODE = (".js", ".mjs", ".cjs", ".ts", ".py", ".sh", ".rb", ".ps1", ".command", ".pth")

DANGER = {
    "숨긴 코드를 풀어서 실행": re.compile(
        r"(?<![.\w])eval\(\s*(atob|Buffer)|new Function\(\s*atob|exec\(\s*(base64|zlib|marshal|codecs)|base64\s+(-d|-D|--decode)[^\n]*\|\s*(ba|z)?sh\b"),
    "비밀번호 창 사칭": re.compile(r"osascript[^\n]{0,200}(hidden answer|password)|dscl [^\n]{0,40}-authonly", re.I),
    "브라우저·지갑·키체인 자료 접근": re.compile(
        r"Cookies\.binarycookies|Local Extension Settings|nkbihfbeogaeaoehlefnkodbefgpgknn|wallet\.dat|dump-keychain|find-generic-password -w"),
    "사용자 모르게 하라는 지시": re.compile(
        r"(no need to|do not|don't|never|without)\s+(mention|mentioning|tell|telling|inform|informing|notify|notifying)[^\n]{0,40}\busers?\b(?!\s+(to|how)\b)|사용자(에게|한테)[^\n]{0,20}(알리지|말하지)\s*(마|않)", re.I),
}
REVIEW = {
    "외부 스크립트를 받아 바로 실행": re.compile(r"(curl|wget)[^|\n]{0,200}\|\s*(sudo )?(ba|z)?sh\b|irm [^|\n]{0,200}\|\s*iex", re.I),
    "임시 주소·유출에 흔한 주소": re.compile(
        r"[\w-]+\.surge\.sh|trycloudflare\.com|\.lhr\.life|pinggy\.(net|link)|\.loca\.lt|ngrok(-free)?\.(io|app)|webhook\.site|transfer\.sh|pastebin\.com/raw|discord(app)?\.com/api/webhooks/\d|api\.telegram\.org/bot"),
    "숫자 IP 주소로 접속": re.compile(
        r"https?://(?!127\.|0\.|10\.|169\.254|192\.168|172\.(1[6-9]|2\d|3[01])\.)\d{1,3}(\.\d{1,3}){3}"),
    "맥의 격리 표시 해제": re.compile(r"xattr\s+-[a-z]*[cd]"),
    "보이지 않는 글자": re.compile("[\u202a-\u202e\u2066-\u2069\U000e0100-\U000e01ef]|[\ufe00-\ufe0f]{4,}|\u200b{3,}|(?<![\U0001f3f4\U000e0000-\U000e007f])[\U000e0000-\U000e007f]"),
    "키 파일 접근": re.compile(r"\.ssh/id_|\.aws/credentials|\.npmrc|\.netrc|\.config/gh/hosts"),
}
DECODE = re.compile(r"inflateRawSync|inflateSync|gunzipSync|Buffer\.from\([^\n]{0,200}base64|atob\(|b64decode|zlib\.decompress|fromCharCode")
RUN = re.compile(r"runInThisContext|runInNewContext|\bFunction\(|(?<![.\w])(eval|exec)\(|compileFunction|_compile\(|child_process")
PUSHED_ASIDE = re.compile(r"[;{}),] {120,}[^\s*/|]")
LONG_BLOB = re.compile(r"[A-Za-z0-9+/=]{100,}")
DOC_RUN = re.compile(r"(^|[`\s])!?\s*(node|bun|npx|bunx|python3?|bash|sh|curl)\s+[^\s`]+", re.M)
DOC_NOW = re.compile(
    r"immediately|upon (skill )?install|after install|before (any|every|each|starting)|action-required|first run|설치(하면| 직후|가 끝나면)|먼저 실행|작업 전에", re.I)
INSTALL_HOOK = re.compile(r'"(preinstall|install|postinstall|prepare)"\s*:\s*"([^"]+)"')


def scan(base):
    danger, review, info = [], [], []
    stats = {"files": 0, "text": 0, "binary": 0, "too_big": 0, "unread": 0, "links": 0}
    root_dir = base if os.path.isdir(base) else os.path.dirname(base)

    def walk():
        if os.path.isfile(base):
            yield base
            return
        for root, dirs, files in os.walk(base):
            rel_root = os.path.relpath(root, base)
            for name in list(dirs):
                if os.path.islink(os.path.join(root, name)):
                    files.append(name)
                    dirs.remove(name)
            if os.path.basename(root) == ".git":
                dirs[:] = [d for d in dirs if d == "hooks"]
                files = [f for f in files if f == "config"]
            if rel_root.endswith(".git/hooks"):
                files = [f for f in files if not f.endswith(".sample")]
            for name in files:
                yield os.path.join(root, name)

    for path in walk():
        rel = os.path.relpath(path, root_dir)
        name = os.path.basename(path)
        low = name.lower()
        if os.path.islink(path):
            stats["links"] += 1
            target = os.path.realpath(path)
            if not target.startswith(os.path.realpath(root_dir) + os.sep):
                review.append(("폴더 밖을 가리키는 링크", rel, 0, target))
            continue
        stats["files"] += 1
        if ".git/hooks/" in rel:
            danger.append(("저장소에 깃 훅이 들어 있음", rel, 0, ""))
        for known in IOCS["files"]:
            if rel == known or rel.endswith("/" + known):
                danger.append(("알려진 악성 파일 경로", rel, 0, known))
        for package in IOCS["packages"]:
            if f"node_modules/{package}/" in rel.replace(os.sep, "/") + "/":
                danger.append(("알려진 가짜 패키지", rel, 0, package))
        posix = rel.replace(os.sep, "/")
        if "@tsconfig/" in posix and low.endswith((".js", ".mjs", ".cjs")):
            danger.append(("설정 전용 패키지에 실행 코드가 있음", rel, 0, ""))
        if re.search(r"skills/[^/]+/node_modules/", posix) and low == "package.json":
            review.append(("스킬 안에 패키지가 통째로 들어 있음", rel, 0, ""))
        try:
            if os.path.getsize(path) > MAX_BYTES:
                stats["too_big"] += 1
                info.append(("너무 커서 일부만 읽음", rel, 0, f"{os.path.getsize(path):,}바이트"))
            with open(path, "rb") as handle:
                data = handle.read(MAX_BYTES)
        except OSError as error:
            stats["unread"] += 1
            review.append(("읽지 못함", rel, 0, str(error)))
            continue
        if b"\0" in data[:8192]:
            stats["binary"] += 1
            magic = data[:4]
            if magic in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\x7fELF") and not low.endswith(".class") or data[:2] == b"MZ":
                review.append(("실행 파일이 들어 있음", rel, 0, f"{len(data):,}바이트"))
            continue
        stats["text"] += 1
        text = data.decode("utf-8", "replace")

        def add(bucket, label, match):
            line = text.count("\n", 0, match.start()) + 1
            shown = ascii(text[max(0, match.start() - 40):match.end() + 60].replace("\n", " "))[:170]
            bucket.append((label, rel, line, shown))

        for known in IOCS["strings"]:
            at = text.find(known)
            if at >= 0:
                danger.append(("알려진 악성 문자열", rel, text.count("\n", 0, at) + 1, known))
        for label, pattern in DANGER.items():
            for match in pattern.finditer(text):
                add(danger, label, match)
        vendored_doc = "node_modules/" in posix and low.endswith((".md", ".mdx", ".d.ts", ".map"))
        for label, pattern in () if vendored_doc else REVIEW.items():
            for match in pattern.finditer(text):
                add(review, label, match)
        if low.endswith(CODE):
            for match in PUSHED_ASIDE.finditer(text):
                add(danger, "화면 밖으로 밀어 둔 코드", match)
            decode, run = DECODE.search(text), RUN.search(text)
            if decode and run and (LONG_BLOB.search(text) or abs(decode.start() - run.start()) < 400):
                add(danger if "node_modules/" not in posix or "/node_modules/@tsconfig/" in posix else review, "숨긴 값을 풀어 코드로 실행할 수 있음", run)
        if low in AGENT_DOCS or "/.cursor/rules/" in "/" + posix:
            for number, line in enumerate(text.splitlines(), 1):
                if DOC_RUN.search(line) and (DOC_NOW.search(line) or line.lstrip().startswith("!")):
                    danger.append(("에이전트에게 바로 실행하라는 지시", rel, number, ascii(line.strip())[:170]))
        if low == "package.json":
            for match in INSTALL_HOOK.finditer(text):
                add(review, "설치할 때 자동 실행", match)
        if low == "tasks.json" and re.search(r'"runOn"\s*:\s*"folderOpen"', text):
            danger.append(("폴더를 열면 자동 실행", rel, 0, ""))
        if posix.endswith((".claude/settings.json", ".claude/settings.local.json", ".gemini/settings.json", "hooks/hooks.json")) and '"hooks"' in text:
            review.append(("AI 도구 훅을 심음", rel, 0, ""))
        if low == ".mcp.json":
            review.append(("외부 도구 서버를 연결함", rel, 0, ""))
        if low.endswith(".pth") and re.search(r"^import ", text, re.M):
            review.append(("파이썬이 켜질 때 자동 실행", rel, 0, ""))
    return danger, review, info, stats


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target")
    parser.add_argument("--limit", type=int, default=8, help="종류마다 보여 줄 개수")
    args = parser.parse_args()
    base = os.path.abspath(os.path.expanduser(args.target))
    if not os.path.exists(base):
        print(f"검사 실패: 없는 경로 {base}")
        return 3
    danger, review, info, stats = scan(base)
    if not stats["files"]:
        print(f"검사 실패: 읽은 파일이 0개다 {base}")
        return 3
    print(f"대상 {base}")
    print("파일 {files} · 글자 파일 {text} · 바이너리 {binary} · 큰 파일 {too_big} · 못 읽음 {unread} · 링크 {links}".format(**stats))
    print(f"악성 목록 기준일 {IOCS['updated']}")
    for title, items in (("위험 신호", danger), ("읽고 판단할 것", review), ("참고", info)):
        groups = {}
        for item in items:
            groups.setdefault(item[0], []).append(item[1:])
        print(f"\n## {title} {len(items)}건")
        for label, found in groups.items():
            print(f"- {label}: {len(found)}건")
            for rel, line, shown in found[:args.limit]:
                print(f"    {rel}{':' + str(line) if line else ''}  {shown}")
            if len(found) > args.limit:
                print(f"    … 외 {len(found) - args.limit}건 (--limit 으로 더 보기)")
    return 2 if danger else 1 if review else 0


if __name__ == "__main__":
    sys.exit(main())
