"""静态名称绑定。仅把具有明确作用域或导入依据的关系放入 edges。"""
from collections import defaultdict
import posixpath
import re


def module_files(path, lang, module, files):
    parent = posixpath.dirname(path)
    if lang == 'python':
        dots = len(module) - len(module.lstrip('.'))
        suffix = module[dots:].replace('.', '/')
        if dots:
            roots = [posixpath.join(parent, *(['..'] * (dots - 1)))]
        else:
            roots = ['', 'src', parent]
            if '/src/' in path:
                roots.append(path.split('/src/')[0] + '/src')
        bases = {posixpath.normpath(posixpath.join(root, suffix)) for root in roots}
        return {posixpath.normpath(base + ext) for base in bases for ext in ('.py', '/__init__.py')} & files
    if not module.startswith('.'):
        return set()
    base = posixpath.normpath(posixpath.join(parent, module))
    # TS 源文件常使用生成后的 .js 路径，先查同名源码，再回退到原路径。
    if base.endswith('.js') and lang in ('typescript', 'tsx'):
        for suffix in ('.ts', '.tsx'):
            source = base[:-3] + suffix
            if source in files:
                return {source}
    if base in files:
        return {base}
    return {posixpath.normpath(base + mid + '.' + ext) for mid in ('', '/index')
            for ext in ('js', 'jsx', 'ts', 'tsx', 'mjs', 'cjs')} & files


def imports(item, lang):
    """产生本地名称、来源模块、导入名称。空名称表示模块或命名空间。"""
    if lang == 'python':
        module = item.child_by_field_name('module_name')
        for spec in item.children_by_field_name('name'):
            alias = spec.child_by_field_name('alias')
            name = (spec.child_by_field_name('name') or spec).text.decode()
            local = alias.text.decode() if alias else name.split('.')[0]
            if module:
                yield local, module.text.decode(), name
            else:
                yield local, name if alias else local, ''
    elif lang in ('javascript', 'typescript', 'tsx'):
        source = item.child_by_field_name('source')
        if not source:
            return
        module = source.text.decode()[1:-1]
        for clause in item.named_children:
            if clause.type != 'import_clause':
                continue
            for part in clause.named_children:
                if part.type == 'identifier':
                    yield part.text.decode(), module, 'default'
                elif part.type == 'namespace_import':
                    yield part.named_children[-1].text.decode(), module, ''
                elif part.type == 'named_imports':
                    for spec in part.named_children:
                        name = spec.child_by_field_name('name')
                        if name:
                            alias = spec.child_by_field_name('alias') or name
                            yield alias.text.decode(), module, name.text.decode()


class Bindings:
    def __init__(self, nodes, files):
        self.nodes = {n['id']: n for n in nodes}
        self.files = set(files)
        self.by_name = defaultdict(list)
        self.by_scope = defaultdict(list)
        for n in nodes:
            self.by_name[n['language'], n['name']].append(n)
            self.by_scope[n['file'], n.get('class_id') or n['parent'], n['name']].append(n)

    def scope_chain(self, caller, class_scope):
        if class_scope:
            yield class_scope
        while caller:
            yield caller
            node = self.nodes[caller]
            if node['language'] in ('java', 'cpp') and node.get('class_id'):
                yield node['class_id']
            caller = node['parent']
        yield None

    def imported(self, file, lang, binding, attrs):
        module, name, _ = binding
        if lang == 'python' and attrs:
            # from pkg import util as u; u.save() 与 import pkg.util 两种形式。
            sub = '.'.join(filter(None, [name, *attrs[:-1]]))
            if sub:
                module += ('' if module.endswith('.') else '.') + sub
            name = attrs[-1]
        elif attrs:
            if name or len(attrs) != 1:
                return []
            name = attrs[0]
        if not name:
            return []
        options = []
        for path in sorted(module_files(file, lang, module, self.files)):
            if lang == 'python':
                options.extend(n for n in self.by_scope[path, None, name] if n['qualname'] == name)
            else:
                options.extend(n for n in self.exports.get((path, name), []))
        return options

    def resolve(self, site):
        file, lang, caller = site['file'], site['language'], site['caller_id']
        target = site['callee']
        if not re.fullmatch(r'[\w$]+(?:\.[\w$]+)*', target):
            return [], False, '间接调用或动态表达式，目标未知'
        name, *attrs = target.split('.')
        if site.get('block_shadow'):
            return [], False, '局部绑定，运行时目标未知'
        for owner in self.scope_chain(caller, site.get('class_scope')):
            key = file, owner, name
            if len(attrs) == 1 and owner in self.nodes:
                cls = self.nodes[owner].get('class_id')
                if cls and (name in ('self', 'cls') if lang == 'python' else name == 'this'):
                    matches = self.by_scope[file, cls, attrs[0]]
                    return matches, True, '同类方法静态引用，运行时可能重写'
            if key in self.shadow:
                return [], False, '形参或局部赋值，运行时目标未知'
            refs = self.imports.get(key, [])
            local = self.by_scope.get(key, [])
            if refs:
                options = [n for ref in refs for n in self.imported(file, lang, ref, attrs)]
                if not attrs:
                    options.extend(local)
                evidence = '显式导入 ' + '、'.join(f'{r[0]} (L{r[2]})' for r in refs)
                if not options:
                    evidence += '，仓库内未定位导出定义'
                # 多次导入同一个包的不同子模块，根名称仍指向同一个包。
                return options, len({(mod, symbol) for mod, symbol, _ in refs}) == 1 and not local, evidence
            if not attrs and local:
                return local, True, '同文件作用域内定义'
        if attrs:
            return [], False, '对象类型未知，未按方法名连线'
        options = self.by_name.get((lang, name), [])
        return options, False, '仅同名，缺少引用依据' if options else '未定位定义或属于外部依赖'

    def link(self, sites, imports_by_scope, shadow):
        self.imports = imports_by_scope
        self.shadow = shadow
        self.exports = defaultdict(list)
        for n in self.nodes.values():
            if n.get('export'):
                self.exports[n['file'], n['export']].append(n)
        edges = []
        for site in sites:
            options, direct, evidence = self.resolve(site)
            ids = list(dict.fromkeys(n['id'] for n in options))
            status = 'resolved' if direct and len(ids) == 1 else 'candidate' if ids else 'unknown'
            site.update(candidates=ids, evidence=evidence, status=status)
            if status == 'resolved' and site['caller_id'] and site['phase'] == 'body':
                edges.append(dict(source=site['caller_id'], target=ids[0],
                                  line=site['line'], site_id=site['site_id']))
        return edges
