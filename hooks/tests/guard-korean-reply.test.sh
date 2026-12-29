#!/bin/bash
# guard-korean-reply.py 회귀 시험: 영어 보고는 막고, 식별자가 많은 한국어 보고·코드 블록은 통과
set -u
H="/usr/bin/python3 $(cd "$(dirname "$0")/.." && pwd)/guard-korean-reply.py"  # 이 시험 옆의 훅을 실행한다
T=$(mktemp -d /private/tmp/korean-guard.XXXXXX); trap 'rm -r "$T"' EXIT
export KOREAN_REPLY_STATE="$T/state"
fail=0
mk() { /usr/bin/python3 -c 'import json,sys; print(json.dumps({"type":"user","message":{"content":"진행해"}})); print(json.dumps({"type":"assistant","message":{"content":[{"type":"text","text":sys.argv[1]}]}}, ensure_ascii=False))' "$1" > "$T/t.jsonl"; }
check() { mk "$2"; out=$(printf '{"transcript_path":"%s"}' "$T/t.jsonl" | $H); if [ "$1" = block ] && ! grep -q '"block"' <<<"$out"; then echo "실패(막아야 함): $2"; fail=1; elif [ "$1" = pass ] && [ -n "$out" ]; then echo "실패(통과해야 함): $2"; fail=1; fi; }
check block "I opened the sample pull request, #123 (help page), and the checks are running on it. Both sample requests are now waiting."
check block "The sample worker can't run these tests in its sandbox, so I'll reproduce the failure myself first."
check pass "도움말 문서 PR #123 를 올렸고 검사가 돌고 있습니다."
check pass "필수 검사는 sample-job, unit-check, schema-check, page-build, style-check, page-check, image-build 입니다. 문서만 바꾸면 SKIPPED 로 끝나고 all-checks SUCCESS 면 통과입니다."
check pass $'확인했습니다.\n```\nconsole.log("this is a long english code block that should not count at all here")\n```'
mk "Finished the sample change and reading the new test results right now for you."
out=$(printf '{"transcript_path":"%s","stop_hook_active":true}' "$T/t.jsonl" | $H); [ -z "$out" ] || { echo "실패: 되돌린 뒤엔 다시 막지 않아야 함"; fail=1; }
[ $fail = 0 ] && echo "통과 6/6"

# 턴 중간 글(PreToolUse)과 거듭된 영어 답(Stop)
HOOK="${H#/usr/bin/python3 }" T="$T" /usr/bin/python3 - <<'PY' || fail=1
import json, os, subprocess, sys
HOOK, T = os.environ['HOOK'], os.environ['T']
EN = 'Now let me read the hook file and check how the turn boundary works before editing it.'
EN2 = 'The first check passed, so I will move on and run the remaining tests right now.'
EN3 = 'I will retry the same command again because the previous call was denied by the guard.'
EN4 = 'Everything looks fine here and I am going to call the next tool without any changes.'
KO = '훅 파일을 읽고 턴 경계를 어떻게 정하는지 확인하겠습니다.'
total = bad = n = 0

