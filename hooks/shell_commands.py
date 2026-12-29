"""셸 명령을 실행하지 않고 글로만 읽는다. 커밋·push·배포 훅이 함께 쓴다.

읽는 고리는 하나(walk)이고 쓰는 법이 둘이다.
- shell_commands(): 확실히 읽을 수 있는 모양만 읽고, 아니면 Uncertain 으로 멈춘다. PR 병합·배포 판정이 쓴다.
- all_commands(): 멈추지 않고 괄호·$(…)·if·for·bash -c·env 안까지 들어가 실행될 수 있는 명령을 모두 모은다.
  명령으로 풀지 못한 글도 함께 주되, 실행되지 않는 글(echo·grep 인자, 커밋 메시지, 파일에 쓰기만 하는 글)은 뺀다.
"""

import itertools
import os.path
import re
import sys
from typing import NamedTuple, Optional


class Uncertain(ValueError):
    def __init__(self, reinterprets=False):
        super().__init__()
        self.reinterprets = reinterprets


class Word(NamedTuple):
    text: str
    quoted: bool = False
    dynamic: bool = False
    assignment: bool = False


class Command(NamedTuple):
    words: list
    cwd: Optional[str]  # None 이면 실행 폴더를 알 수 없다
    conditional_cwd: bool = False
    chain: int = 0  # && 로만 이어진 묶음의 번호. 같으면 앞 명령이 성공해야 뒤 명령이 돈다


class Found:
    """all_commands 가 모으는 것."""
    def __init__(self):
        self.commands = []
        self.unread = []   # 명령으로 풀지 못한 (글, 어디에 넘겼는지). 언어 이름, 셸처럼 실행하는 것이나 못 읽은 문법이면 빈 글, 모르는 명령이면 '?'
        self.written = {}  # 같은 명령에서 echo·heredoc 으로 쓴 파일 이름 → 본문
        self.unclear = {}  # 값을 하나로 정할 수 없는 변수 → 그 값이 될 수 있는 글
        self.ran = set()   # 셸이나 경로로 실행한 파일 이름
        self.read = set()  # 셸로 이미 읽은 스크립트의 (본문, 실행 폴더)
        self.chains = itertools.count(1)
        self.opaque = False  # 무엇이 실행되는지 글만으로 알 수 없는 자리가 있다

    def texts(self, unknown=True):
        """실행될 수 있는 글. unknown 이 거짓이면 모르는 명령에 넘긴 글(기록 도구의 설명 등)은 뺀다."""
        return [text for text, language in self.unread if (unknown if language == '?' else not language)] + self.code()

    def code(self):
        """다른 언어의 코드 가운데 프로그램을 부르거나, 이어서 실행하는 파일의 이름이 있는 것."""
        return [text for text, language in self.unread if language not in ('', '?') and (
                RUNS_PROGRAM.search(text) or (language[:6] != 'python' and BACKTICK_RUN.search(text))
                or any(re.search(rf'(?<![\w.]){re.escape(name)}(?!\w)', text) for name in self.ran))]


REINTERPRETS = set('bash sh zsh dash ksh fish eval xargs source . ssh env exec sudo parallel watch nohup time '
                   'command builtin'.split())
SHELLS = set('bash sh zsh dash ksh fish'.split())
CODE_RUNNER = re.compile(r'(?:((?:python|perl|ruby|php)[\d.]*|node|deno|bun|osascript)|ssh|parallel|watch|find|su)$')
VARIABLE_GIT = re.compile(r'\$\{?(?:\w+_)?GIT(?:_\w+)?(?::-[^}]*)?\}?$', re.I)
KEYWORDS = set('if then elif else while until do ! { } done fi esac coproc'.split())
WRAPPERS = set('env exec sudo nohup time command builtin nice timeout gtimeout caffeinate stdbuf xargs doas setsid '
               'noglob nocorrect'.split())
# gh 옵션은 동작 앞에도 올 수 있다(gh pr -R 저장소 merge 5).
GH_OPTIONS = r'(?:[ \t\r\n]+(?:(?:-R|--repo)(?:[ \t]+|=)|-)[^\s;&|]+)*'
MERGE_TEXT = re.compile(rf'gh{GH_OPTIONS}[ \t\r\n]+pr{GH_OPTIONS}[ \t\r\n]+merge(?=[ \t\r\n;&|\'"`()]|$)')
# The release guard's legacy rerun pattern also matches a rerun prefix.
DEPLOY_TEXT = re.compile(rf'gh{GH_OPTIONS}\s+(?:(?:pr{GH_OPTIONS}\s+merge|workflow{GH_OPTIONS}\s+run)\b|run{GH_OPTIONS}\s+rerun)')
DEPLOY_ACTIONS = {('pr', 'merge'), ('run', 'rerun'), ('workflow', 'run')}
CD_WORKFLOWS = {'cd', 'cd.yml', '123456789'}
DATA_COMMANDS = set('echo printf cat tee grep egrep fgrep rg ls head tail wc mkdir cd pwd true false : uniq cut touch'.split())
FILTERS = set('sort sed jq tr pbcopy less nl column diff cmp basename dirname'.split())  # 받은 글을 실행하지 않는 명령
# 받은 글을 적거나 찾기만 하는 기록 도구. 이름만 같은 다른 폴더의 프로그램은 믿지 않는다
RECORD_FOLDER, RECORD_TOOLS = '~/Developer/projects/brain/bin', {'rec', 'recall', 'brain', 'brain-rec'}
# 받은 글을 명령으로 실행할 수 있는 git·gh 하위 명령
GIT_RUNNERS = set('config bisect rebase submodule filter-branch difftool mergetool for-each-repo'.split())
GH_RUNNERS = {'alias', 'extension'}
RUNS_PROGRAM = re.compile(r'subprocess|do shell script|(?:system|popen\w*|run|call|check_output|exec\w*|spawn\w*)\s*\(|'
                          r'\b(?:system|exec|sh)\s*[\'"]|[\'"]git[\'"]\s*,', re.I)
