import json, os, subprocess, sys, tempfile, shutil
from pathlib import Path

H = Path(__file__).resolve().parents[1]
fails = []


def run(hook, payload):
    r = subprocess.run(['/usr/bin/python3', f'{H}/{hook}'], input=json.dumps(payload), capture_output=True, text=True)
    dec = None
    if r.stdout.strip():
        dec = json.loads(r.stdout)['hookSpecificOutput']['permissionDecision']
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
# main 합치기
expect('main에서 merge', g('git merge dev'), 'ask')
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
    for folder in ('repo main', 'repo dev'):
        (root / folder).mkdir()
    fake = root / 'gh'
    fake.write_text('''#!/bin/bash
[[ "$1 $2 $3" == 'pr view 5' || "$1 $2 $3" == 'pr view 6' ]] || exit 1
printf '%s\\n' "$PWD" >> "${0%/*}/ghpwd"
case "$*" in *'--repo test/main'*) echo main; exit ;; *'--repo test/dev'*) echo dev; exit ;; esac
case "$PWD" in */'repo main') echo main ;; */'repo dev') echo dev ;; *) exit 1 ;; esac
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
        ('병합 이후 cd 가 있는 명령의 기존 판정', f"gh pr merge 5 && cd '{main}'", dev, 'ask'),
        ('OR 뒤 cd 를 dev 로 확정하지 않음', f"cd '{main}' || cd '{dev}' && gh pr merge 5", main, 'ask'),
        ('줄바꿈 뒤 OR 의 cd 를 dev 로 확정하지 않음', f"cd '{main}' ||\ncd '{dev}' && gh pr merge 5", main, 'ask'),
    ]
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
    finally:
        os.environ['PATH'] = original_path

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
open(f'{d}/conf.txt', 'w').write('host = 192.168.1.10\n'); sh(d, 'git', 'add', 'conf.txt')
expect('내부 IP', g('git commit -m "chore: 설정"'), 'deny'); sh(d, 'git', 'reset', '-q'); os.remove(f'{d}/conf.txt')
open(f'{d}/k.txt', 'w').write('password = "hunter2xyz"\n'); sh(d, 'git', 'add', 'k.txt')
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
open(f'{team}/k.txt', 'w').write('host = 192.168.1.10\n'); sh(team, 'git', 'add', 'k.txt')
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
shutil.rmtree(mg)

shutil.rmtree(signed_tmp)
shutil.rmtree(d)
print('\n실패', len(fails), fails)
sys.exit(1 if fails else 0)
