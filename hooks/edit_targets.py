"""Bash 명령이 고치는 파일을 명령 글자만 보고 찾는다. guard-direct-edit.py 가 쓴다.

잡는 것: 글을 직접 적어 넣는 echo·printf·heredoc 의 `>`·`>>`·tee, `sed -i`, python 에 바로 넘긴 글(heredoc·-c)의
open(…, 'w')·write_text·write_bytes.
일부러 뺀 것: cp·mv·git apply·`cat 파일 > 파일`·`git show … > 파일`. 만들어 둔 것을 옮기는 일이라 직접 고친 것이 아니다.
못 잡는 것: 따로 저장한 스크립트의 실행, sys.argv·glob 처럼 실행해 봐야 정해지는 경로. 모르면 빼고 돌려준다.
"""
import ast
import os
import re
import shlex
import warnings

HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)(\w+)\1([^\n]*)\n(.*?)^[ \t]*\2[ \t]*$", re.S | re.M)
PYTHON = re.compile(r'python[\d.]*$')
ASSIGN = re.compile(r'([A-Za-z_]\w*)=(.*)', re.S)
BREAK = set(';&|()\n')


def python_targets(source):
    """파이썬 글이 쓰기로 여는 경로. 상수·변수·for 목록·함수 인자까지만 따라간다."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')  # 남의 글에 있는 이스케이프 경고를 훅 출력에 섞지 않는다
            tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return []
    assigned, calls, params = {}, {}, {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assigned.setdefault(target.id, []).append((node.lineno, [node.value]))
        elif isinstance(node, ast.For) and isinstance(node.iter, (ast.List, ast.Tuple)):
            names = node.target.elts if isinstance(node.target, ast.Tuple) else [node.target]
            for i, name in enumerate(names):
                rows = [r.elts[i] if isinstance(node.target, ast.Tuple) and isinstance(r, ast.Tuple) and i < len(r.elts) else r
                        for r in node.iter.elts]
                if isinstance(name, ast.Name):
                    assigned.setdefault(name.id, []).append((node.lineno, rows))
        elif isinstance(node, ast.FunctionDef):
            for i, arg in enumerate(node.args.args):
                params[(node, arg.arg)] = (node.name, i)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            calls.setdefault(node.func.id, []).append(node)

    def values(node, depth=0):
        if depth > 6:
            return []
        if isinstance(node, ast.Constant):
            return [node.value] if isinstance(node.value, str) else []
        if isinstance(node, ast.Name):
            for (func, name), (func_name, i) in params.items():
                if name == node.id and func.lineno <= node.lineno <= func.end_lineno:
                    return [v for c in calls.get(func_name, []) if i < len(c.args) for v in values(c.args[i], depth + 1)]
            before = [a for a in assigned.get(node.id, []) if a[0] <= node.lineno]
            return [v for n in (max(before, key=lambda a: a[0])[1] if before else []) for v in values(n, depth + 1)]
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            glue = '/' if isinstance(node.op, ast.Div) else ''
            return [a + glue + b for a in values(node.left, depth + 1) for b in values(node.right, depth + 1)]
        if isinstance(node, ast.Call) and len(node.args) == 1:  # Path(p), os.path.expanduser(p)
            return values(node.args[0], depth + 1)
        return []

    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        method = node.func.attr if isinstance(node.func, ast.Attribute) else ''
        if method in ('write_text', 'write_bytes'):
            found += values(node.func.value)
        elif method == 'open' or (isinstance(node.func, ast.Name) and node.func.id == 'open'):
            args = node.args if method else node.args[1:]
            modes = args[:1] + [k.value for k in node.keywords if k.arg == 'mode']
            if any(isinstance(m, ast.Constant) and isinstance(m.value, str) and re.fullmatch(r'[rwaxbt+]+', m.value)
                   and set(m.value) & set('wax+') for m in modes):
                found += values(node.func.value if method else node.args[0])
    return found


def bash_targets(command, cwd):
    """명령이 고치는 파일의 절대 경로 목록."""
    documents = []

    def keep(match):
        documents.append(match[4])
        return ' <<\0%d %s\n' % (len(documents) - 1, match[3])

    lexer = shlex.shlex(HEREDOC.sub(keep, command), posix=True, punctuation_chars=';&|()<>\n')
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = ' \t\r', True, ''
    variables, found, words, outputs, redirect = {}, [], [], [], ''

    def expand(text):
        text = re.sub(r'\$\{?([A-Za-z_]\w*)\}?', lambda m: variables.get(m[1], os.environ.get(m[1], m[0])), text)
        return os.path.expanduser(text)

    def add(path):
        path = expand(path)
        if path and not re.search(r'[$`*?\n\0]', path) and (cwd or path.startswith('/')):
            found.append(os.path.normpath(os.path.join(cwd, path)))

    def finish():
        nonlocal cwd
        while words and ASSIGN.fullmatch(words[0]):
            name, value = ASSIGN.fullmatch(words.pop(0)).groups()
            variables[name] = expand(value)
        name = os.path.basename(words[0]) if words else ''
        typed = any(w.startswith('\0') for w in words)
        if name in ('echo', 'printf') or (name == 'cat' and typed):
            for word in outputs:
                add(word)
        if name == 'cd' and len(words) == 2:
            path = expand(words[1])
            cwd = '' if '$' in path else os.path.normpath(os.path.join(cwd, path))
        elif name == 'tee' and typed:
            for word in words[1:]:
                if not word.startswith(('-', '\0')):
                    add(word)
        elif name == 'sed' and any(re.match(r'-[nEr]*i|--in-place', w) for w in words[1:]):
            rest = [w for i, w in enumerate(words) if i and w and not w.startswith('-') and words[i - 1] != '-e']
            for word in rest if '-e' in words else rest[1:]:
                add(word)
        elif any(PYTHON.match(os.path.basename(w)) for w in words):
            sources = [documents[int(w[1:])] for w in words if w.startswith('\0')]
            if '-c' in words[:-1]:
                sources.append(words[words.index('-c') + 1])
            for source in sources:
                for path in python_targets(source):
                    add(path)
        words.clear()
        outputs.clear()

    try:
        for token in lexer:
            if token and set(token) <= set(';&|()<>\n'):
                if '<' in token or '>' in token:
                    redirect = token
                    if token.startswith('>') and words and words[-1].isdigit():
                        words.pop()  # 2>파일 의 2
                else:
                    redirect = ''
                    finish()
            elif redirect:
                if redirect in ('>', '>>', '>|', '&>', '&>>'):
                    outputs.append(token)
                elif redirect == '<<':
                    words.append(token)
                redirect = ''
            else:
                words.append(token)
        finish()
    except ValueError:  # 따옴표가 안 맞는 글
        pass
    return found