def user(text='진행해', **k): return dict({'type': 'user', 'message': {'content': text}}, **k)
def say(text, **k): return dict({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}, **k)
def use(size=0): return {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'Bash', 'input': {'command': 'x' * size}}]}}
def result(size=0): return {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': 'English words in a tool result ' + '가' * size}]}}

class Session:
    def __init__(self, *entries):
        global n
        n += 1
        self.id, self.path, self.prompt = f's{n}', f'{T}/s{n}.jsonl', 'p1'
        open(self.path, 'w').close()
        self.log(*entries)
    def log(self, *entries):
        with open(self.path, 'a', encoding='utf-8') as f:
            f.writelines((e if isinstance(e, str) else json.dumps(e, ensure_ascii=False)) + '\n' for e in entries)
    def call(self, event, **k):
        data = dict({'session_id': self.id, 'transcript_path': self.path, 'prompt_id': self.prompt, 'hook_event_name': event}, **k)
        r = subprocess.run(['/usr/bin/python3', HOOK], input=json.dumps(data), capture_output=True, text=True)
        if r.returncode or r.stderr:
            return 'ERROR ' + r.stderr[-300:]
        if not r.stdout:
            return 'pass'
        o = json.loads(r.stdout)
        return o.get('decision') or o['hookSpecificOutput']['permissionDecision']
    def tool(self, **k): return self.call('PreToolUse', tool_name='Bash', **k)
    def stop(self, last, **k): return self.call('Stop', last_assistant_message=last, **k)

def expect(name, got, want):
    global total, bad
    total += 1
    if got != want:
        bad += 1
        print('실패:', name, '->', got, '(기대', want, ')')

s = Session(user(), say(EN), use())
expect('도구 앞 영어 글은 막음', s.tool(), 'deny')
expect('같은 글로 두 번 막지 않음', s.tool(), 'pass')
s.log(result(), say(KO), use()); expect('한국어로 다시 쓰면 통과', s.tool(), 'pass')
expect('이미 막은 중간 글로 턴 끝을 막지 않음', s.stop('확인했습니다.'), 'pass')
s = Session(user(), say(KO), use()); expect('도구 앞 한국어 글', s.tool(), 'pass')
s = Session(user(), use()); expect('글 없는 도구 호출', s.tool(), 'pass')
s = Session(user(), say(EN), user('다음 일'), use()); expect('앞 턴의 글은 보지 않음', s.tool(), 'pass')
s = Session(user())
expect('글이 아직 기록에 없으면 통과', s.tool(), 'pass')
s.log(say(EN), use(), result(), use()); expect('늦게 적힌 글은 다음 호출에서 막음', s.tool(), 'deny')
s = Session(user(), say(EN)); expect('도구 때 못 잡은 중간 글은 턴 끝에서 막음', s.stop('확인했습니다.'), 'block')
s = Session(user(), say(EN), '{"type":"assistant","message":{"content":[{"type":"te'); expect('쓰는 중인 마지막 줄이 있어도 막음', s.tool(), 'deny')
s = Session(user(), '[1, 2]', '3', say(EN)); expect('객체가 아닌 줄이 있어도 막음', s.tool(), 'deny')

s = Session(user())
for i, t in enumerate((EN, EN2, EN3)):
    s.log(say(t), use()); expect(f'새 영어 글 {i + 1}번째', s.tool(), 'deny'); s.log(result())
s.log(say(EN4), use()); expect('요청 하나에서 네 번째는 통과(도구가 영영 막히지 않음)', s.tool(), 'pass')
expect('상한 뒤 남은 글은 턴 끝에서 막음', s.stop('확인했습니다.'), 'block')
s.log(user('다음 일'), say(EN4 + ' Again.'), use()); s.prompt = 'p2'; expect('새 요청이면 다시 셈', s.tool(), 'deny')

s = Session(user())
expect('영어 답 1번째', s.stop(EN), 'block')
expect('다시 쓴 답도 영어면 또 막음', s.stop(EN2, stop_hook_active=True), 'block')
expect('같은 영어 답을 되풀이해도 막음', s.stop(EN2, stop_hook_active=True), 'block')
expect('상한 3번 뒤에는 통과', s.stop(EN3, stop_hook_active=True), 'pass')
s.prompt = 'p2'; expect('새 요청의 영어 답', s.stop(EN3), 'block')
expect('다시 쓴 답이 한국어면 통과', s.stop('확인했습니다.', stop_hook_active=True), 'pass')
s = Session(user()); expect('다른 훅이 되돌린 뒤 처음 나온 영어 답도 막음', s.stop(EN, stop_hook_active=True), 'block')
s = Session(user(), say(EN)); expect('마지막 답이 기록에도 있을 때', s.stop(EN), 'block')
s.log(use()); expect('턴 끝에서 막은 글로 도구를 막지 않음', s.tool(), 'pass')

s = Session(user(), say(EN), use())
expect('서브에이전트의 도구 호출', s.tool(agent_id='a1', agent_type='Explore'), 'pass')
expect('서브에이전트의 끝', s.stop(EN, agent_id='a1'), 'pass')
expect('--agent 로 연 본 세션(agent_type 만)', s.tool(agent_type='reviewer'), 'deny')
s = Session(user(), say(EN, isSidechain=True)); expect('기록 속 서브에이전트 글', s.tool(), 'pass')

# 끝부분(256KB)보다 긴 턴, 한 줄이 끝부분보다 긴 경우, 한글이 조각 경계에서 잘리는 경우
s = Session(user('앞 턴'), say(EN2), user(), *[e for _ in range(40) for e in (use(20000), result(10000))])
expect('긴 턴: 새 글이 없으면 통과', s.tool(), 'pass')
s.log(say(EN), use()); expect('긴 턴의 끝에 쓴 영어 글', s.tool(), 'deny')
s = Session(user(), say(EN), use(400000)); expect('글 뒤 도구 입력이 끝부분보다 긴 경우', s.tool(), 'deny')
s = Session(user(), say(EN), use(), result(1000000)); expect('도구 때 읽는 상한 밖의 글', s.tool(), 'pass')
expect('상한 밖의 글도 턴 끝에서는 막음', s.stop('확인했습니다.'), 'block')
for pad in range(3):
    s = Session(user(), say(EN), result(87380), use(pad)); expect(f'조각 경계의 한글 {pad}', s.tool(), 'deny')
s = Session(user('앞 턴'), say(EN2), user(), use(300000)); expect('턴 시작이 앞 조각에 있을 때 앞 턴 글 제외', s.tool(), 'pass')

blocked = f'{T}/file'; open(blocked, 'w').close(); os.environ['KOREAN_REPLY_STATE'] = blocked
s = Session(user(), say(EN)); expect('횟수를 못 남기면 도구를 막지 않음', s.tool(), 'pass')
expect('횟수를 못 남겨도 첫 답은 막음', s.stop(EN), 'block'); expect('그다음은 통과', s.stop(EN, stop_hook_active=True), 'pass')
print(f'턴 중간·거듭된 답: 통과 {total - bad}/{total}')
sys.exit(1 if bad else 0)
PY
exit $fail