BACKTICK_RUN = re.compile(r'`[^`\n]*\bg(?:it|h)\b|%x|\bqx\b')  # 파이썬에서는 백틱이 실행이 아니다
OTHER_SCRIPT = re.compile(r'#!.*(?:python|perl|ruby|php|node|deno|bun|osascript)')
INLINE_INPUTS = {'<<', '<<-', '<<<'}
# &>·&>> 와, zsh 가 덮어쓰기에 붙이는 !·| (>!, >>|, &>! 등)까지 한 기호로 읽는다
OPERATORS = re.compile(r'(?:[0-9]+(?=[<>]))?(?:<<<|<<-|<<|<>|<&|>>?&?[|!]?|<)|&>>?[|!]?|&&|\|\||\|&|;;|[\n;&|()]')
WRITES = re.compile(r'&?>>?&?[|!]?$')
ASSIGNMENT = re.compile(r'[A-Za-z_][A-Za-z_0-9]*=')
VARIABLE = re.compile(r'\$(?:(\w+)|\{(\w+)\})')
ANSI_C = re.compile(r"'((?:[^'\\]|\\.)*)'", re.S)


def read_word(source, i, inner=None):
    """낱말 하나. inner 가 있으면 $(…)·`…` 안을 그 함수로 읽고 이어 간다. 없으면 Uncertain."""
    start = i
    value, quote, quoted, dynamic = [], '', False, False
    while i < len(source):
        ch = source[i]
        if not quote and ch in ' \t\n;&|()<>':
            break
        i += 1
        if ch == quote:
            quote = ''
        elif quote == "'":
            value.append(ch)
        elif ch == '\\':
            if i == len(source):
                raise Uncertain()
            escaped = source[i]
            if quote and escaped not in '\\"$`\n':
                value.append(ch)
                continue
            if escaped != '\n':
                value.append(escaped)
                quoted = True
            i += 1
        elif ch in "'\"" and not quote:
            quote, quoted = ch, True
        elif ch == '`' or (ch == '$' and source[i:i + 1] == '('):
            if not inner:
                raise Uncertain(reinterprets=True)
            begin = i - 1
            if ch == '$':
                i = inner(source, i + 1, True)
            else:
                while i < len(source) and source[i] != '`':
                    i += 2 if source[i] == '\\' else 1
                inner(source[begin + 1:i].replace('\\`', '`'))
                i += 1
            value.append(source[begin:i])
            dynamic = True
        else:
            if ch == '$':
                following = source[i:i + 1]
                if following in ('{', '[') or (following in ("'", '"') and not quote):
                    if not inner:
                        raise Uncertain()
                    if following == '{':
                        begin, depth = i - 1, 0
                        while i < len(source):
                            depth += {'{': 1, '}': -1}.get(source[i], 0)
                            i += 2 if source[i] == '\\' else 1
                            if not depth:
                                break
                        value.append(source[begin:i])
                        dynamic = True
                        continue
                    ansi = ANSI_C.match(source, i) if following == "'" else None
                    if ansi:
                        value.append(ansi[1].replace('\\n', '\n').replace("\\'", "'"))
                        quoted, i = True, ansi.end()
                        continue
                    if following == '"':
                        continue
            dynamic |= ch == '$' or (not quote and ch in '*?[{~')
            value.append(ch)
    if quote:
        raise Uncertain()
    return Word(''.join(value), quoted, dynamic, bool(ASSIGNMENT.match(source, start))), i, not value and not quoted


def cd_path(word, source):
    """Return the literal target of a cd argument, expanding only an unquoted leading ~/. Empty means unknown."""
    if not word.dynamic:
        return word.text
    if word.text in ('$(pwd)', '$(git rev-parse --show-toplevel)'):
        return '.'  # 저장소 맨 위는 지금 폴더와 같은 저장소다
    if (word.quoted or re.search(r'\bHOME=', source) or not (word.text == '~' or word.text.startswith('~/'))
            or re.search(r'[$*?[{~]', word.text[1:])):
        return ''
    return os.path.expanduser(word.text)


def expand(word, variables):
    """같은 명령에서 정한 변수를 그 값으로 바꾼다. 다 바뀌어 남은 기호가 없으면 확정된 낱말로 본다."""
    if not word.dynamic:
        return word
    text = VARIABLE.sub(lambda m: variables.get(m[1] or m[2]) or m[0], word.text)
    return word._replace(text=text, dynamic=text == word.text or bool(re.search(r'[$`*?[{~]', text)))


def remember(words, variables):
    """`S=/경로` 처럼 값만 정하는 명령을 기억한다. 값을 모르거나 다른 값으로 바뀌면 모르는 변수로 둔다."""
    for word in words:
        if word.assignment:
            name, _, value = word.text.partition('=')
            if value.startswith('~/') and not word.quoted:
                value, word = os.path.expanduser(value), word._replace(dynamic='$' in value)
            word = expand(word._replace(text=value), variables)
            known = not word.dynamic and variables.get(name, word.text) == word.text
            variables[name] = word.text if known else None


def unwrap(words):
    """실제로 실행되는 낱말들과 앞에 붙은 대입. if·do 같은 예약어와 env·time·sudo·xargs 를 걷어낸다."""
    assigned = []
    while words:
        head = words[0]
        name = os.path.basename(head.text)
        if head.assignment:
            assigned.append(head)
            words = words[1:]
        elif not head.quoted and head.text in KEYWORDS:
            words = words[1:]
        elif not head.quoted and head.text == 'function':
            words = words[2:]
        elif name in WRAPPERS:
            # 감싸는 명령의 옵션과 값은 따지지 않는다. 뒤에 처음 나오는 아는 명령을 실행할 명령으로 본다.
            words = words[1:]
            known = next((n for n, w in enumerate(words) if w.assignment or runs(os.path.basename(w.text))), None)
            if known is None:  # 모르는 명령을 감쌌거나 아무것도 감싸지 않았다
                return words, assigned if words else []
            words = words[known:]
        else:
            break
    return words, assigned


