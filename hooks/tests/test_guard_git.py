import json, os, subprocess, sys, tempfile, shutil, time
from pathlib import Path

H = Path(__file__).resolve().parents[1]
fails = []


def run(hook, payload):
    r = subprocess.run(['/usr/bin/python3', f'{H}/{hook}'], input=json.dumps(payload), capture_output=True, text=True)
    dec = None
    if r.stdout.strip():
        dec = json.loads(r.stdout)['hookSpecificOutput'].get('permissionDecision', '알림')
    return dec, r.returncode, r.stderr


def reason(hook, payload):
    r = subprocess.run(['/usr/bin/python3', f'{H}/{hook}'], input=json.dumps(payload), capture_output=True, text=True)
    if not r.stdout.strip():
        return None, ''
    o = json.loads(r.stdout)['hookSpecificOutput']
    return o['permissionDecision'], o['permissionDecisionReason']


def expect_fix(name, got, want, needles):
    """결정이 want 이고 거절 문구에 고치는 법(needles 전부)이 들어 있는지."""
    dec, why = got
    expect(name, dec, want)
    missing = [n for n in needles if n not in why]
    expect(name + ' 문구에 고치는 법', missing, [])


def expect(name, got, want):
    ok = got == want
    print(('PASS' if ok else 'FAIL'), name, '->', got, '(want', want, ')')
    if not ok:
        fails.append(name)


def sh(cwd, *a):
    subprocess.run(list(a), cwd=cwd, check=True, capture_output=True)


d = tempfile.mkdtemp()
sh(d, 'git', 'init', '-q', '-b', 'main')
sh(d, 'git', 'config', 'user.name', 't'); sh(d, 'git', 'config', 'user.email', 't@t')
open(f'{d}/README.md', 'w').write('x\n'); sh(d, 'git', 'add', '.'); sh(d, 'git', 'commit', '-qm', 'init')

def g(cmd):
    return run('guard-git.py', {'tool_input': {'command': cmd}, 'cwd': d})[0]


def gw(cmd, cwd=None):
    return reason('guard-git.py', {'tool_input': {'command': cmd}, 'cwd': cwd or d})

# 브랜치 이름
expect('좋은 브랜치', g('git switch -c fix/empty-input'), None)
expect('날짜 브랜치', g('git switch -c fix/review-0101'), 'deny')
expect('split 브랜치', g('git checkout -b fix/x-split'), 'deny')
expect('type 없음', g('git checkout -b myfeature'), 'deny')
expect('대문자', g('git branch Fix/Abc'), 'deny')
expect('push 이름', g('git push -u origin fix/review-0101'), 'deny')
expect('리다이렉트는 이름 아님', g('git push -q -u origin fix/abc 2>&1 | grep x'), None)
expect('옛 브랜치 삭제는 허용', g('git push origin --delete fix/review-0101'), None)
expect('flaky-test 허용', g('git switch -c fix/flaky-test'), None)
# dev 기준
sh(d, 'git', 'branch', 'dev')
expect_fix('dev 있는데 main에서 따기', gw('git switch -c feat/abc'), 'deny', ['git switch -c feat/abc origin/dev', 'git switch dev'])
expect_fix('dev 있는데 main 기준을 적어 따기', gw('git branch feat/abc main'), 'deny', ['origin/dev'])
expect('origin/dev에서 따기', g('git switch -c feat/abc origin/dev'), None)
expect('dev에서 따기', g('git switch -c feat/abc dev'), None)
expect('--create= 로 만든 가지 이름', g('git switch --create=myfeature'), 'deny')
expect('worktree 가지 이름', g('git worktree add -b myfeature ../w dev'), 'deny')
expect('변수라 모르는 worktree 가지 이름', g('for n in a b; do git worktree add -b fix/$n ../$n dev; done'), None)
expect('같은 명령에서 정한 worktree 가지 이름', g('N=myfeature; git worktree add -b $N ../w dev'), 'deny')
expect('worktree 는 다른 작업 가지에 이어 딸 수 있음',g('git worktree add -b fix/next-step ../w fix/abc'), None)
expect('글 속 가지 이름은 만들기가 아님', g("cat > a.md <<'E'\ngit switch -c myfeature\nE"), None)
expect('줄바꿈 뒤 가지 이름', g('git fetch\ngit switch -c myfeature'), 'deny')
expect('가지 조회는 만들기가 아님', g('git branch --contains HEAD; git branch --merged origin/dev'), None)
# main 합치기
expect('main에서 merge', g('git merge dev'), 'ask')
expect('main에서 파일을 되돌린 뒤 merge', g('git checkout -- README.md && git merge dev'), 'ask')
expect('main에서 경로만 적어 되돌린 뒤 merge', g('git checkout README.md && git merge dev'), 'ask')
expect('main에서 merge 그만두기', g('git merge --abort'), None)
expect('main에서 줄바꿈 뒤 merge', g('ls\ngit merge dev'), 'ask')
sh(d, 'git', 'switch', '-q', 'dev')
expect('한 명령에서 main으로 바꾼 뒤 merge', g('git switch main && git merge --ff-only dev'), 'ask')
expect('dev에서 merge', g('git merge feat/x'), None)
sh(d, 'git', 'switch', '-q', 'main')
expect('PR base 미지정', g('gh pr create --title x'), 'ask')
expect('PR base main', g('gh pr create --base main --title x'), 'ask')
expect('PR base dev', g('gh pr create --base dev --title x'), None)

