from collections import Counter, defaultdict
from functools import cache
from importlib import import_module
from tree_sitter import Language, Parser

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


def scan(root, sources=None, skipped=None):
    nodes, calls, warnings = [], [], []
    names = defaultdict(list)
    counts = Counter()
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
            if tree.root_node.has_error:
                warnings.append(rel + ': partial parse')
            stack = [(tree.root_node, None)]
            while stack:
                item, owner = stack.pop()
                name = definition(item)
                line = item.start_point.row + 1
                if name:
                    label = name.text.decode()
                    owner = f'{rel}:{line}:{item.start_point.column + 1}'
                    start = item.parent if item.parent.type == 'decorated_definition' else item
                    nodes.append(dict(id=owner, name=label, file=rel, language=lang,
                                      qualname=qualified_name(item, label) if lang == 'python' else label,
                                      column=item.start_point.column + 1,
                                      end_column=item.end_point.column + 1,
                                      line=line, first=start.start_point.row + 1,
                                      end=item.end_point.row + 1))
                    names[lang, label].append(nodes[-1])
                if owner and item.type in ('call', 'call_expression', 'method_invocation'):
                    target = field(item, 'function') or field(item, 'name')
                    if target:
                        leaf = (field(target, 'attribute') or field(target, 'property')
                                or field(target, 'field') or field(target, 'name') or target)
                        calls.append((owner, rel, lang, leaf.text.decode(), line))
                stack.extend((child, owner) for child in reversed(item.named_children))
    edges = []
    for owner, rel, lang, name, line in calls:
        options = names.get((lang, name), [])
        local = [n for n in options if n['file'] == rel]
        candidates = local or options
        if len(candidates) == 1:
            edges.append(dict(source=owner, target=candidates[0]['id'], line=line))
    return dict(languages=counts, nodes=nodes, edges=edges, events=[], warnings=warnings)