def runs(name):
    return (name in ('git', 'gh', 'eval', 'source', '.') or name in SHELLS or name in WRAPPERS or name in DATA_COMMANDS
            or bool(CODE_RUNNER.match(name)))


def only_text(words, data_receiver, cwd, source):
    """받은 인자와 입력을 실행하지 않는 명령인지. 모르는 명령은 실행할 수 있다고 본다."""
    head, name = words[0].text, os.path.basename(words[0].text)
    if name in RECORD_TOOLS and os.path.normpath(os.path.join(cwd or '', cd_path(words[0], source))) == \
            os.path.join(os.path.expanduser(RECORD_FOLDER), name):
        return True
    call = git_call(Command(words, None))
    if call:
        return call[1] not in GIT_RUNNERS and not any('!' in c or c.startswith('alias.') for c in call[3])
    if name == 'gh':
        return not GH_RUNNERS & set(gh_action(Command(words, None))[0][:1])
    return name == 'git' or ((data_receiver or name in FILTERS) and head in (name, f'/bin/{name}', f'/usr/bin/{name}'))


def shell_commands(source, cwd):
    """Return argv and the directory at each command. Unsupported syntax uses the old guards."""
    return walk(source, 0, cwd, None, {})[0]


def all_commands(source, cwd):
    """실행될 수 있는 명령 목록과, 명령으로 풀지 못했지만 실행될 수 있는 글 목록. 폴더는 앞의 cd 가 됐다고 보고 따진다.
    거절하는 훅이 쓰므로 모르는 명령에 넘긴 글은 뺀다. 묻는 훅이 쓰는 push_calls() 는 그것도 본다."""
    found = read_all(source, cwd)
    return found.commands, found.texts(unknown=False)


def read_all(source, cwd):
    found = Found()
    walk(source, 0, cwd, found, {'HOME': os.path.expanduser('~')})
    return found