# 병합 판정은 가짜 gh 로만 확인한다. 같은 번호라도 폴더 또는 --repo 에 따라 base 가 다르다.
with tempfile.TemporaryDirectory(dir=d) as fixture:
    root = Path(fixture).resolve()
    for folder in ('repo main', 'repo dev', 'repo-main', 'repo-dev'):
        (root / folder).mkdir()
    fake = root / 'gh'
    fake.write_text('''#!/bin/bash
[[ "$1 $2 $3" == 'pr view 5' || "$1 $2 $3" == 'pr view 6' ]] || exit 1
printf '%s\\n' "$PWD" >> "${0%/*}/ghpwd"
case "$*" in *'--repo test/main'*) echo main; exit ;; *'--repo test/dev'*) echo dev; exit ;; esac
case "$PWD" in */repo[\\ -]main) echo main ;; */repo[\\ -]dev) echo dev ;; *) exit 1 ;; esac
''')
    fake.chmod(0o755)
    original_path = os.environ['PATH']
    os.environ['PATH'] = f'{root}:{original_path}'
    main, dev = root / 'repo main', root / 'repo dev'
    cases = [
        ('grep 검색어', "grep 'gh pr merge 5; gh pr merge 6' hooks", main, None),
        ('rg 뒤 && 실제 병합', "rg 'gh pr merge 5' hooks && gh pr merge 6", main, 'ask'),
        ('grep 뒤 세미콜론 실제 병합', "grep 'gh pr merge 5' hooks; gh pr merge 6", main, 'ask'),
        ('반복문 목록', "for c in 'gh pr merge 5'; do printf '%s' \"$c\"; done", main, None),
        ('반복문 본문', 'for n in 5; do gh pr merge 5; done', main, 'ask'),
        ('주석과 일반 인자', 'echo gh pr merge 5 # gh pr merge 6', main, None),
        ('cd 한 폴더 조회', f"cd '{main}' && gh pr merge 5", dev, 'ask'),
        ('두 번째 cd 에서 dev 병합', f"cd '{main}' && pwd; cd '{dev}' && gh pr merge 5", main, None),
        ('따옴표 --repo 우선', f"cd '{main}' && gh pr merge 5 --repo 'test/dev'", main, None),
        ('따옴표 -R 우선', f'cd "{dev}" && gh pr merge 5 -R "test/main"', dev, 'ask'),
        ('번호 없음', 'gh pr merge --repo test/dev', dev, 'ask'),
        ('설명 옵션의 숫자는 PR 번호가 아님', 'gh pr merge --body 5', dev, 'ask'),
        ('조회 실패', 'gh pr merge 7', dev, 'ask'),
        ('파일 heredoc', "cat > script <<'EOF'\ngh pr merge 5\nEOF", main, None),
        ('tee 로 파일에 쓰는 heredoc', 'tee script <<EOF\ngh pr merge 5\nEOF', main, None),
        ('셸 heredoc', 'bash <<EOF\ngh pr merge 5\nEOF', main, 'ask'),
        ('Python heredoc 본문 실행', "python3 - <<'EOF'\nimport os; os.system(\"gh pr merge 5\")\nEOF", main, 'ask'),
        ('Node heredoc 본문 실행', "node <<'EOF'\nrequire(\"child_process\").execSync(\"gh pr merge 5\")\nEOF", main, 'ask'),
        ('모르는 명령의 heredoc 본문', "reader <<'EOF'\ngh pr merge 5\nEOF", main, 'ask'),
        ('heredoc 이 cat 에서 Python 으로 전달됨',
         "cat <<'EOF' | python3\nimport os; os.system(\"gh pr merge 5\")\nEOF", main, 'ask'),
        ('heredoc 이 cat 과 tee 를 거쳐 Node 로 전달됨',
         "cat <<'EOF' | tee script | node\nrequire(\"child_process\").execSync(\"gh pr merge 5\")\nEOF", main, 'ask'),
        ('자료 명령끼리 잇는 heredoc', 'cat <<EOF | tee script\ngh pr merge 5\nEOF', main, None),
        ('cat 에 건넨 여기 문자열', 'cat <<< "gh pr merge 5"', main, None),
        ('Python 에 건넨 여기 문자열', "python3 - <<< 'import os; os.system(\"gh pr merge 5\")'", main, 'ask'),
        ('여기 문자열이 cat 에서 Node 로 전달됨',
         "cat <<< 'require(\"child_process\").execSync(\"gh pr merge 5\")' | node", main, 'ask'),
        ('heredoc 종료 뒤 실제 병합', "cat > script <<'EOF'\ngh pr merge 5\nEOF\ngh pr merge 6", main, 'ask'),
        ('셸에 전달한 병합 문자열', "sh -c 'gh pr merge 5'", main, 'ask'),
        ('절대 경로 셸로 전달', "/bin/bash -c 'gh pr merge 5'", main, 'ask'),
        ('확장되는 heredoc 본문의 명령 치환', 'cat > script <<EOF\n$(gh pr merge 5)\nEOF', main, 'ask'),
        ('eval 문자열', "eval 'gh pr merge 5'", main, 'ask'),
        ('xargs 인자', 'printf 5 | xargs gh pr merge', main, 'ask'),
        ('ssh 원격 명령', "ssh example.invalid 'gh pr merge 5'", main, 'ask'),
        ('env와 sudo 실행', 'env sudo gh pr merge 5', main, 'ask'),
        ('백틱 명령 치환', 'echo `gh pr merge 5`', main, 'ask'),
        ('source에 전달하기 전의 명령 치환', "source <(printf '%s' 'gh pr merge 5')", main, 'ask'),
        ('heredoc 으로 쓴 파일을 이어서 실행',
         "cat > script <<'EOF'\ntrue; gh pr merge 5\nEOF\n./script", main, 'ask'),
        ('heredoc 으로 쓴 Python 파일을 이어서 실행',
         "cat > script.py <<'EOF'\nimport os; os.system('true; gh pr merge 5; true')\nEOF\npython3 script.py", main, 'ask'),
        ('heredoc 으로 쓴 Makefile 을 이어서 실행',
         "cat > Makefile <<'EOF'\nall:\n\ttrue; gh pr merge 5\nEOF\nmake", main, 'ask'),
        ('여기 문자열로 쓴 파일을 이어서 실행', "cat <<< 'true; gh pr merge 5' > script; ./script", main, 'ask'),
        ('echo 로 쓴 파일을 이어서 실행', "echo 'true; gh pr merge 5' > script; ./script", main, 'ask'),
        ('printf 로 쓴 파일을 이어서 실행', "printf '%s\\n' 'true; gh pr merge 5' > script; ./script", main, 'ask'),
        ('printf -v 첨자 속 병합 문자열', "printf -v 'a[$(true; gh pr merge 5)]' x", main, 'ask'),
        ('printf -v 와 다른 자료 명령의 병합 문자열', "printf -v x value; echo 'true; gh pr merge 5'", main, 'ask'),
        ('작은따옴표 안의 달러 명령 치환', "echo '$(true; gh pr merge 5)'", main, 'ask'),
        ('작은따옴표 안의 백틱 명령 치환', "echo '`true; gh pr merge 5`'", main, 'ask'),
        ('gh 별칭 인자 속 병합', "gh alias set --shell zz 'true; gh pr merge 5' && gh zz", main, 'ask'),
        ('gh 별칭 인자 속 CD 실행', "gh alias set --shell zz 'gh workflow run cd ' && gh zz", main, None),
        ('상대 경로가 붙은 echo', "./echo 'true; gh pr merge 5'", main, 'ask'),
        ('절대 경로가 붙은 cat', "/tmp/x/cat 'true; gh pr merge 5'", main, 'ask'),
        ('따옴표로 감싼 echo', "'echo' 'true; gh pr merge 5'", main, 'ask'),
        ('따옴표로 감싼 gh 의 기존 판정', "'gh' pr merge 5", main, 'ask'),
        ('등호가 붙은 gh', '=gh pr merge 5', main, None),
        ('병합 이후 cd 는 병합 폴더를 바꾸지 않음', f"gh pr merge 5 && cd '{main}'", dev, None),
        ('셸 안의 dev 병합은 대상을 읽어 통과', "sh -c 'gh pr merge 5'", dev, None),
        ('괄호 안의 main 병합', '(gh pr merge 5)', main, 'ask'),
        ('-R 가 앞에 온 main 병합', 'gh pr -R test/main merge 5', dev, 'ask'),
        ('-R 가 앞에 온 dev 병합', 'gh pr -R test/dev merge 5', main, None),
        ('REST main 병합', 'gh api -X PUT repos/test/main/pulls/5/merge', dev, 'ask'),
        ('REST dev 병합', 'gh api -X PUT repos/test/dev/pulls/5/merge', main, None),
        ('REST 병합 여부 조회', 'gh api repos/test/main/pulls/5/merge', main, None),
        ('GraphQL 병합', "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'", dev, 'ask'),
        ('OR 뒤 cd 를 dev 로 확정하지 않음', f"cd '{main}' || cd '{dev}' && gh pr merge 5", main, 'ask'),
        ('줄바꿈 뒤 OR 의 cd 를 dev 로 확정하지 않음', f"cd '{main}' ||\ncd '{dev}' && gh pr merge 5", main, 'ask'),
        # dev 로 합치는 PR 인데 `cd ~/…` 를 못 읽어 묻던 결함. HOME 은 이 임시 폴더다.
        ('물결표 폴더의 dev 병합과 뒤따르는 조회',
         'cd ~/repo-dev && gh pr merge 5 --merge 2>&1 | tail -1; gh pr view 5 --json state --jq .state', main, None),
        ('물결표 폴더의 main 병합', 'cd ~/repo-main && gh pr merge 5 --merge 2>&1 | tail -1', dev, 'ask'),
        ('HOME 을 바꾼 물결표는 확정하지 않음', 'HOME=/x; cd ~/repo-dev && gh pr merge 5', main, 'ask'),
        ('다른 사용자의 물결표는 확정하지 않음', 'cd ~other/repo-dev && gh pr merge 5', main, 'ask'),
        ('물결표 뒤 변수는 확정하지 않음', 'cd ~/$X && gh pr merge 5', main, 'ask'),
        ('줄바꿈 뒤 dev 병합', f"cd '{dev}'\ngh pr merge 5", main, None),
        ('세미콜론 뒤 dev 병합', 'cd ~/repo-dev; gh pr merge 5', main, None),
        ('세미콜론 뒤 main 병합', 'cd ~/repo-main; gh pr merge 5', dev, 'ask'),
        ('없는 폴더로 옮긴 뒤 병합', 'cd ~/repo-none; gh pr merge 5', main, 'ask'),
        ('앞 명령이 실패하면 안 옮겨지는 cd', 'false && cd ~/repo-dev; gh pr merge 5', main, 'ask'),
        ('앞 명령 뒤 줄을 바꾼 cd', 'false &&\ncd ~/repo-dev; gh pr merge 5', main, 'ask'),
        ('OR 뒤에만 실행되는 cd', 'true || cd ~/repo-dev; gh pr merge 5', main, 'ask'),
        ('파이프 뒤 cd', 'true | cd ~/repo-dev; gh pr merge 5', main, 'ask'),
        ('뒤 cd 가 실패할 수 있는 목록', 'cd ~/repo-main && cd ~/repo-dev; gh pr merge 5', main, 'ask'),
    ]
    original_home = os.environ['HOME']
    os.environ['HOME'] = str(root)
    try:
        cmd = f"cd '{dev}' && gh pr merge 5; cd '{main}' && gh pr merge 5"
        expect('각 병합의 실행 폴더 조회', run('guard-git.py', {'tool_input': {'command': cmd}, 'cwd': str(dev)})[0], 'ask')
        queries = root / 'ghpwd'
        actual = queries.read_text().splitlines() if queries.exists() else []
        expect('가짜 gh 가 두 폴더를 순서대로 조회', actual, [str(dev), str(main)])
        for label, cmd, cwd, want in cases:
            dec, code, error = run('guard-git.py', {'tool_input': {'command': cmd}, 'cwd': str(cwd)})
            expect(label, dec, want)
            if code != 0:
                expect(label + ' 훅 실행', (code, error), (0, ''))
        expect_fix('main 병합의 문구', gw('gh pr merge 5', str(main)), 'ask', ['main'])
        expect_fix('조회 실패의 문구', gw('gh pr merge 7', str(dev)), 'ask', ['확인하지 못했다'])
        expect_fix('글 속 병합의 문구', gw("python3 - <<'E'\nimport os; os.system('gh pr merge 5')\nE", str(dev)), 'ask', ['글 안에'])
    finally:
        os.environ['PATH'] = original_path
        os.environ['HOME'] = original_home

