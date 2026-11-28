"""Read simple Bash commands without executing expansions or any user command."""

import os.path
import re
import sys
from typing import NamedTuple, Optional


class Uncertain(ValueError):
    def __init__(self, reinterprets=False, commands=()):
        super().__init__()
        self.reinterprets = reinterprets
        self.commands = commands


class Word(NamedTuple):
    text: str
    quoted: bool = False
    dynamic: bool = False
    assignment: bool = False


class Command(NamedTuple):
    words: list[Word]
    cwd: Optional[str]
    conditional_cwd: bool = False


REINTERPRETS = set('bash sh zsh dash ksh fish eval xargs source . ssh env exec sudo parallel watch nohup time '
                   'command builtin'.split())
MERGE_TEXT = re.compile(r'gh[ \t\r\n]+pr[ \t\r\n]+merge(?=[ \t\r\n;&|\'\"`()]|$)')
# The release guard's legacy rerun pattern also matches a rerun prefix.
DEPLOY_TEXT = re.compile(r'gh\s+(?:(?:pr\s+merge|workflow\s+run)\b|run\s+rerun)')
DEPLOY_ACTIONS = {('pr', 'merge'), ('run', 'rerun'), ('workflow', 'run')}
CD_WORKFLOWS = {'cd', 'cd.yml', '123456789'}
DATA_COMMANDS = set('echo printf cat tee grep egrep fgrep rg ls head tail wc mkdir cd pwd true false : uniq cut touch'.split())
INLINE_INPUTS = {'<<', '<<-', '<<<'}
OPERATORS = re.compile(r'(?:[0-9]+(?=[<>]))?(?:<<<|<<-|<<|>>|<>|>&|<&|>\||[<>])|&&|\|\||\|&|;;|[\n;&|()]')
ASSIGNMENT = re.compile(r'[A-Za-z_][A-Za-z_0-9]*=')


def read_word(source, i):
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
            raise Uncertain(reinterprets=True)
        else:
            if ch == '$':
                following = source[i:i + 1]
                if following in ('{', '[') or (following in ("'", '"') and not quote):
                    raise Uncertain()
            dynamic |= ch == '$' or (not quote and ch in '*?[{~')
            value.append(ch)
    if quote:
        raise Uncertain()
    return Word(''.join(value), quoted, dynamic, bool(ASSIGNMENT.match(source, start))), i, not value and not quoted