def walk(source, i, cwd, found, variables, nested=False):
    """source 를 i 부터 읽어 (명령들, 멈춘 자리)를 돌려준다. nested 면 짝이 되는 닫는 괄호에서 멈춘다.
    found 가 없으면 엄격하게 읽어, doubt() 를 만나는 곳에서 멈춘다."""
    commands = found.commands if found else []
    words, spans, documents = [], [], []
    deploy_heads = set()
    pipeline_inputs = []
    stage, last_unknown = 0, -1
    redirect, for_header, loops = '', False, 0
    cd_in_list, or_rhs, conditional_cwd = False, False, False
    all_data, has_redirect, use_legacy = True, False, False
    saw_cd, merge_before_cd = False, False
    # A list that starts with a cd to an existing directory leaves later lists in that directory.
    list_start, sure_cd = True, False
    in_case, out_file, piped = False, '', []
    chain = next(found.chains) if found else 0
    # 파이프로 이은 명령들에서 글을 받아 실행할 수 있는 것(shell, 언어 이름, other), 출력을 알 수 없는 것이 있는지, 나온 낱말들
    reader, unknown_output, names = '', False, set()

    def reads(kind):
        nonlocal reader, unknown_output
        # 앞 명령이 무엇을 내보낼지 모르는데 그것을 받아 실행한다
        found.opaque |= stage > 0 and (unknown_output or kind == 'shell')
        reader, unknown_output = reader or kind, True

    def doubt(reinterprets=False):
        if not found:
            raise Uncertain(reinterprets)

    def inner(text, start=0, nested=False):
        return walk(text, start, cwd, found, dict(variables), nested)[1]

    def run_file(name):
        """같은 명령에서 쓴 스크립트를 셸로 읽는다. 스스로를 부르는 글이 끝없이 돌지 않게 같은 글은 한 번만 읽는다."""
        body = found.written.get(name)
        if body is not None and not OTHER_SCRIPT.match(body):
            names.discard(name)  # 명령으로 읽었으니 글로 다시 남기지 않는다
            if (body, cwd) not in found.read:
                found.read.add((body, cwd))
                inner(body)

    while i <= len(source):
        end = i == len(source)
        ch = '\n' if end else source[i]
        if ch in ' \t':
            i += 1
            continue
        if ch == '#':
            newline = source.find('\n', i)
            i = len(source) if newline < 0 else newline
            continue
        match = None if end else OPERATORS.match(source, i)
        if not end and not match:
            start = i
            try:
                word, i, continuation = read_word(source, i, inner if found else None)
            except Uncertain as exc:
                if found:  # 이 줄은 못 읽었다. 남은 글을 남겨 두고 다음 줄부터 다시 읽는다
                    found.unread.append((source[start:], ''))
                    newline = source.find('\n', start)
                    i, redirect = len(source) if newline < 0 else newline, ''
                    continue
                if redirect in INLINE_INPUTS and not exc.reinterprets:
                    raise Uncertain(reinterprets=True) from exc
                raise
            if continuation:
                continue
            use_legacy |= '$(' in word.text or '`' in word.text
            if redirect:
                if redirect in INLINE_INPUTS:
                    pipeline_inputs.append((stage, redirect, word))
                elif WRITES.match(redirect) and not re.fullmatch(r'\d+|-', word.text):
                    out_file = out_file or os.path.basename(word.text)
                elif redirect == '<':
                    names.add(os.path.basename(word.text))
                redirect = ''
            else:
                words.append(word)
                spans.append((start, i))
                # Keep the fallback even if a wrapper's later arguments cannot be tokenized.
                if (os.path.basename(word.text) in REINTERPRETS and
                        all(w.assignment or w == Word('do') for w in words[:-1])):
                    doubt(reinterprets=True)
            continue

        op = match[0] if match else '\n'
        i += len(op)
        if redirect or op in ('(', ')', ';;'):
            doubt(reinterprets=bool(op == '(' and i >= 2 and source[i - 2] in '<>'))
            if op == '(':
                begin, array = i, bool(words and words[-1].assignment and source[i - 2] == '=')
                i = walk(source, i, None, Found(), {}, True)[1] if array else inner(source, i, True)
                if redirect or array:  # 프로세스 치환이나 배열 값
                    words.append(Word(source[begin - 2:i], dynamic=True))
                    spans.append((begin - 2, i))
                elif not source[begin:i - 1].strip():
                    words, spans = [], []  # 함수 이름. 본문은 뒤에서 명령으로 읽는다
                else:
                    reads('other')  # 괄호로 묶은 명령들이 받는 글과 내보내는 글은 따지지 않는다
                redirect = ''
                continue
            redirect = ''
            head = words[0] if words else Word('')
            if op == ')' and head != Word('esac') and (in_case or head == Word('case')):
                in_case, words, spans = True, [], []  # case 의 갈래 이름
                continue
        if '<' in op or '>' in op:
            has_redirect = True
            redirect = op.lstrip('0123456789')
            continue

        data_receiver = False
        has_command = bool(words) or has_redirect
        head = words[0].text if words and not words[0].quoted else ''
        if found and head in ('case', 'esac'):
            in_case = head == 'case'
        if for_header:
            if head != 'do':
                if words or op != '\n':
                    raise Uncertain()
                continue
            for_header = False
            words = words[1:]
            spans = spans[1:]
            head = words[0].text if words and not words[0].quoted else ''
        if head == 'for' and found:
            variables.update({w.text: None for w in words[1:2]})  # 도는 값마다 달라 하나로 정할 수 없다
            found.unclear.update({w.text: ' ; '.join(v.text for v in words[3:]) for w in words[1:2]})
        elif head == 'for':
            if (len(words) < 2 or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', words[1].text)
                    or (len(words) > 2 and words[2] != Word('in')) or op not in (';', '\n')):
                raise Uncertain()
            loops += 1
            for_header = True
        elif head == 'done' and len(words) == 1 and loops:
            loops -= 1
        elif words:
            if found:
                words, assigned = unwrap(words)
                if not words or words[0].text in ('export', 'local', 'declare', 'readonly', 'typeset'):
                    remember(assigned or words[1:], variables)
                    for w in assigned or words[1:]:
                        name, _, value = w.text.partition('=')
                        found.unclear[name] = found.unclear.get(name, '') + ' ; ' + value
                    if pipeline_inputs:
                        reads('other')  # `done <<E` 처럼 묶음이 글을 받는다
                    words = []
                given = [w.text for w in assigned]
                given += [found.unclear.get(m[1] or m[2], '') for w in words if w.dynamic for m in VARIABLE.finditer(w.text)]
                words = [expand(w, variables) for w in words]
                head = words[0].text if words else ''
                names |= {os.path.basename(w.text) for w in words} | ({'Makefile', 'makefile'} if head == 'make' else set())
                # 다른 저장소·스테이징을 가리키게 하는 환경 변수가 붙으면 실행 폴더만으로는 알 수 없다
                assigned = [w for w in assigned if w.text.startswith(('GIT_DIR=', 'GIT_INDEX_FILE=', 'GIT_WORK_TREE='))]
            else:
                assigned = words[0].assignment
                while words and words[0].assignment:
                    words = words[1:]
                    spans = spans[1:]
            if words:
                executable = os.path.basename(words[0].text)
                if executable in REINTERPRETS:
                    doubt(reinterprets=True)
                if (words[0].dynamic or head in ('if', 'then', 'elif', 'else', 'fi', 'while', 'until',
                                                'case', 'select', 'function', '{', '}', '[[', '!', 'coproc')):
                    doubt()
                start, stop = spans[0]
                data_receiver = not assigned and (executable if found else source[start:stop]) in DATA_COMMANDS
                if executable == 'printf' and any(w.text.startswith('-v') for w in words[1:]):
                    data_receiver = False  # A variable subscript can evaluate shell code.
                # 느슨하게 읽을 때는 경로의 *·~ 를 허용한다. 옵션이 될 수 있는 변수는 그대로 믿지 않는다
                if executable == 'rg' and any(w.dynamic and (not found or w.text[:1] in '$`{-') or w.text.split('=', 1)[0] in
                                              ('--pre', '--hostname-bin', '--search-zip') or
                                              (w.text.startswith('-') and not w.text.startswith('--') and 'z' in w.text)
                                              for w in words[1:]):
                    data_receiver = False  # These options can invoke external programs.
                if head in ('cd', 'pushd', 'popd') and found:
                    args = [w for w in words[1:] if w.text == '-' or not w.text.startswith('-')]
                    path = cd_path(args[0], source) if args else '-' if head == 'popd' else os.path.expanduser('~')
                    if or_rhs or path in ('', '-') or (cwd is None and not os.path.isabs(path)):
                        cwd = None
                    elif op not in ('|', '|&', '&') and path != '.':
                        cwd = os.path.join(cwd or '', path)
                elif words[0].text in ('cd', 'pushd', 'popd'):
                    # The legacy guard may use a cd that appears after a merge.
                    if words[0].quoted or (not saw_cd and merge_before_cd):
                        use_legacy = True
                    saw_cd = True
                    args = words[2:] if words[1:2] == [Word('--')] else words[1:]
                    path = cd_path(args[0], source) if executable == 'cd' and len(args) == 1 else ''
                    previous = cwd
                    if or_rhs:
                        cwd, conditional_cwd = None, True
                    elif (not path or path.startswith('-') or '..' in path.split('/') or
                          loops or assigned or words[0].quoted or op in ('|', '|&', '&')):
                        cwd = None
                    elif os.path.isabs(path):
                        cwd, conditional_cwd = path, False
                    elif cwd is not None:
                        cwd = os.path.join(cwd, path)
                    sure_cd = bool(list_start and cwd and os.path.isabs(cwd) and os.access(cwd, os.X_OK)
                                   and os.path.isdir(cwd))
                    cd_in_list |= previous != cwd
                elif found and (executable in SHELLS or executable in ('eval', 'source', '.') or CODE_RUNNER.match(executable)):
                    args = words[1:]
                    code = next((n for n, w in enumerate(args) if re.fullmatch(r'-[A-Za-z]*c[A-Za-z]*', w.text)), None)
                    text = ' '.join(w.text for w in args)
                    runner = CODE_RUNNER.match(executable)
                    language = runner[1] or '' if runner else ''
                    if given:
                        found.unread.append((' ; '.join([*given, text]), language))
                    if executable == 'eval':
                        found.opaque |= any(w.dynamic for w in args)
                        inner(text)
                    elif executable in SHELLS and code is not None:
                        found.opaque |= any(w.dynamic for w in args[code + 1:])
                        inner(''.join(w.text for w in args[code + 1:code + 2]))
                    else:
                        files = [n for n in (os.path.basename(w.text) for w in args) if n in found.written]
                        # 스크립트 파일을 주면 표준 입력은 코드가 아니라 자료다
                        script = any(not w.text.startswith('-') for w in args) and not {'-', '-s', '/dev/stdin'} & {w.text for w in args}
                        inline = any(re.fullmatch(r'-\w*[cepr]|--eval|--print', w.text) for w in args)
                        found.unread.append((text, language if inline or not script else ''))
                        if runner:
                            found.unread += [(found.written[n], language) for n in files]
                        else:
                            found.opaque |= any(w.dynamic for w in args[:1])
                            found.ran |= {os.path.basename(w.text) for w in args if not w.text.startswith('-')}
                            for n in files:
                                run_file(n)
                        if not runner and not script:
                            reads('shell')
                        elif not (language and script) or any(RUNS_PROGRAM.search(t) for t in [text, *(found.written[n] for n in files)]):
                            reads('?' if not runner else 'other' if script else language or 'other')
                else:
                    command = Command(words, None if assigned else cwd, conditional_cwd, chain)
                    commands.append(command)
                    if found:
                        if not only_text(words, data_receiver, cwd, source):
                            found.unread.append((' '.join([*given, *(w.text for w in words)]), '?'))
                            found.opaque |= words[0].dynamic
                            if '/' in words[0].text:
                                found.ran.add(executable)
                                run_file(executable)
                            reads('?')
                        elif executable in ('echo', 'printf'):
                            piped.append(' '.join(w.text for w in words[1:]))
                        elif executable == 'tee':
                            out_file = next((os.path.basename(w.text) for w in words[1:] if not w.text.startswith('-')), out_file)
                    elif executable == 'gh' and words[0].quoted:
                        use_legacy = True
                    action, args = gh_action(command)
                    merge_before_cd |= action == ('pr', 'merge') and not saw_cd
                    if not found and action in DEPLOY_ACTIONS and (action != ('workflow', 'run') or cd_workflow(args)):
                        match = DEPLOY_TEXT.match(source, stop - 2)
                        if match:
                            deploy_heads.add(match.span())
            all_data &= data_receiver
        elif has_redirect:
            all_data = False
        if found and out_file and piped:
            found.written[out_file] = found.written.get(out_file, '') + piped[-1] + '\n'
        words, spans, has_redirect = [], [], False

        # shortcut: Treat later pipeline stages as possible readers regardless of fd overrides.
        # Resolve the redirect flow if data-only cases need to pass through such a pipeline.
        if pipeline_inputs and not data_receiver:
            last_unknown = stage
        if op in ('|', '|&'):
            stage += 1
        else:
            for receiver, kind, word in pipeline_inputs:
                data_only = receiver > last_unknown
                if kind != '<<<':
                    documents.append((word, kind == '<<-', data_only, reader, out_file))
                elif found:
                    piped.append(word.text)
                elif not data_only and DEPLOY_TEXT.search(word.text):
                    raise Uncertain(reinterprets=True)
            if reader:
                for text in piped + [found.written[name] for name in names if name in found.written]:
                    inner(text) if reader == 'shell' else found.unread.append((text, reader if reader != 'other' else ''))
            pipeline_inputs.clear()
            stage, last_unknown = 0, -1
            out_file, piped, reader, unknown_output, names = '', [], '', False, set()

        if op in (';', '\n', '||', '&', '|', '|&'):
            # A following list can run even if an earlier cd failed. An absolute cd can resolve it again.
            if cd_in_list and not (sure_cd and op in (';', '\n')):
                cwd = None
            cd_in_list = False
        if op != '\n' or has_command:
            or_rhs = op == '||'
            chain = next(found.chains) if found and op != '&&' else chain
            list_start = op in (';', '\n')
            sure_cd = sure_cd and op == '&&'
        if nested and op == ')':
            return commands, i

        if op == '\n' and documents:
            for delimiter, strip_tabs, data_only, receiver, target in documents:
                body_start = i
                while i < len(source):
                    line_start = i
                    newline = source.find('\n', i)
                    i = len(source) if newline < 0 else newline + 1
                    line = source[line_start:len(source) if newline < 0 else newline]
                    if (line.lstrip('\t') if strip_tabs else line) == delimiter.text:
                        if not data_only and DEPLOY_TEXT.search(source, body_start, line_start):
                            doubt(reinterprets=True)
                        break
                    if not delimiter.quoted and re.search(r'\$\(|`', line):
                        doubt(reinterprets=True)
                else:
                    doubt()
                    line_start = i
                if found:
                    body = source[body_start:line_start]
                    if receiver == 'shell':
                        inner(body)
                    elif receiver:
                        found.unread.append((body, receiver if receiver != 'other' else ''))
                    if target:
                        found.written[target] = found.written.get(target, '') + body
                        if target in found.ran:  # `cat > a.sh <<E && ./a.sh` 는 본문이 실행 뒤에 나온다
                            run_file(target)
                    if not delimiter.quoted and receiver != 'shell':  # 본문의 $(…)·`…` 는 셸이 먼저 실행한다
                        for m in re.finditer(r'(?<!\\)(?:\$\((?!\()|`([^`]*)`)', body):
                            inner(m[1]) if m[1] is not None else inner(body, m.end(), True)
            documents.clear()

    if found:
        return commands, len(source)
    if for_header or loops:
        raise Uncertain()
    # Only spans belonging to parsed deployment commands can bypass the data-command check.
    if use_legacy or (not all_data and any(m.span() not in deploy_heads for m in DEPLOY_TEXT.finditer(source))):
        raise Uncertain()
    return commands, i