# 커밋 메시지
expect('좋은 커밋', g('git commit -m "docs: 문서 정리"'), None)
expect('옛 [type] 형식 거부', g('git commit -m "[feat] 로그인 잠금"'), 'deny')
expect('범위 있는 커밋', g('git commit -m "fix(upload): 빈 파일을 두 번 올리던 문제를 막음"'), None)
expect('! 표시', g('git commit -m "feat(api)!: 응답 형식을 바꾼다"'), None)
expect('! 표시 범위 없음', g('git commit -m "feat!: 응답 형식을 바꾼다"'), None)
expect('대문자 type', g('git commit -m "Feat: 로그인 잠금"'), 'deny')
expect('없는 type', g('git commit -m "wip: 작업 중"'), 'deny')
expect('콜론 없음', g('git commit -m "feat 로그인"'), 'deny')
expect('한글 없음', g('git commit -m "feat: add login lock"'), 'deny')
expect('범위에만 한글', g('git commit -m "feat(로그인): add lock"'), 'deny')
expect('ci 통과', g('git commit -m "ci: 빌드 캐시를 켠다"'), None)
expect('style 통과', g('git commit -m "style: 들여쓰기를 맞춘다"'), None)
expect('ci 브랜치', g('git switch -c ci/build-cache dev'), None)
expect('style 브랜치', g('git switch -c style/indent dev'), None)
expect('형식 없음', g('git commit -m "Rust: 추가"'), 'deny')
expect('영어', g('git commit -m "feat: add thing"'), 'deny')
expect('등', g('git commit -m "fix: 여러 문제 등 → 고침"'), 'deny')
expect('플러스', g('git commit -m "fix: 가 고침 + 나 고침"'), 'deny')
expect('내부 번호', g('git commit -m "fix: R01 빈 값을 막음"'), 'deny')
expect('AI 이름', g('git commit -m "fix: codex 지적 반영"'), 'deny')
expect('-m 두 개', g('git commit -m "fix: 가" -m "본문"'), 'deny')
expect('add와 묶음', g('git add . && git commit -m "docs: 정리"'), 'deny')
# 스테이징 내용
os.makedirs(f'{d}/java/build'); open(f'{d}/java/build/A.class', 'w').write('x'); sh(d, 'git', 'add', '-f', 'java/build/A.class')
expect('산출물', g('git commit -m "build: 빌드"'), 'deny'); sh(d, 'git', 'reset', '-q')
os.makedirs(f'{d}/bin'); open(f'{d}/bin/run', 'w').write('#!/bin/sh\ngh pr merge 5\n'); sh(d, 'git', 'add', '-f', 'bin/run')
open(f'{d}/bin/run', 'w').write('작업 트리에는 shebang 없음\n')
expect('bin 스크립트는 통과', g('git commit -m "chore: 실행 스크립트를 고침"'), None); sh(d, 'git', 'reset', '-q')
open(f'{d}/bin/tool', 'wb').write(b'\xcf\xfa\xed\xfe binary'); sh(d, 'git', 'add', '-f', 'bin/tool')
expect('bin 바이너리는 거절', g('git commit -m "chore: 도구를 넣음"'), 'deny'); sh(d, 'git', 'reset', '-q')
os.makedirs(f'{d}/x/build/bin'); open(f'{d}/x/build/bin/run', 'w').write('#!/bin/sh\n'); sh(d, 'git', 'add', '-f', 'x/build/bin/run')
expect('build 아래 bin 은 거절', g('git commit -m "chore: 빌드 결과를 넣음"'), 'deny'); sh(d, 'git', 'reset', '-q')
open(f'{d}/conf.txt', 'w').write('host = 192.168.' + '0.12\n'); sh(d, 'git', 'add', 'conf.txt')
expect('내부 IP', g('git commit -m "chore: 설정"'), 'deny'); sh(d, 'git', 'reset', '-q'); os.remove(f'{d}/conf.txt')
open(f'{d}/k.txt', 'w').write('password = "hunter2' + 'xyz"\n'); sh(d, 'git', 'add', 'k.txt')
expect('비밀번호', g('git commit -m "chore: 설정"'), 'deny'); sh(d, 'git', 'reset', '-q'); os.remove(f'{d}/k.txt')
open(f'{d}/k.ps1', 'w').write('$secret = [regex]::Match($a, "x")\n'); sh(d, 'git', 'add', 'k.ps1')
expect('코드 속 secret 변수는 통과', g('git commit -m "chore: 설정"'), None); sh(d, 'git', 'reset', '-q'); os.remove(f'{d}/k.ps1')
os.makedirs(f'{d}/go'); os.makedirs(f'{d}/rust')
open(f'{d}/go/a.go', 'w').write('package a\n'); open(f'{d}/rust/a.rs', 'w').write('fn a(){}\n'); sh(d, 'git', 'add', 'go', 'rust')
expect('합치기 아님: MERGE_HEAD 없음', subprocess.run(['git', 'rev-parse', '-q', '--verify', 'MERGE_HEAD'], cwd=d).returncode, 1)
expect_fix('여러 영역', gw('git commit -m "refactor: 정리"'), 'deny', ['git restore --staged']); sh(d, 'git', 'reset', '-q')
sh(d, 'git', 'add', 'go/a.go')
expect_fix('fix인데 시험 없음', gw('git commit -m "fix: 끊김 → 고침"'), 'deny', ['같은 커밋', 'refactor'])
expect_fix('feat인데 시험 없음', gw('git commit -m "feat: 끊김 알림"'), 'deny', ['같은 커밋'])
expect('refactor는 시험 없어도 통과', g('git commit -m "refactor: 끊김 처리 정리"'), None)
open(f'{d}/go/a_test.go', 'w').write('package a\n'); sh(d, 'git', 'add', 'go')
expect('fix + 시험', g('git commit -m "fix: 끊김 → 고침"'), None); sh(d, 'git', 'commit', '-qm', 'go')
open(f'{d}/go/a_test.go', 'a').write('func TestX(t *testing.T) { t.Skip("x") }\n'); sh(d, 'git', 'add', 'go')
expect('시험 끄기', g('git commit -m "test: 정리"'), 'ask'); sh(d, 'git', 'reset', '-q', '--hard')
cmake = f'{d}/CMakeLists.txt'
open(cmake, 'w').write('add_test(NAME a COMMAND a)\nmy_test(b)\n'); sh(d, 'git', 'add', 'CMakeLists.txt')
expect('시험 추가는 시험 끄기 아님', g('git commit -m "test: 정리"'), None); sh(d, 'git', 'commit', '-qm', 'cmake')
open(cmake, 'w').write('# add_test(NAME a COMMAND a)\nmy_test(b)\n'); sh(d, 'git', 'add', 'CMakeLists.txt')
expect('add_test 주석 처리', g('git commit -m "test: 정리"'), 'ask'); sh(d, 'git', 'reset', '-q', '--hard')
open(cmake, 'w').write('add_test(NAME a COMMAND a)\n  #my_test(b)\n'); sh(d, 'git', 'add', 'CMakeLists.txt')
expect('my_test 주석 처리', g('git commit -m "test: 정리"'), 'ask'); sh(d, 'git', 'reset', '-q', '--hard')
open(cmake, 'w').write('# 시험 목록\nadd_test(NAME a COMMAND a) # add_test( 설명\nmy_test(b)\n'); sh(d, 'git', 'add', 'CMakeLists.txt')
expect('일반 주석과 줄 끝 설명은 시험 끄기 아님', g('git commit -m "test: 정리"'), None); sh(d, 'git', 'reset', '-q', '--hard')
expect('git 아닌 명령', g('ls -la'), None)

