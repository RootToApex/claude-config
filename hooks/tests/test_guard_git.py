import json, os, subprocess, sys, tempfile, shutil

H = os.path.expanduser('~/.claude/hooks')
fails = []


def run(hook, payload):
    r = subprocess.run(['/usr/bin/python3', f'{H}/{hook}'], input=json.dumps(payload), capture_output=True, text=True)
    dec = None
    if r.stdout.strip():
        dec = json.loads(r.stdout)['hookSpecificOutput']['permissionDecision']
    return dec, r.returncode, r.stderr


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
expect('dev 있는데 main에서 따기', g('git switch -c feat/abc'), 'ask')
expect('dev에서 따기', g('git switch -c feat/abc dev'), None)
# main 합치기
expect('main에서 merge', g('git merge dev'), 'ask')
sh(d, 'git', 'switch', '-q', 'dev')
expect('한 명령에서 main으로 바꾼 뒤 merge', g('git switch main && git merge --ff-only dev'), 'ask')
expect('dev에서 merge', g('git merge feat/x'), None)
sh(d, 'git', 'switch', '-q', 'main')
expect('PR base 미지정', g('gh pr create --title x'), 'ask')
expect('PR base dev', g('gh pr create --base dev --title x'), None)
# 커밋 메시지
expect('좋은 커밋', g('git commit -m "[docs] 문서 정리"'), None)
expect('형식 없음', g('git commit -m "Rust: 추가"'), 'deny')
expect('영어', g('git commit -m "[feat] add thing"'), 'deny')
expect('등', g('git commit -m "[fix] 여러 문제 등 → 고침"'), 'deny')
expect('플러스', g('git commit -m "[fix] 가 고침 + 나 고침"'), 'deny')
expect('내부 번호', g('git commit -m "[fix] R01 빈 값을 막음"'), 'deny')
expect('AI 이름', g('git commit -m "[fix] codex 지적 반영"'), 'deny')
expect('-m 두 개', g('git commit -m "[fix] 가" -m "본문"'), 'deny')
expect('add와 묶음', g('git add . && git commit -m "[docs] 정리"'), 'deny')
# 스테이징 내용
os.makedirs(f'{d}/java/build'); open(f'{d}/java/build/A.class', 'w').write('x'); sh(d, 'git', 'add', '-f', 'java/build/A.class')
expect('산출물', g('git commit -m "[build] 빌드"'), 'deny'); sh(d, 'git', 'reset', '-q')
open(f'{d}/conf.txt', 'w').write('host = 192.168.1.10\n'); sh(d, 'git', 'add', 'conf.txt')
expect('내부 IP', g('git commit -m "[chore] 설정"'), 'deny'); sh(d, 'git', 'reset', '-q'); os.remove(f'{d}/conf.txt')
open(f'{d}/k.txt', 'w').write('password = "hunter2xyz"\n'); sh(d, 'git', 'add', 'k.txt')
expect('비밀번호', g('git commit -m "[chore] 설정"'), 'deny'); sh(d, 'git', 'reset', '-q'); os.remove(f'{d}/k.txt')
open(f'{d}/k.ps1', 'w').write('$secret = [regex]::Match($a, "x")\n'); sh(d, 'git', 'add', 'k.ps1')
expect('코드 속 secret 변수는 통과', g('git commit -m "[chore] 설정"'), None); sh(d, 'git', 'reset', '-q'); os.remove(f'{d}/k.ps1')
os.makedirs(f'{d}/go'); os.makedirs(f'{d}/rust')
open(f'{d}/go/a.go', 'w').write('package a\n'); open(f'{d}/rust/a.rs', 'w').write('fn a(){}\n'); sh(d, 'git', 'add', 'go', 'rust')
expect('여러 영역', g('git commit -m "[refactor] 정리"'), 'ask'); sh(d, 'git', 'reset', '-q')
sh(d, 'git', 'add', 'go/a.go')
expect('fix인데 시험 없음', g('git commit -m "[fix] 끊김 → 고침"'), 'ask')
open(f'{d}/go/a_test.go', 'w').write('package a\n'); sh(d, 'git', 'add', 'go')
expect('fix + 시험', g('git commit -m "[fix] 끊김 → 고침"'), None); sh(d, 'git', 'commit', '-qm', 'go')
open(f'{d}/go/a_test.go', 'a').write('func TestX(t *testing.T) { t.Skip("x") }\n'); sh(d, 'git', 'add', 'go')
expect('시험 끄기', g('git commit -m "[test] 정리"'), 'ask'); sh(d, 'git', 'reset', '-q', '--hard')
expect('git 아닌 명령', g('ls -la'), None)

# 마이그레이션
mdir = f'{d}/java/res/migration'; os.makedirs(mdir)
open(f'{mdir}/V1__tables.sql', 'w').write('-- a\n'); open(f'{mdir}/V3__new.sql', 'w').write('-- b\n')
sh(d, 'git', 'add', f'{mdir}/V1__tables.sql'); sh(d, 'git', 'commit', '-qm', 'm')
expect('커밋된 마이그레이션 수정', run('guard-migration.py', {'tool_input': {'file_path': f'{mdir}/V1__tables.sql'}})[0], 'deny')
expect('새 마이그레이션 수정', run('guard-migration.py', {'tool_input': {'file_path': f'{mdir}/V3__new.sql'}})[0], None)
expect('일반 sql', run('guard-migration.py', {'tool_input': {'file_path': f'{d}/README.md'}})[0], None)

# 쓴 파일 경고
big = f'{d}/go/big.go'; open(big, 'w').write('x\n' * 401)
expect('401줄 경고', run('warn-edit.py', {'tool_input': {'file_path': big}})[1], 2)
open(big, 'w').write('x\n' * 400)
expect('400줄 통과', run('warn-edit.py', {'tool_input': {'file_path': big}})[1], 0)
os.makedirs(f'{d}/docs/sa')
md = f'{d}/docs/sa/overview.md'
open(md, 'w').write('# a\n```mermaid\nflowchart LR\n  A-->B\n```\n')
expect('테마 없는 mermaid', run('warn-edit.py', {'tool_input': {'file_path': md}})[1], 2)
open(md, 'w').write('# a\n```mermaid\n%%{init: {"theme": "neutral"}}%%\nflowchart LR\n  A-->B\n```\n')
expect('neutral mermaid', run('warn-edit.py', {'tool_input': {'file_path': md}})[1], 0)
open(md, 'w').write('# 구조\n글만 있음\n')
expect('sa 문서에 그림 없음', run('warn-edit.py', {'tool_input': {'file_path': md}})[1], 2)

shutil.rmtree(d)
print('\n실패', len(fails), fails)
sys.exit(1 if fails else 0)
