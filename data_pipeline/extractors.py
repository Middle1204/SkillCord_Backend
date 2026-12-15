"""공개 Discord 봇 저장소의 소스에서 명령어 이름·설명·위치를 뽑습니다.

받은 코드는 실행하지 않고 글자로만 읽습니다.
결과 한 건: {'name', 'description', 'path', 'line'}
"""

import ast
import re
from collections.abc import Iterator
from pathlib import Path

PY_COMMAND_NAMES = {'command', 'hybrid_command'}
PY_GROUP_NAMES = {'group', 'hybrid_group', 'command', 'hybrid_command'}


def first_paragraph(text: str) -> str:
    """첫 문단만 남기고 줄바꿈을 공백으로 바꿉니다."""
    block = re.split(r'\n\s*\n', text.strip(), maxsplit=1)[0]
    return re.sub(r'\s+', ' ', block).strip()


def _constant(node) -> str:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ''


def _decorator_info(func) -> tuple[str, str, ast.Call] | None:
    """(종류, 부모 함수 이름, 호출 노드). 명령어 데코레이터가 아니면 None."""
    for deco in func.decorator_list:
        if not isinstance(deco, ast.Call):
            continue
        if isinstance(deco.func, ast.Name) and deco.func.id in PY_GROUP_NAMES:
            return deco.func.id, '', deco
        if isinstance(deco.func, ast.Attribute) and deco.func.attr in PY_GROUP_NAMES:
            owner = deco.func.value
            parent = owner.id if isinstance(owner, ast.Name) else ''
            return deco.func.attr, parent, deco
    return None


def extract_python(root: Path) -> Iterator[dict]:
    """discord.py 계열: @commands.command, @부모.command 데코레이터."""
    for path in sorted(root.rglob('*.py')):
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            continue
        found = {}
        for node in ast.walk(tree):
            if not isinstance(node, ast.AsyncFunctionDef):
                continue
            info = _decorator_info(node)
            if info is None:
                continue
            kind, parent, call = info
            kwargs = {k.arg: _constant(k.value) for k in call.keywords if k.arg}
            name = kwargs.get('name') or (_constant(call.args[0]) if call.args else '') or node.name
            desc = kwargs.get('description') or kwargs.get('help') or ast.get_docstring(node) or ''
            found[node.name] = (kind, parent, name, desc, node.lineno)

        for func_name, (kind, parent, name, desc, line) in found.items():
            if kind not in PY_COMMAND_NAMES or not desc:
                continue
            parts, seen = [name], {func_name}
            while parent in found and parent not in seen:
                seen.add(parent)
                parts.insert(0, found[parent][2])
                parent = found[parent][1]
            yield {
                'name': ' '.join(parts),
                'description': first_paragraph(desc),
                'path': path.relative_to(root).as_posix(),
                'line': line,
            }


_JS_STRING = r"""(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)"|`((?:[^`\\]|\\.)*)`)"""


def _js_field(text: str, field: str):
    return re.search(rf'^\s*{field}:\s*{_JS_STRING}', text, re.M)


def _js_value(match) -> str:
    value = next(g for g in match.groups() if g is not None)
    return re.sub(r'\\(.)', r'\1', value)


def extract_js(root: Path) -> Iterator[dict]:
    """discord.js 계열: 파일 하나에 name·description이 있는 명령어."""
    for path in sorted(root.rglob('*.js')):
        if 'commands' not in path.relative_to(root).parts:
            continue
        text = path.read_text(encoding='utf-8', errors='ignore')
        name, desc = _js_field(text, 'name'), _js_field(text, 'description')
        if not name or not desc:
            continue
        yield {
            'name': _js_value(name),
            'description': first_paragraph(_js_value(desc)),
            'path': path.relative_to(root).as_posix(),
            'line': text.count('\n', 0, name.start(1) if name.group(1) else name.end()) + 1,
        }


def extract_yagpdb(root: Path) -> Iterator[dict]:
    """YAGPDB(Go): YAGCommand 구조체의 Name·Description."""
    pattern = re.compile(
        r'YAGCommand\{(?P<head>.*?)\n\s*Description:\s*(?:"(?P<d1>(?:[^"\\]|\\.)*)"|`(?P<d2>[^`]*)`)',
        re.S,
    )
    for path in sorted(root.rglob('*.go')):
        text = path.read_text(encoding='utf-8', errors='ignore')
        for match in pattern.finditer(text):
            head = match['head']
            name = re.search(r'\bName:\s*"([^"]+)"', head)
            if not name or 'RunFunc' in head or 'HideFromCommandsPage: true' in re.sub(r' +', ' ', head):
                continue
            yield {
                'name': name.group(1),
                'description': first_paragraph((match['d1'] or match['d2'] or '').replace('\\"', '"')),
                'path': path.relative_to(root).as_posix(),
                'line': text.count('\n', 0, match.start('head') + name.start()) + 1,
            }


def extract_yagpdb_cc(root: Path) -> Iterator[dict]:
    """YAGPDB 커스텀 명령 모음: 파일 맨 위 주석이 설명입니다."""
    for path in sorted((root / 'src').rglob('*.tmpl')):
        text = path.read_text(encoding='utf-8')
        match = re.match(r'\s*\{\{-?\s*/\*(.*?)\*/', text, re.S)
        if not match:
            continue
        desc = first_paragraph(match.group(1))
        desc = re.sub(r'\s*See <[^>]*> for more information\.?', '', desc).strip()
        rel = path.relative_to(root / 'src')
        parts = [p for p in rel.parts[1:-1]] + [rel.name.removesuffix('.tmpl').removesuffix('.go')]
        yield {
            'name': ' '.join(dict.fromkeys(parts)),
            'description': desc,
            'path': path.relative_to(root).as_posix(),
            'line': 1,
        }


EXTRACTORS = {
    'python': extract_python,
    'js': extract_js,
    'yagpdb': extract_yagpdb,
    'yagpdb_cc': extract_yagpdb_cc,
}