# 마이그레이션
mdir = f'{d}/java/res/migration'; os.makedirs(mdir)
open(f'{mdir}/V1__tables.sql', 'w').write('-- a\n'); open(f'{mdir}/V3__new.sql', 'w').write('-- b\n')
sh(d, 'git', 'add', f'{mdir}/V1__tables.sql'); sh(d, 'git', 'commit', '-qm', 'm')
expect('커밋된 마이그레이션 수정', run('guard-migration.py', {'tool_input': {'file_path': f'{mdir}/V1__tables.sql'}})[0], 'deny')
expect('새 마이그레이션 수정', run('guard-migration.py', {'tool_input': {'file_path': f'{mdir}/V3__new.sql'}})[0], None)
expect('일반 sql', run('guard-migration.py', {'tool_input': {'file_path': f'{d}/README.md'}})[0], None)

# Claude 서명: 정해 둔 저장소에서만, 모델명 없는 한 줄만
SIG = 'Co-Authored-By: Claude <noreply@anthropic.com>'


def trailer(cmd):
    return subprocess.run(['/bin/bash', f'{H}/guard-commit-trailers.sh'], input=json.dumps({'tool_input': {'command': cmd}}),
                          capture_output=True, text=True).returncode


signed_tmp = tempfile.mkdtemp(); signed = f'{signed_tmp}/brain'; os.makedirs(signed); sh(signed, 'git', 'init', '-q', '-b', 'dev')
ok_cmd = f'git commit -m "docs: 설명을 고침" -m "{SIG}"'
bad_cmd = ok_cmd.replace('Claude <', 'Claude Opus 5 <')
expect('서명 허용 저장소', gw(ok_cmd, signed)[0], None)
expect('서명: 그 밖의 저장소 거부', gw(ok_cmd)[0], 'deny')
expect('서명: 모델명 거부', gw(bad_cmd, signed)[0], 'deny')
expect('서명: 제목의 AI 이름 거부', gw(ok_cmd.replace('설명을', 'claude 설명을'), signed)[0], 'deny')
expect('서명 훅: 정해진 한 줄', trailer(ok_cmd), 0)
expect('서명 훅: 모델명', trailer(bad_cmd), 2)
expect('서명 훅: PR 본문', trailer(f'gh pr create --body x -m "{SIG}"'), 2)

