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


def bound_names(pattern):
    """只遍历绑定位置，跳过解构键、属性写入、类型和默认值表达式。"""
    stack = [pattern]
    while stack:
        part = stack.pop()
        if not part:
            continue
        if part.type in ('identifier', 'shorthand_property_identifier_pattern'):
            yield part.text.decode()
        elif part.type in ('parameters', 'formal_parameters', 'pattern_list', 'tuple_pattern',
                           'list_pattern', 'object_pattern', 'array_pattern', 'as_pattern_target',
                           'list_splat_pattern', 'dictionary_splat_pattern', 'rest_pattern'):
            stack.extend(part.named_children)
        elif part.type == 'pair_pattern':
            stack.append(field(part, 'value'))
        elif part.type in ('assignment_pattern', 'object_assignment_pattern'):
            stack.append(field(part, 'left'))
        elif part.type in ('required_parameter', 'optional_parameter'):
            stack.append(field(part, 'pattern'))
        elif part.type in ('default_parameter', 'typed_default_parameter'):
            stack.append(field(part, 'name'))
        elif part.type == 'typed_parameter' and part.named_children:
            stack.append(part.named_children[0])


def collect(tree, rel, lang, nodes, sites, refs, shadow, notes):
    # 默认参数在外层作用域求值。独立保存被定义者，避免误画函数体调用边。
    stack = [(tree.root_node, None, None, None, frozenset())]
    while stack:
        item, owner, defining, class_id, block_names = stack.pop()
        if (item.type in ('comment', 'line_comment', 'block_comment') or
                (lang == 'python' and item.type == 'string' and item.parent.type == 'expression_statement')):
            for row in range(item.start_point.row, item.end_point.row + 1):
                start = item.start_point.column if row == item.start_point.row else 0
                end = item.end_point.column if row == item.end_point.row else None
                notes.setdefault(row+1, []).append((start, end))
        if item.type in ('class_definition', 'class_declaration', 'class', 'class_specifier',
                         'struct_specifier', 'abstract_class_declaration'):
            class_id = f'{rel}:class:{item.start_byte}'
        name = definition(item)
        outer = owner
        if name:
            label = name.text.decode()
            owner = f'{rel}:{item.start_point.row + 1}:{item.start_point.column + 1}'
            start = item.parent if item.parent.type == 'decorated_definition' else item
            node = dict(id=owner, name=label, file=rel, language=lang, parent=outer,
                        qualname=qualified_name(item, label) if lang == 'python' else label,
                        first=start.start_point.row + 1, **position(item))
            if class_id:
                node['class_id'] = class_id
            if lang in ('javascript', 'typescript', 'tsx') and (key := export_name(item, label)):
                node['export'] = key
            nodes.append(node)
            param_owner = field(item, 'value') if item.type == 'variable_declarator' else item
            if lang in ('python', 'javascript', 'typescript', 'tsx'):
                params = field(param_owner, 'parameters') or field(param_owner, 'parameter')
                shadow.update((rel, owner, p) for p in bound_names(params))
        # 类体的导入、属性和方法属于类自己的命名空间，不影响所在模块。
        scope = class_id or owner
        if item.type in ('import_statement', 'import_from_statement'):
            for local, mod, symbol in imports(item, lang):
                refs[rel, scope, local].append((mod, symbol, item.start_point.row + 1))
        # let/const 解构局限于所在块，不能遮住块外使用的同名导入。
        block_decl = (item.type == 'variable_declarator' and item.parent.type == 'lexical_declaration'
                      and item.parent.parent.type == 'statement_block')
        if not block_decl and not name and item.type in (
                'assignment', 'assignment_expression', 'variable_declarator',
                'for_statement', 'as_pattern', 'named_expression'):
            lhs = field(item, 'left') or field(item, 'name') or field(item, 'alias')
            shadow.update((rel, scope, p) for p in bound_names(lhs))
        if lang in ('javascript', 'typescript', 'tsx'):
            if item.type == 'statement_block':
                block_names = block_names.union(
                    p for decl in item.named_children if decl.type == 'lexical_declaration'
                    for var in decl.named_children if var.type == 'variable_declarator' and not definition(var)
                    for p in bound_names(field(var, 'name')))
            elif item.type in ('for_in_statement', 'catch_clause'):
                block_names = block_names.union(bound_names(field(item, 'left') or field(item, 'parameter')))
            elif item.type == 'arrow_function':
                block_names = block_names.union(bound_names(field(item, 'parameters') or field(item, 'parameter')))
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
                if class_id:
                    sites[-1]['class_scope'] = class_id
                if callee.partition('.')[0] in block_names:
                    sites[-1]['block_shadow'] = True
        for child in reversed(item.named_children):
            if lang == 'python' and name and child != field(item, 'body'):
                stack.append((child, outer, owner, class_id, block_names))
            else:
                stack.append((child, owner, defining, None if name else class_id, block_names))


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