# ---- git 인자 -----------------------------------------------------------

def git_call(command):
    """git 명령의 (실행 폴더, 하위 명령, 나머지 인자, -c 설정들). git 이 아니면 None. 폴더를 모르면 폴더가 None."""
    head, cwd = command.words[0], command.cwd
    if os.path.basename(head.text) != 'git' and not (head.dynamic and VARIABLE_GIT.match(head.text)):
        return None
    words = iter(command.words[1:])
    config = []
    for word in words:
        flag, eq, value = word.text.partition('=')
        if not word.text.startswith('-'):
            return cwd, word.text, [w.text for w in words], config
        if flag in ('-C', '-c', '--git-dir', '--work-tree', '--namespace', '--config-env') and not eq:
            word = next(words, Word(''))
            value = word.text
        if flag == '-c':
            config.append(value)
        elif flag in ('-C', '--git-dir'):
            path = cd_path(word._replace(text=value), '')
            if path != '.':
                cwd = os.path.join(cwd or '', path) if path and (cwd or os.path.isabs(path)) else None
    return None


def branch_args(sub, args):
    """checkout·switch·worktree add 의 (새로 만드는 가지, 그 기준, 옮겨 갈 가지). 해당 없으면 None."""
    create = {'checkout': 'bB', 'switch': 'cC', 'worktree': 'bB'}[sub]
    if sub == 'worktree':
        if args[:1] != ['add']:
            return None, None, None
        args = args[1:]
    if '--' in args:
        if sub != 'worktree' and args[-1] != '--':
            return None, None, None  # 뒤는 되돌릴 파일이다
        args = [a for a in args if a != '--']
    new, plain = None, []
    rest = iter(args)
    for a in rest:
        flag, eq, value = a.partition('=')
        short = re.match(rf'-[a-zA-Z]*?[{create}](.*)', a)
        if flag in ('--create', '--force-create') or (short and not a.startswith('--')):
            new = value if eq and a.startswith('--') else (short and short[1]) or next(rest, None)
        elif a == '--reason':
            next(rest, None)
        elif a == '-' or not a.startswith('-'):
            plain.append('@{-1}' if a == '-' else a)
    if new:
        start = plain[1:] if sub == 'worktree' else plain
        return new, start[0] if start else None, None if sub == 'worktree' else new
    return None, None, plain[0] if sub != 'worktree' and len(plain) == 1 else None