# 쓴 파일 경고
big = f'{d}/go/big.go'; open(big, 'w').write('x\n' * 401)
expect('줄 수로는 경고하지 않음', run('warn-edit.py', {'tool_input': {'file_path': big}})[1], 0)
open(big, 'w').write('x\n' * 400)
expect('400줄 통과', run('warn-edit.py', {'tool_input': {'file_path': big}})[1], 0)
os.makedirs(f'{d}/docs/sa')
md = f'{d}/docs/sa/overview.md'
open(md, 'w').write('# a\n```mermaid\nflowchart LR\n  A-->B\n```\n')
expect('테마 없는 mermaid', run('warn-edit.py', {'tool_input': {'file_path': md}})[1], 0)
open(md, 'w').write('# a\n```mermaid\n%%{init: {"theme": "neutral"}}%%\nflowchart LR\n  A-->B\n```\n')
expect('테마를 고정한 mermaid', run('warn-edit.py', {'tool_input': {'file_path': md}})[1], 2)
open(md, 'w').write('# 구조\n글만 있음\n')
expect('sa 문서에 그림 없음', run('warn-edit.py', {'tool_input': {'file_path': md}})[1], 2)


# 팀 저장소(원격 소유자가 RootToApex 가 아닌 GitHub)는 형식 검사를 건너뛰고 안전 검사는 유지
def mkrepo(remote):
    r = tempfile.mkdtemp()
    sh(r, 'git', 'init', '-q', '-b', 'main')
    sh(r, 'git', 'config', 'user.name', 't'); sh(r, 'git', 'config', 'user.email', 't@t')
    if remote:
        sh(r, 'git', 'remote', 'add', 'origin', remote)
    return r

def gr(r, cmd):
    return run('guard-git.py', {'tool_input': {'command': cmd}, 'cwd': r})[0]

team = mkrepo('https://github.com/other-org/team-repo.git')
expect('팀: [feat] 형식 허용', gr(team, 'git commit -m "[feat] 팀 형식"'), None)
expect('팀: 영어 메시지 허용', gr(team, 'git commit -m "[fix] add thing"'), None)
expect('팀: feat/dummy#234 브랜치 허용', gr(team, 'git switch -c feat/dummy#234'), None)
expect('팀: Co-Authored-By 거부', gr(team, 'git commit -m "[feat] 팀 형식 Co-Authored-By: x"'), 'deny')
expect('팀: AI 이름 거부', gr(team, 'git commit -m "[feat] claude 가 고침"'), 'deny')
open(f'{team}/k.txt', 'w').write('host = 192.168.' + '0.12\n'); sh(team, 'git', 'add', 'k.txt')
expect('팀: 내부 IP 거부', gr(team, 'git commit -m "[chore] 설정"'), 'deny')
shutil.rmtree(team)
for label, remote in (('RootToApex', 'git@github.com:RootToApex/x.git'), ('원격 없음', None), ('ssh 별칭', 'my-remote:projects/botkit')):
    r = mkrepo(remote)
    expect(f'{label}: 옛 [feat] 거부', gr(r, 'git commit -m "[feat] 팀 형식"'), 'deny')
    expect(f'{label}: 브랜치 # 거부', gr(r, 'git switch -c feat/dummy#234'), 'deny')
    shutil.rmtree(r)