def shell_commands(source, cwd):
    """Return argv and the directory at each command. Unsupported syntax uses the old guards."""
    commands, words, spans, documents = [], [], [], []
    deploy_heads = set()
    pipeline_inputs = []
    stage, last_unknown = 0, -1
    redirect, for_header, loops = '', False, 0
    i, cd_in_list, or_rhs, conditional_cwd = 0, False, False, False
    all_data, has_redirect, use_legacy = True, False, False
    saw_cd, merge_before_cd = False, False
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
                word, i, continuation = read_word(source, i)
            except Uncertain as exc:
                if redirect in INLINE_INPUTS and not exc.reinterprets:
                    raise Uncertain(reinterprets=True) from exc
                raise
            if continuation:
                continue
            use_legacy |= '$(' in word.text or '`' in word.text
            if redirect:
                if redirect in INLINE_INPUTS:
                    pipeline_inputs.append((stage, redirect, word))
                redirect = ''
            else:
                words.append(word)
                spans.append((start, i))
                # Keep the fallback even if a wrapper's later arguments cannot be tokenized.
                if (os.path.basename(word.text) in REINTERPRETS and
                        all(w.assignment or w == Word('do') for w in words[:-1])):
                    raise Uncertain(reinterprets=True)
            continue

        op = match[0] if match else '\n'
        i += len(op)
        if redirect or op in ('(', ')', ';;'):
            raise Uncertain(reinterprets=bool(op == '(' and i >= 2 and source[i - 2] in '<>'))
        if '<' in op or '>' in op:
            has_redirect = True
            redirect = op.lstrip('0123456789')
            continue

        data_receiver = False
        has_command = bool(words) or has_redirect
        head = words[0].text if words and not words[0].quoted else ''
        if for_header:
            if head != 'do':
                if words or op != '\n':
                    raise Uncertain()
                continue
            for_header = False
            words = words[1:]
            spans = spans[1:]
            head = words[0].text if words and not words[0].quoted else ''
        if head == 'for':
            if (len(words) < 2 or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', words[1].text)
                    or (len(words) > 2 and words[2] != Word('in')) or op not in (';', '\n')):
                raise Uncertain()
            loops += 1
            for_header = True
        elif head == 'done' and len(words) == 1 and loops:
            loops -= 1
        elif words:
            assigned = words[0].assignment
            while words and words[0].assignment:
                words = words[1:]
                spans = spans[1:]
            if words:
                executable = os.path.basename(words[0].text)
                if executable in REINTERPRETS:
                    raise Uncertain(reinterprets=True)
                if (words[0].dynamic or head in ('if', 'then', 'elif', 'else', 'fi', 'while', 'until',
                                                'case', 'select', 'function', '{', '}', '[[', '!', 'coproc')):
                    raise Uncertain()
                start, stop = spans[0]
                data_receiver = not assigned and source[start:stop] in DATA_COMMANDS
                if executable == 'printf' and any(w.text.startswith('-v') for w in words[1:]):
                    data_receiver = False  # A variable subscript can evaluate shell code.
                if executable == 'rg' and any(w.dynamic or w.text.split('=', 1)[0] in
                                              ('--pre', '--hostname-bin', '--search-zip') or
                                              (w.text.startswith('-') and not w.text.startswith('--') and 'z' in w.text)
                                              for w in words[1:]):
                    data_receiver = False  # These options can invoke external programs.
                if words[0].text in ('cd', 'pushd', 'popd'):
                    # The legacy guard may use a cd that appears after a merge.
                    if words[0].quoted or (not saw_cd and merge_before_cd):
                        use_legacy = True
                    saw_cd = True
                    args = words[2:] if words[1:2] == [Word('--')] else words[1:]
                    path = args[0].text if executable == 'cd' and len(args) == 1 and not args[0].dynamic else ''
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
                    cd_in_list |= previous != cwd
                else:
                    command = Command(words, None if assigned else cwd, conditional_cwd)
                    commands.append(command)
                    if executable == 'gh' and words[0].quoted:
                        use_legacy = True
                    action = gh_action(command)
                    merge_before_cd |= action == ('pr', 'merge') and not saw_cd
                    if action in DEPLOY_ACTIONS and (action != ('workflow', 'run') or
                                                     (len(words) > 3 and words[3].text in CD_WORKFLOWS)):
                        span = stop - 2, spans[2][1]
                        match = DEPLOY_TEXT.match(source, *span)
                        if match and match.span() == span:
                            deploy_heads.add(span)
            all_data &= data_receiver
        elif has_redirect:
            all_data = False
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
                    documents.append((word, kind == '<<-', data_only))
                elif not data_only and DEPLOY_TEXT.search(word.text):
                    raise Uncertain(reinterprets=True)
            pipeline_inputs.clear()
            stage, last_unknown = 0, -1

        if op in (';', '\n', '||', '&', '|', '|&'):
            # A following list can run even if an earlier cd failed. An absolute cd can resolve it again.
            if cd_in_list:
                cwd = None
            cd_in_list = False
        if op != '\n' or has_command:
            or_rhs = op == '||'

        if op == '\n' and documents:
            for delimiter, strip_tabs, data_only in documents:
                body_start = i
                while i < len(source):
                    line_start = i
                    newline = source.find('\n', i)
                    i = len(source) if newline < 0 else newline + 1
                    line = source[line_start:len(source) if newline < 0 else newline]
                    if (line.lstrip('\t') if strip_tabs else line) == delimiter.text:
                        if not data_only and DEPLOY_TEXT.search(source, body_start, line_start):
                            raise Uncertain(reinterprets=True)
                        break
                    if not delimiter.quoted and re.search(r'\$\(|`', line):
                        raise Uncertain(reinterprets=True)
                else:
                    raise Uncertain()
            documents.clear()

    if for_header or loops:
        raise Uncertain()
    # Only spans belonging to parsed deployment commands can bypass the data-command check.
    if use_legacy or (not all_data and any(m.span() not in deploy_heads for m in DEPLOY_TEXT.finditer(source))):
        raise Uncertain(commands=commands)
    return commands


def gh_action(command):
    words = command.words
    if not words[0].quoted and os.path.basename(words[0].text) == 'gh':
        return tuple(word.text for word in words[1:3])
    return ()


MERGE_VALUES = {'--author-email', '--body', '-b', '--body-file', '-F', '--match-head-commit', '--subject', '-t'}
MERGE_FLAGS = {'--admin', '--auto', '--delete-branch', '-d', '--disable-auto', '--merge', '-m',
               '--rebase', '-r', '--squash', '-s'}


def merge_target(words, *, release=False):
    """Read one PR number and the repo override. Unknown or dynamic values require confirmation."""
    number, repo = '', ''
    args = iter(words)
    for word in args:
        flag, eq, value = word.text.partition('=')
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


if __name__ == '__main__':
    # Bash reads NUL-terminated fields so paths or arguments cannot create another command record.
    try:
        gh = [(gh_action(c), c) for c in shell_commands(sys.argv[1], sys.argv[2])]
    except Uncertain:
        sys.exit(0)
    fields = ['ok', str(int(any(action == ('run', 'rerun') for action, _ in gh))),
              str(int(any(action == ('workflow', 'run') and len(c.words) > 3
                          and c.words[3].text in CD_WORKFLOWS for action, c in gh)))]
    for action, command in gh:
        if action == ('pr', 'merge'):
            number, repo = merge_target(command.words[3:], release=True)
            fields.extend((number, repo, command.cwd or '', str(int(command.conditional_cwd))))
    sys.stdout.write('\0'.join(fields) + '\0')