def push_args(args):
    """push 인자의 (원격, 올릴 이름들, 옵션 이름들). 원격을 적지 않았으면 빈 글."""
    remote, names, options = '', [], set()
    rest = iter(args)
    for a in rest:
        if a.startswith('-') and a != '--':
            flag, eq, value = a.partition('=')
            options.add(flag)
            if flag in ('-o', '--push-option', '--receive-pack', '--exec', '--repo') and not eq:
                value = next(rest, '')
            if flag == '--repo':
                remote = value
        elif a != '--':
            names.append(a)
    return names[0] if names else remote, names[1:], options


PUSH_FLAGS = set('--all --branches --mirror --tags --follow-tags --force --force-with-lease --force-if-includes --delete --prune '
                 '--quiet --verbose --porcelain --progress --set-upstream --atomic --signed --thin --verify --ipv4 --ipv6'.split())


def dry_run(command, args):
    """연습 옵션(--dry-run, -n) 때문에 아무것도 올리지 않는 push 인지. 값을 모르는 낱말이나 모르는 옵션이 있으면 아니라고 본다."""
    if command.words[0].dynamic or any(w.dynamic or re.search(r'\s', w.text) for w in command.words[len(command.words) - len(args):]):
        return False
    dry, rest = False, iter(args)
    for a in rest:
        name, eq, _ = a.partition('=')
        if a == '--':
            break
        if name in ('--push-option', '--receive-pack', '--exec', '--repo', '--recurse-submodules'):
            if not eq:
                next(rest, None)
        elif a.startswith('--'):
            if a.startswith('--no-d') or not (a == '--dry-run' or a.startswith('--no-') or name in PUSH_FLAGS):
                return False
            dry |= a == '--dry-run'
        elif a.startswith('-'):
            flags, o, value = a.partition('o')  # -o 뒤의 글자나 다음 낱말은 값이다
            dry |= 'n' in flags
            if o and not value:
                next(rest, None)
    return dry