# 합치기 커밋(MERGE_HEAD 있음)은 여러 영역이어도 통과 — 일반 사본과 worktree 둘 다
mg = mkrepo(None)
open(f'{mg}/README.md', 'w').write('x\n'); sh(mg, 'git', 'add', '.'); sh(mg, 'git', 'commit', '-qm', 'init')
sh(mg, 'git', 'switch', '-q', '-c', 'feat/both')
os.makedirs(f'{mg}/go'); os.makedirs(f'{mg}/rust')
open(f'{mg}/go/a.go', 'w').write('package a\n'); open(f'{mg}/rust/a.rs', 'w').write('fn a(){}\n')
sh(mg, 'git', 'add', 'go', 'rust'); sh(mg, 'git', 'commit', '-qm', 'both')
sh(mg, 'git', 'switch', '-q', 'main')
sh(mg, 'git', 'merge', '-q', '--no-ff', '--no-commit', 'feat/both')
expect('합치기 중: MERGE_HEAD 있음', subprocess.run(['git', 'rev-parse', '-q', '--verify', 'MERGE_HEAD'], cwd=mg, capture_output=True).returncode, 0)
expect('합치기 커밋 여러 영역 통과', gr(mg, 'git commit -m "chore: 가지 합치기"'), None)
sh(mg, 'git', 'merge', '--abort')
os.makedirs(f'{mg}/go', exist_ok=True); os.makedirs(f'{mg}/rust', exist_ok=True)
open(f'{mg}/go/b.go', 'w').write('package a\n'); open(f'{mg}/rust/b.rs', 'w').write('fn b(){}\n')
sh(mg, 'git', 'add', 'go', 'rust')
expect('합치기 끝난 뒤 여러 영역은 다시 거절', gr(mg, 'git commit -m "refactor: 정리"'), 'deny')
sh(mg, 'git', 'reset', '-q'); os.remove(f'{mg}/go/b.go'); os.remove(f'{mg}/rust/b.rs')
wt = f'{mg}-wt'
sh(mg, 'git', 'worktree', 'add', '-q', '-b', 'chore/merge-wt', wt, 'main')
sh(wt, 'git', 'merge', '-q', '--no-ff', '--no-commit', 'feat/both')
expect('worktree 합치기 커밋 여러 영역 통과', gr(wt, 'git commit -m "chore: 가지 합치기"'), None)
expect('worktree 합치기 중 본 사본은 합치기 아님', subprocess.run(['git', 'rev-parse', '-q', '--verify', 'MERGE_HEAD'], cwd=mg, capture_output=True).returncode, 1)
sh(wt, 'git', 'merge', '--abort')
sh(mg, 'git', 'worktree', 'remove', '--force', wt)

# 시험 끄기: 확인 창은 main 에서 하는 커밋에만, 다른 가지는 알림만. 합치면서 따라온 줄은 main 에서만 묻는다
SKIPIF = 'import pytest\npytestmark = pytest.mark.skipif(not ok(), reason="x")\n'
def put(name, text):
    os.makedirs(os.path.dirname(f'{mg}/{name}'), exist_ok=True); open(f'{mg}/{name}', 'w').write(text); sh(mg, 'git', 'add', name)
COMMIT = 'git commit -m "chore: 최신 dev 를 합친다"'
sh(mg, 'git', 'switch', '-q', 'main'); sh(mg, 'git', 'branch', 'dev'); sh(mg, 'git', 'switch', '-q', '-c', 'feat/work', 'dev')
put('tests/test_own.py', SKIPIF)
expect('작업 가지의 시험 끄기는 알림', gr(mg, COMMIT), '알림')
expect('같은 명령에서 main 으로 옮긴 뒤의 시험 끄기', gr(mg, f'git switch main && {COMMIT}'), 'ask')
sh(mg, 'git', 'switch', '-q', 'dev')
expect('dev 의 시험 끄기는 알림', gr(mg, COMMIT), '알림')
sh(mg, 'git', 'commit', '-qm', 'skip')
for name in ('feat/work', 'main'):
    sh(mg, 'git', 'switch', '-q', name); sh(mg, 'git', 'merge', '-q', '--no-ff', '--no-commit', 'dev')
    expect(f'{name}: 합치면서 따라온 줄', gr(mg, COMMIT), 'ask' if name == 'main' else None)
    put('tests/test_new.py', SKIPIF.replace('"x"', '"새로 끔"'))
    expect(f'{name}: 합치는 김에 새로 끈 줄', gr(mg, COMMIT), 'ask' if name == 'main' else '알림')
    sh(mg, 'git', 'rm', '-q', '-f', 'tests/test_new.py'); sh(mg, 'git', 'merge', '--abort')
shutil.rmtree(mg)

# 커밋에 실제로 들어갈 내용을 검사하는지
cr = mkrepo(None)


def wr(name, data):
    os.makedirs(os.path.dirname(f'{cr}/{name}') or cr, exist_ok=True)
    open(f'{cr}/{name}', 'wb').write(data if isinstance(data, bytes) else data.encode())


def staged_case(name, data, cmd='git commit -m "chore: 설정"'):
    wr(name, data); sh(cr, 'git', 'add', '-f', name)
    got = gw(cmd, cr)
    sh(cr, 'git', 'reset', '-q', '--hard')
    return got


wr('a.txt', 'x\n'); wr('b.txt', 'y\n'); sh(cr, 'git', 'add', '.'); sh(cr, 'git', 'commit', '-qm', 'init')
IP, PW = '192.168.' + '0.12', 'hunter2' + 'xyz'
for flags in ('--amend --no-edit', '--amend', '--amend -C HEAD'):
    c = f'git commit {flags}'
    expect(f'{flags}: 바뀐 것 없음', gr(cr, c), None)
    expect(f'{flags}: 산출물', staged_case('java/build/A.class', 'x', c)[0], 'deny')
    expect(f'{flags}: 내부 IP', staged_case('c.txt', f'host = {IP}\n', c)[0], 'deny')
    expect(f'{flags}: 시험 없는 소스는 제목을 몰라 막지 않음', staged_case('x.go', 'package a\n', c)[0], None)
expect('amend 새 제목도 내용 검사', staged_case('c.txt', f'host = {IP}\n', 'git commit --amend -m "chore: 설정"')[0], 'deny')

wr('a.txt', f'host = {IP}\n')
for c in ('git commit -a -m "chore: 설정"', 'git commit --all -m "chore: 설정"', 'git commit -qa -m "chore: 설정"',
          'git commit -a --amend --no-edit', 'git commit -m "chore: 설정" a.txt', 'git commit a.txt -m "chore: 설정"',
          'git commit -m "chore: 설정" -- a.txt', 'git commit -o a.txt -m "chore: 설정"',
          'git commit -m "chore: 설정" a.txt 2>&1 | tail -3'):
    expect_fix(c, gw(c, cr), 'deny', ['git add <경로>', 'git add -u'])
