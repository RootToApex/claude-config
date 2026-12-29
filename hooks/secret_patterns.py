"""비밀 값과 내부 IP 를 찾는 식. 커밋 검사(guard-git.py)와 공개 push 검사(guard-public-push.py)가 함께 쓴다."""
import re

# 알려진 토큰 모양. 앞이 낱말 중간이면(risk-…, task-…) 토큰이 아니고, 숫자가 하나도 없으면 이름으로 본다.
TOKEN = re.compile(r'(?<![A-Za-z0-9])(?:'
                   r'(?:sk-|sk_live_|rk_live_|github_pat_|glpat-|xox[abeprs]-)(?=[A-Za-z_-]*\d)[A-Za-z0-9_-]{16,}'
                   r'|(?:gh[pousr]_|gsk_|ntn_|secret_|hf_|npm_)(?=[A-Za-z]*\d)[A-Za-z0-9]{16,}'
                   r'|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{16,}'  # JWT
                   r'|A[KS]IA[A-Z0-9]{16}(?![A-Za-z0-9])|AIza[A-Za-z0-9_-]{35})')
PRIVATE_KEY = re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----')
# 네 자리가 다 있어야 IP 다(10.2.1 은 버전 번호).
PRIVATE_IP = re.compile(r'(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?!\.?\d)')

# 비밀을 담는 이름 뒤에 값이 바로 적힌 것. DB_PASSWORD, AWS_SECRET_ACCESS_KEY, clientSecret, "password": 까지 본다.
NAMED = re.compile(
    r'(?i:(?P<password>password|passwd|passphrase)|secret|api[_-]?key|access[_-]?key|private[_-]?key|token)'
    r'(?i:[_-]?(?:access|secret|key|base|value|prod|dev|test|staging|live|old|new))*\d*["\']?\s*(?:=>|:=|[:=])\s*'
    r'(?:(?P<quote>["\'])(?P<quoted>[!-~]{8,}?)(?P=quote)'
    r'|(?P<bare>[A-Za-z0-9_\-]{16,})(?![\w(.\[-]))')
# .env 처럼 `이름=값` 만 있는 줄은 따옴표가 없어도 그대로 값이다. 이름이 NOT_VALUE 로 끝나면 비밀이 아니라
# 그 파일·개수·주소다. 주소에 '@' 가 있으면 계정과 비밀번호가 들었을 수 있어 그대로 본다.
NOT_VALUE = r'(?:FILE|PATH|DIR|NAME|COUNT|LENGTH|SIZE|LIMIT|TTL|TIMEOUT|EXPIRY|URI|URL)'
ENV_LINE = re.compile(r'^\s*(?:export\s+|ENV\s+|-\s+)?(?P<name>[A-Z0-9_]*(?:PASSWORD|PASSWD|PASSPHRASE|SECRET|API_?KEY|ACCESS_?KEY|PRIVATE_?KEY|TOKEN)'
                      rf'(?:_(?!{NOT_VALUE}=[^@\s]*(?:\s|$))[A-Z0-9]+)*)=(?P<value>[^\s"\'$<>(){{}}\[\]]{{8,}})\s*(?:#.*)?$')
PLACEHOLDER = re.compile(r'(?i)^\$|\$[{(]|\{\{|^<.*>$|^%|\*{3}|\.{3}|x{4}|change[_-]?(?:me|this|it)|your[_-]|example|placeholder|dummy|sample|'
                         r'redacted|replace|^(?:password|passwd|secret|token|test|api[_-]?key|access[_-]?key)[\d!@#$%^&*.]*$|'
                         r'^(?:postgres|required|optional|undefined)$')
ENV_NAME = re.compile(r'[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+')  # 값이 아니라 환경 변수의 이름
WORDS = re.compile(r'[A-Za-z]+(?:[-_.][A-Za-z]+)+')  # access-token-one 처럼 낱말만 이은 것. 비밀번호로는 쓸 수 있다
PATH_PART = re.compile(r'[a-z0-9._:{}*-]+|[A-Za-z._:{}*-]+\d{0,2}')


def copies_name(name, value):
    """CSRF_TOKEN = "csrftoken" 처럼 이름을 그대로 옮긴 값인지."""
    name, value = (re.sub(r'[^a-z0-9]', '', text.lower()) for text in (name, value))
    return len(value) >= 8 and name.endswith(value)


def is_path(value):
    """두 칸이 넘는 경로인지. '/' 로 시작하는 base64 값과 가르려고, 칸마다 소문자 낱말이거나 숫자가 끝에만 있어야 한다."""
    head, *parts = value.rstrip('/').split('/')
    return head in ('', '~', '.', '..') and len(parts) > 1 and all(map(PATH_PART.fullmatch, parts))


def secret_kind(line):
    """줄에 든 비밀의 종류. 없으면 None. 찾은 값은 돌려주지 않는다."""
    if PRIVATE_KEY.search(line):
        return '개인 키'
    if any(not PLACEHOLDER.search(m.group()) for m in TOKEN.finditer(line)):
        return '토큰'
    env = ENV_LINE.match(line)
    values = [(env['name'], env['value'])] if env else []
    for m in NAMED.finditer(line):
        value = m['quoted'] or m['bare']
        # 따옴표가 없고 숫자가 거의 없으면 변수 이름으로 본다. 소문자만 20자 넘게 이은 비밀번호는 변수 이름에 없는 모양이다
        if (len(re.findall(r'\d', value)) > 1 or m['password'] and re.fullmatch('[a-z]{21,}', value)) if m['bare'] else \
                m['password'] or not WORDS.fullmatch(value):
            name = line[:m.start('quote') if m['quoted'] else m.start('bare')][-80:]
            values.append((re.search(r'[\w.-]*["\'\s:=>]*$', name)[0], value))
    if any(not (PLACEHOLDER.search(v) or ENV_NAME.fullmatch(v) or is_path(v) or copies_name(name, v)) for name, v in values):
        return '비밀번호·토큰류 값'
    return '내부 IP' if PRIVATE_IP.search(line) else None