class Branches:
    """같은 명령에서 checkout·switch 로 옮겨 간 가지를 따라간다. git 은 (폴더, 인자들)을 받아 출력을, 실패하면 빈 글을 주는 함수다."""
    def __init__(self, git):
        self.git = git
        self.steps = {}  # 저장소 맨 위 폴더 → [(가지, 그 커밋을 가리키는 이름, 옮긴 명령의 chain)]. 첫 칸은 옮기기 전이다

    def place(self, cwd):
        return self.git(cwd, 'rev-parse', '--show-toplevel').strip() or cwd

    def current(self, cwd):
        return self.git(cwd, 'rev-parse', '--abbrev-ref', 'HEAD').strip()

    def move(self, cwd, sub, args, chain=0):
        new, start, name = branch_args(sub, args)
        exists = lambda ref: self.git(cwd, 'rev-parse', '--verify', '--quiet', ref)  # noqa: E731
        if new:
            to = new, start if start and exists(f'{start}^{{commit}}') else self.now(cwd)[1]
        elif not name or name in ('HEAD', '@') or re.search(r'[$`]', name):
            return  # 옮기지 않거나, 변수라 어디로 옮기는지 모른다
        else:
            if name == '@{-1}':
                name = self.git(cwd, 'rev-parse', '--abbrev-ref', name).strip()
            elif {'-t', '--track'} & set(args):
                name = name.split('/', 1)[-1]
            ref = next((r for r in (f'refs/heads/{name}', f'refs/remotes/origin/{name}') if exists(r)), None)
            # checkout 은 파일을 되돌리는 데도 쓴다. 있는 가지나 커밋일 때만 옮긴 것으로 본다
            if ref or sub == 'switch':
                to = name, ref or name
            elif exists(f'{name}^{{commit}}'):
                to = 'HEAD', name  # git 이 가지 없는 상태를 부르는 이름
            else:
                return
        self.steps.setdefault(self.place(cwd), [(self.current(cwd), 'HEAD', None)]).append((*to, chain))

    def now(self, cwd):
        """지금 있을 (가지, 커밋 이름). 옮기기가 모두 됐다고 본다."""
        steps = self.steps and self.steps.get(self.place(cwd))
        return steps[-1][:2] if steps else (self.current(cwd), 'HEAD')

    def at_push(self, cwd, chain):
        """push 할 때 있을 (가지, 커밋 이름). 옮긴 적이 없으면 ('', 'HEAD').
        옮기기가 실패해도 push 가 도는 자리(&& 로 잇지 않은 것)면 그 앞의 가지도 따져, main 이거나 모르는 쪽을 고른다."""
        steps = self.steps and self.steps.get(self.place(cwd))
        if not steps:
            return '', 'HEAD'
        may = steps[-1:] if cwd and steps[-1][2] == chain else steps
        return next((step for step in reversed(may) if step[0] in ('main', '')), may[-1])[:2]


PUSH_CHUNK = re.compile(r'git(?:[ \t]+(?:-C|-c|--git-dir|--work-tree)[ \t]+[^\s;&|]+|[ \t]+-{1,2}[^\s;&|]+)*[ \t]+push(?:[ \t][^;&|\n]*)?')


class Push(NamedTuple):
    folder: str  # 모르면 있을 수 없는 이름
    args: list
    branch: str = ''  # 같은 명령에서 옮겨 간 가지. 안 옮겼으면 빈 글
    head: str = 'HEAD'  # push 할 때의 HEAD 를 지금 가리키는 이름
    code: bool = False  # 다른 언어의 코드 글에서만 찾았다


def ask_git(cwd, *args):
    import subprocess  # 가지를 옮기는 명령에서만 쓴다
    try:
        r = subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True, errors='replace', timeout=5)
        return r.stdout if r.returncode == 0 else ''
    except Exception:
        return ''


def push_calls(source, cwd):
    """실행될 수 있는 push 들. 명령으로 읽은 것은 그대로, 못 읽은 글에서는 글자 모양으로 찾는다. 명령으로 읽은 연습 push 는 뺀다."""
    found, branches = read_all(source, cwd), Branches(ask_git)
    pushes, dry = [], []
    for command in found.commands:
        folder, sub, args, _ = git_call(command) or (None, '', [], [])
        if sub in ('checkout', 'switch'):
            branches.move(folder, sub, args, command.chain)
        elif sub == 'push' and dry_run(command, args):
            dry.append(args)
        elif sub == 'push':
            pushes.append(Push(folder or '(모르는 폴더)', args, *branches.at_push(folder, command.chain)))
    read = len(pushes)
    # 글 속의 push 는 어느 폴더에서 도는지 알 수 없어, 명령에 처음 적힌 cd 의 폴더로 본다
    folder = next((m[1].strip('\'"') for m in (re.search(r'(?:^|.*[;&|][ \t]*)cd[ \t]+([^\s;&|]+)', line)
                                              for line in source.split('\n')) if m), '')
    folder = os.path.join(cwd, os.path.expanduser(folder)) if folder else cwd
    code = found.code()
    for text in code + [t for t in found.texts() if t not in code] + ([source] if found.opaque else []):
        for chunk in PUSH_CHUNK.findall(text):
            words = [re.sub(r'[\'"`]', '', w).rstrip(')]},:') for w in chunk.split('\\n')[0].split()]
            call = git_call(Command([Word(w, dynamic=bool(re.search(r'[$`~]', w))) for w in words if w], folder))
            if not call or call[1] != 'push':
                continue
            # 명령 전체를 글로 다시 볼 때, 위에서 뺀 연습 push 를 또 세지 않는다
            if text is source and any(call[2][:len(d)] == d and re.match(r'\d*[<>]|#|$', ''.join(call[2][len(d):][:1])) for d in dry):
                continue
            pushes.append(Push(call[0] or '(모르는 폴더)', call[2], *branches.at_push(call[0], -1), text in code))
    # 명령으로 읽은 것은 그때의 가지까지 같아야, 글에서 찾은 것은 폴더와 인자만 같으면 앞의 것과 같다고 본다
    return [p for n, p in enumerate(pushes) if not any(p[:4] == q[:4] if n < read else p[:2] == q[:2] for q in pushes[:n])]


# ---- gh 인자 ------------------------------------------------------------