expect('-am 거절', gr(cr, 'git commit -am "chore: 설정"'), 'deny')
# 스테이징하지 않은 변경은 옵션 없는 커밋에 들어가지 않으므로 막지 않는다. 경로로 잘못 읽기 쉬운 모양도 통과
for c in ('git commit -m "chore: 설정"', 'git commit -q -m "chore: 설정" 2>&1 | tail -3', 'git commit -m "chore: 설정" > out.txt 2>&1',
          'git commit -m "chore: 설정" &>/dev/null; git status', 'git commit -m "chore: 설정"\ngit log --oneline a.txt',
          'git commit \\\n  -m "chore: 설정"', 'git commit -m "chore: 설정" # a.txt 를 고침', '(cd . && git commit -m "chore: 설정")',
          'git commit --author "가 <a@b>" -m "chore: 설정" --date now', 'git commit -m "chore: 설정" -uno -S --no-verify',
          'git commit -m "chore: a.txt -a 설명"'):
    expect('통과: ' + c, gr(cr, c), None)
sh(cr, 'git', 'reset', '-q', '--hard')
wr('new.txt', f'host = {IP}\n')
expect('추적하지 않는 파일은 커밋에 안 들어가 막지 않음', gr(cr, 'git commit -m "chore: 설정"'), None); os.remove(f'{cr}/new.txt')

# 읽을 수 없는 바이트·바이너리가 섞여도 정상 커밋은 통과하고, 그 옆의 비밀은 잡는다
cp949 = '한글 주석\n'.encode('cp949')
expect('cp949 파일 통과', staged_case('c.txt', cp949)[0], None)
expect('바이너리 통과', staged_case('c.dat', b'\x00\xff\xfe\x01' * 50)[0], None)
expect('cp949 파일 속 내부 IP', staged_case('c.txt', cp949 + f'host = {IP}\n'.encode())[0], 'deny')
expect('줄 안의 폼피드 뒤 내부 IP', staged_case('c.txt', f'x\x0chost = {IP}\n')[0], 'deny')
expect("'++' 로 시작하는 줄의 내부 IP", staged_case('c.txt', f'++ host = {IP}\n')[0], 'deny')
expect('한글 이름의 산출물', staged_case('한글.class', 'x')[0], 'deny')

# 거절 문구에는 종류와 파일 이름만
for body, kind in ((f'host = {IP}\n', '내부 IP'), (f'password = "{PW}"\n', '비밀번호'),
                   ('-----BEGIN RSA ' + 'PRIVATE KEY-----\n', '개인 키')):
    got = staged_case('설정/내 값.txt', body)
    expect_fix(f'비밀 문구: {kind}', got, 'deny', [kind, '설정/내 값.txt'])
    expect(f'비밀 문구에 값 없음: {kind}', [v for v in (IP, IP[:7], PW, PW[:4], 'BEGIN') if v in got[1]], [])

# 조회 실패는 거절, 저장소가 아닌 자리와 커밋이 아닌 명령은 그대로
real_git = shutil.which('git')
with tempfile.TemporaryDirectory() as fk:
    def fake_git(body):
        open(f'{fk}/git', 'w').write(f'#!/bin/bash\nif [[ " $* " == *" diff "* ]]; then {body}; fi\nexec {real_git} "$@"\n')
        os.chmod(f'{fk}/git', 0o755)
    old_path = os.environ['PATH']; os.environ['PATH'] = f'{fk}:{old_path}'
    try:
        for label, body, why in (('실패', 'echo "fatal: index file corrupt" >&2; exit 128', 'index file corrupt'),
                                 ('본문만 실패', '[[ "$*" == *--name-only* ]] || exit 1', '종료 코드 1'),
                                 ('시간 초과', 'exec sleep 30', '시간 초과')):
            fake_git(body)
            for c in ('git commit -m "chore: 설정"', 'git commit --amend --no-edit'):
                expect_fix(f'조회 {label}: {c}', gw(c, cr), 'deny', [why, '--stat'])
        fake_git('exit 128')
        expect('조회가 실패해도 다른 git 명령은 그대로', gr(cr, 'git log --oneline -1'), None)
    finally:
        os.environ['PATH'] = old_path
with tempfile.TemporaryDirectory() as plain:
    for c in ('git commit -m "docs: 정리"', 'git commit --amend --no-edit', 'git commit -a -m "docs: 정리"', 'cd none && git commit -m "docs: 정리"'):
        expect('저장소 아님: ' + c, gr(plain, c), None)
    expect('저장소 아님: 메시지 형식은 그대로 거절', gr(plain, 'git commit -m "x"'), 'deny')
expect_fix('변수로 적은 폴더', gw('git -C $P/brain commit -m "docs: 정리"', cr), 'deny', ['절대 경로'])

# 앞에 다른 말이 붙은 커밋과, 커밋처럼 보이는 글
BAD, OK = 'git commit -m "엉터리"', 'git commit -m "docs: 정리"'
for form in ('ls\n{}', '({})', '{{ {}; }}', 'A=1 {}', 'env A=1 {}', 'time {}', 'if true; then {}; fi', 'echo "$({})"',
             "bash -c '{}'", 'nice -n 10 {}', 'git status | tail -1; {}', "bash <<'E'\n{}\nE"):
    expect('검사함: ' + form, gr(cr, form.format(BAD)), 'deny')
    expect('바른 커밋: ' + form, gr(cr, form.format(OK)), None)
expect('절대 경로 git', gr(cr, '/usr/bin/' + BAD), 'deny')
for c in (f"echo '{BAD}'", f"cat > a.md <<'E'\n{BAD}\nE", f"grep '; {BAD}' a.md", f'ls # {BAD}',
          f"{OK} && cat > a.md <<'E'\ngit commit -F x\nE", f"{OK} && git log --oneline -1; git add a.txt",
          f"python3 - <<'E'\nx = 'git add a'\nE\n{OK}"):
    expect('막지 않음: ' + c, gr(cr, c), None)
