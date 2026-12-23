from collections import Counter, defaultdict
from functools import cache
from importlib import import_module
from tree_sitter import Language, Parser

from bindings import Bindings, imports

LANG = {'.py': 'python', '.js': 'javascript', '.jsx': 'javascript',
        '.mjs': 'javascript', '.cjs': 'javascript', '.ts': 'typescript',
        '.tsx': 'tsx', '.java': 'java', '.c': 'c', '.h': 'c',
        '.cc': 'cpp', '.cpp': 'cpp', '.hpp': 'cpp', '.cxx': 'cpp'}
SKIP = {'.git', 'node_modules', 'dist', 'build', 'vendor', 'venv',
        '.venv', '__pycache__', 'target', '.next'}
DEFS = {'function_definition', 'function_declaration', 'method_definition',
        'method_declaration', 'constructor_declaration', 'generator_function_declaration'}


@cache
def parser(lang):
    package = 'typescript' if lang == 'tsx' else lang
    factory = 'language_' + lang if package == 'typescript' else 'language'
    grammar = getattr(import_module('tree_sitter_' + package), factory)()
    return Parser(Language(grammar))


def field(node, name):
    return node.child_by_field_name(name)


def definition(node):
    if node.type == 'variable_declarator':
        value = field(node, 'value')
        if value and value.type in ('arrow_function', 'function_expression'):
            return field(node, 'name')
    if node.type in DEFS:
        name = field(node, 'name')
        if name:
            return name
        decl = field(node, 'declarator')
        while decl and field(decl, 'declarator'):
            decl = field(decl, 'declarator')
        if decl:
            return field(decl, 'name') or decl


def qualified_name(item, label):
    parts = [label]
    parent = item.parent
    while parent:
        if parent.type in ('function_definition', 'class_definition'):
            if parent.type == 'function_definition':
                parts.append('<locals>')
            if name := field(parent, 'name'):
                parts.append(name.text.decode())
        parent = parent.parent
    return '.'.join(reversed(parts))


def position(item):
    return dict(line=item.start_point.row + 1, column=item.start_point.column + 1,
                end=item.end_point.row + 1, end_column=item.end_point.column + 1)


def export_name(item, label):
    parent = item.parent
    if parent.type in ('lexical_declaration', 'variable_declaration'):
        parent = parent.parent
    if parent and parent.type == 'export_statement':
        return 'default' if any(c.type == 'default' for c in parent.children) else label


def parameters(item):
    params = field(item, 'parameters')
    if params:
        for param in params.named_children:
            name = field(param, 'name') or field(param, 'pattern') or param
            if name.type != 'identifier' and name.named_children:
                name = name.named_children[0]
            if name.type == 'identifier':
                yield name.text.decode()


def collect(tree, rel, lang, nodes, sites, refs, shadow, notes):
    # 默认参数在外层作用域求值。独立保存被定义者，避免误画函数体调用边。
    stack = [(tree.root_node, None, None)]
    while stack:
        item, owner, defining = stack.pop()
        if (item.type == 'comment' or
                (lang == 'python' and item.type == 'string' and item.parent.type == 'expression_statement')):
            for row in range(item.start_point.row, item.end_point.row + 1):
                notes[row+1] = item.start_point.column if row == item.start_point.row else 0
        name = definition(item)
        outer = owner
        if name:
            label = name.text.decode()
            owner = f'{rel}:{item.start_point.row + 1}:{item.start_point.column + 1}'
            start = item.parent if item.parent.type == 'decorated_definition' else item
            node = dict(id=owner, name=label, file=rel, language=lang, parent=outer,
                        qualname=qualified_name(item, label) if lang == 'python' else label,
                        first=start.start_point.row + 1, **position(item))
            if lang in ('javascript', 'typescript', 'tsx') and (key := export_name(item, label)):
                node['export'] = key
            nodes.append(node)
            param_owner = field(item, 'value') if item.type == 'variable_declarator' else item
            if lang in ('python', 'javascript', 'typescript', 'tsx'):
                shadow.update((rel, owner, p) for p in parameters(param_owner))
        if item.type in ('import_statement', 'import_from_statement'):
            for local, mod, symbol in imports(item, lang):
                refs[rel, owner, local].append((mod, symbol, item.start_point.row + 1))
        if item.type in ('assignment', 'assignment_expression', 'variable_declarator') and not name:
            lhs = field(item, 'left') or field(item, 'name')
            if lhs and lhs.type == 'identifier':
                shadow.add((rel, owner, lhs.text.decode()))
        if item.type in ('call', 'call_expression', 'method_invocation'):
            target = field(item, 'function') or field(item, 'name')
            if target:
                obj = field(item, 'object')
                callee = (obj.text.decode() + '.' if obj else '') + target.text.decode()
                pos = position(item)
                key = f"{rel}:{pos['line']}:{pos['column']}-{pos['end']}:{pos['end_column']}"
                sites.append(dict(site_id=key, caller_id=owner, file=rel, language=lang,
                                  phase='definition' if defining else 'body' if owner else 'module',
                                  defining=defining, callee=callee, expression=item.text.decode(), **pos))
        for child in reversed(item.named_children):
            if lang == 'python' and name and child != field(item, 'body'):
                stack.append((child, outer, owner))
            else:
                stack.append((child, owner, defining))


def scan(root, sources=None, skipped=None, *, notes=None):
    nodes, sites, warnings = [], [], []
    refs, shadow = defaultdict(list), set()
    counts, analysis = Counter(), {}
    for directory, dirs, files in root.walk():
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not (directory/d).is_junction())
        for filename in sorted(files):
            path = directory / filename
            lang = LANG.get(path.suffix.lower())
            if not lang or path.is_symlink() or not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if sources is not None and rel not in sources:
                warnings.append(f"{rel}: {(skipped or {}).get(rel, '未纳入快照')}")
                continue
            try:
                if path.stat().st_size > 2_000_000:
                    warnings.append(rel + ': >2MB')
                    continue
                data = sources[rel].encode() if sources is not None else path.read_bytes()
                data.decode('utf8')
            except (OSError, UnicodeError) as exc:
                warnings.append(rel + ': ' + str(exc))
                continue
            counts['typescript' if lang == 'tsx' else lang] += 1
            tree = parser(lang).parse(data)
            analysis[rel] = ('基础解析与显式导入' if lang in ('python', 'javascript', 'typescript', 'tsx')
                             else '基础解析 · 文件内关系')
            if tree.root_node.has_error:
                warnings.append(rel + ': partial parse')
                analysis[rel] = '解析不完整 · 语法树存在错误，仅显示可识别部分'
            ignored = {}
            collect(tree, rel, lang, nodes, sites, refs, shadow, ignored)
            if notes is not None:
                notes[rel] = ignored
    edges = Bindings(nodes, analysis).link(sites, refs, shadow)
    return dict(languages=counts, nodes=nodes, sites=sites, edges=edges, analysis=analysis,
                events=[], warnings=warnings)