def gh_action(command):
    """gh 명령의 (동작, 남은 인자). 동작 앞에 온 옵션과 값은 남은 인자로 옮긴다. gh api 는 동작이 한 낱말이다."""
    if os.path.basename(command.words[0].text) != 'gh':
        return (), []
    action, args = [], []
    rest = iter(command.words[1:])
    for word in rest:
        if len(action) == 2 or action == ['api']:
            args.append(word)
        elif word.text in ('-R', '--repo', '--hostname'):
            args += [word, *(w for w in [next(rest, None)] if w)]
        elif word.text.startswith('-'):
            args.append(word)
        else:
            action.append(word.text)
    return tuple(action), args


MERGE_VALUES = {'--author-email', '--body', '-b', '--body-file', '-F', '--match-head-commit', '--subject', '-t'}
MERGE_FLAGS = {'--admin', '--auto', '--delete-branch', '-d', '--disable-auto', '--merge', '-m',
               '--rebase', '-r', '--squash', '-s'}


def merge_target(words, *, release=False):
    """Read one PR number and the repo override. Unknown or dynamic values require confirmation."""
    number, repo = '', ''
    args = iter(words)
    for word in args:
        flag, eq, value = word.text.partition('=')
        if re.match(r'-R[^=]', flag):
            flag, eq, value = '-R', '=', word.text[2:]
        if flag in MERGE_VALUES or flag in ('--repo', '-R'):
            argument = word if eq else next(args, None)
            if argument is None:
                return '', ''
            if flag in ('--repo', '-R'):
                repo = value if eq else argument.text
                if argument.dynamic or not repo or repo.startswith('-'):
                    return '', ''
        elif (flag in MERGE_FLAGS and (not eq or value in ('true', 'false'))) or word.text == '--':
            continue
        elif not number and not word.dynamic and re.fullmatch(r'[0-9]+' if release else r'#?[0-9]+', word.text):
            if release and word.quoted:
                return '', ''
            number = word.text.lstrip('#')
        else:
            return '', ''
    return number, repo


REST_MERGE = re.compile(r'(?:(?:^|/)repos/([^/]+/[^/]+)/)?pulls/([^/]+)/merge/?(?:\?.*)?$')
GRAPHQL_MERGE = re.compile(r'\b(?:mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|mergeBranch)\b')


def pr_merge(command, *, release=False):
    """PR 을 합치는 gh 명령이면 (번호, 저장소). 읽지 못한 값은 빈 글이고, 합치는 명령이 아니면 None."""
    action, args = gh_action(command)
    if action == ('pr', 'merge'):
        return merge_target(args, release=release)
    if action != ('api',):
        return None
    if any(w.text == 'graphql' for w in args) and any(GRAPHQL_MERGE.search(w.text) for w in args):
        return '', ''  # GraphQL 은 PR 을 고유 식별값으로 적어 번호를 알 수 없다
    path = next((m for m in (REST_MERGE.search(w.text) for w in args if not w.text.startswith('-')) if m), None)
    method = re.search(r'(?:^| )(?:-X ?|--method[ =])(\S+)', ' '.join(w.text for w in args))
    if not path or not method or not (method[1].upper() == 'PUT' or '$' in method[1]):
        return None  # PUT 이 아니면 합쳐졌는지 묻기만 한다
    repo, number = path[1] or '', path[2]
    if '$' in repo or not number.isdigit():
        return '', ''
    return number, '' if re.search(r'[{:]', repo) else repo  # {owner}/{repo} 는 실행 폴더의 저장소다


def cd_workflow(args):
    """workflow run·enable 의 대상이 운영 배포(CD)인지."""
    rest = iter(args)
    for word in rest:
        if word.text in ('-R', '--repo', '-r', '--ref', '-f', '--field', '-F', '--raw-field'):
            next(rest, None)
        elif not word.text.startswith('-'):
            return word.text.lower() in CD_WORKFLOWS
    return False


def release_fields(source, cwd):
    """배포 관문에 넘길 값: 읽은 방식(ok|old), 재실행, CD 실행, 실행될 수 있는 글, 병합마다 (번호, 저장소, 폴더, 조건부 폴더).
    old 면 관문이 글자 판정을 따로 하므로, 그 식이 못 보는 병합(옵션이 앞에 온 것, gh api)만 싣는다."""
    found = read_all(source, cwd)
    text = '\n'.join([' '.join(w.text for w in c.words) for c in found.commands if gh_action(c)[0]] + found.texts()
                     + ([source] if found.opaque else []))
    try:
        mode, commands = 'ok', shell_commands(source, cwd)
    except Uncertain:
        mode, commands = 'old', found.commands
    rerun, workflow, merges = False, False, []
    for command in commands:
        action, args = gh_action(command)
        rerun |= action == ('run', 'rerun')
        workflow |= action in (('workflow', 'run'), ('workflow', 'enable')) and cd_workflow(args)
        merge = pr_merge(command, release=True)
        plain = [w.text for w in command.words[1:3]] == ['pr', 'merge']
        if merge and (mode == 'ok' or not plain):
            merges += [*merge, command.cwd or '', str(int(command.conditional_cwd and plain))]
    return [mode, str(int(rerun)), str(int(workflow)), text, *merges]


def push_fields(source, cwd):
    """push 훅에 넘길 값: push 마다 (폴더, 옮겨 간 가지, HEAD 의 이름, 코드 글에서만 찾았으면 1, 인자 수, 인자들).
    끝에 빈 폴더를 붙여 끝까지 읽었음을 알린다."""
    fields = []
    for push in push_calls(source, cwd):
        fields += [push.folder, push.branch, push.head, str(int(push.code)), str(len(push.args)), *push.args]
    return [*fields, '']


if __name__ == '__main__':
    # Bash reads NUL-terminated fields so paths or arguments cannot create another command record.
    fields = {'push': push_fields, 'release': release_fields}[sys.argv[1]](sys.argv[2], sys.argv[3])
    sys.stdout.write('\0'.join(fields) + '\0')