expect('add 가 앞줄에 있음', gr(cr, f'git add a.txt\n{OK}'), 'deny')
wr('c.txt', f'host = {IP}\n'); sh(cr, 'git', 'add', 'c.txt')
for c in (f'cd {cr} && {OK}', f'cd / && ls; cd {cr} && {OK}', f'S={cr}; cd $S && {OK}', f'S={cr}; git -C $S commit -m "docs: 정리"',
          f'cd {cr} &>/dev/null && {OK}', f'cd {cr} &>>/tmp/l && {OK}', f"cat > /tmp/x.sh <<'E'\ncd {cr} && {OK}\nE\nbash /tmp/x.sh",
          f"cat > /tmp/x.sh <<'E'\ncd {cr} && {OK}\nE\nchmod +x /tmp/x.sh; /tmp/x.sh"):
    expect('커밋이 도는 폴더의 내용을 봄: ' + c.replace(cr, 'R'), run('guard-git.py', {'tool_input': {'command': c}, 'cwd': '/'})[0], 'deny')
for c in (f'cd "$(git rev-parse --show-toplevel)" && {OK}', f'git -C "$(pwd)" {OK[4:]}'):
    expect_fix('지금 폴더의 내용을 봄: ' + c, gw(c, cr), 'deny', ['c.txt'])
sh(cr, 'git', 'reset', '-q', '--hard')
for c in (f'cd "$(git rev-parse --show-toplevel)" && {OK}', f'git -C "$(pwd)" {OK[4:]}'):
    expect('지금 폴더의 바른 커밋: ' + c, gr(cr, c), None)
for c in (f"find docs -name '*.md' -exec git add {{}} + && {OK}", f"python3 -c \"import os; os.system('git add a.txt')\" && {OK}",
          f"python3 - <<'E'\nimport subprocess\nsubprocess.run(['git', '-C', '.', 'add', 'a.txt'])\nE\n{OK}",
          f"cat > x.sh <<'E'\ngit add a.txt\nE\nsh x.sh; {OK}"):
    expect_fix('다른 프로그램으로 하는 add: ' + c, gw(c, cr), 'deny', ['따로 실행'])
expect('add 가 아닌 find 실행', gr(cr, f"find docs -name '*.md' -exec git log {{}} + ; {OK}"), None)
expect_fix('반복문의 폴더', gw('for r in a b; do git -C $r commit -m "docs: 정리"; done', cr), 'deny', ['절대 경로'])

# 비밀 값: 이름에 앞말이 붙은 것, JSON, 토큰은 막고, 빈 값·예시·버전 번호·코드는 막지 않는다
for body in (f'DB_PASSWORD={PW}', f'AWS_SECRET_ACCESS_KEY={"wJalrXUtnFEMI9K7" * 2}', f'{{"password": "{PW}"}}', 'x ghp_' + 'a1B2' * 9):
    got = staged_case('c.txt', body + '\n')
    expect_fix('비밀 값: ' + body[:14], got, 'deny', ['c.txt'])
    expect('비밀 값이 문구에 없음: ' + body[:14], body[-9:] in got[1], False)
for body in ('DB_PASSWORD=', 'DB_PASSWORD=${DB_PASSWORD}', 'DB_PASSWORD=<your-password>', '"version": "10.2.1"',
             'token = ' + 'parseAuthorizationHeader(request)', 'password = os.environ["DB_PASSWORD"]',
             'CSRF_TOKEN = "csrftoken"', 'RESET_PASSWORD = ' + '"/users/reset-password"', 'PASSWORD_FILE=/run/secrets/db_password_1'):
    expect('비밀 아님: ' + body, staged_case('c.txt', body + '\n')[0], None)
expect('A4 용지는 내부 번호가 아님', gr(cr, 'git commit -m "docs: A4 용지 크기를 적는다"'), None)
expect('내부 번호는 그대로 거절', gr(cr, 'git commit -m "docs: B12 를 고친다"'), 'deny')

# 함께 쓰는 모듈이 없거나 깨지면 바꾸는 명령은 거절하고 읽기만 하는 명령은 막지 않는다
CHANGING = (OK, f'git -C x {OK[4:]}', 'ls && git -c "a.b=c d" merge dev', 'git merge --no-ff dev', 'gh pr merge 5 --merge', 'gh pr -R o/r merge 5',
            'gh -R o/r pr create --base dev', 'gh api -X PUT repos/o/r/pulls/5/merge', 'gh pr create --title x', 'git push', 'git -C /a push origin x',
            'git \\\n push origin x', 'git switch -c fix/a dev', 'git switch --create=fix/a', 'git checkout -qb fix/a', 'git branch fix/a dev',
            'git branch -f fix/a', 'git worktree add -b fix/a ../a dev', '(git push)', "bash -c 'git push'")
READING = ('git status', 'git log --merges --oneline', "git log --grep 'push'", 'git merge-base a b', 'git merge --abort', 'git branch', 'git branch -a',
           'git branch --merged dev', 'git branch -d fix/a', 'git branch 2>&1 | head', 'git stash push', 'git switch dev', 'git checkout main',
           'git worktree list', 'gh pr view 5', 'gh pr list --search merge', 'gh pr checks 5; ls', 'gh api repos/o/r/pulls/5/merge', 'gh run list')
MODULES = ('shell_commands.py', 'secret_patterns.py', 'docs_first.py')
for missing in MODULES:
    for state in ('없음', '깨짐') if missing == 'shell_commands.py' else ('없음',):
        with tempfile.TemporaryDirectory() as alone:
            for name in ('guard-git.py', *MODULES):
                if name != missing:
                    shutil.copy(f'{H}/{name}', alone)
                elif state == '깨짐':
                    open(f'{alone}/{name}', 'w').write('(')
            for c in CHANGING + READING:
                r = subprocess.run(['/usr/bin/python3', f'{alone}/guard-git.py'], capture_output=True, text=True,
                                   input=json.dumps({'tool_input': {'command': c}, 'cwd': cr}))
                expect(f'{missing} {state}: {c}', '"deny"' in r.stdout, c in CHANGING)
with tempfile.TemporaryDirectory() as alone:
    shutil.copy(f'{H}/guard-git.py', alone)
    started = time.monotonic()
    subprocess.run(['/usr/bin/python3', f'{alone}/guard-git.py'], capture_output=True, text=True,
                   input=json.dumps({'tool_input': {'command': 'git ' + '-c ' * 5000 + "'" * 5000 + 'gh ' * 5000}, 'cwd': cr}))
    expect('오류 때의 글자 검사가 긴 글에서 느려지지 않음', time.monotonic() - started < 5, True)
shutil.rmtree(cr)

shutil.rmtree(signed_tmp)
shutil.rmtree(d)
print('\n실패', len(fails), fails)
sys.exit(1 if fails else 0)
