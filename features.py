"""从快照提取可查证的候选。阅读顺序与静态调用边分别保存。"""
from collections import Counter, defaultdict, deque
from hashlib import sha256
from pathlib import PurePosixPath
import re

from selection import candidates

OPTION = re.compile(r'(?<![\w-])--[a-zA-Z][\w-]*')
QUOTED = re.compile(r"""(["'\x60])([^\n"'\x60]{2,120})\1""")
ASSERT = re.compile(r'\b(?:assert\b|assert\w+\(|expect\(|self\.assert)')
OUTPUT = re.compile(r'\b(?:print|echo|log|alert|send|display|show|render|setText|toast|message|write|label|title|prompt|text|button|placeholder)\b', re.I)
FAIL = re.compile(r'\b(?:raise|throw|error|fail|warn|panic|exception)\b', re.I)
CALLBACK = re.compile(r"""(?<![\w.])(?:callback|handler|on_click|action|command)["']?\]?\s*[,=:]\s*(\w+)\s*(?=[,)]|$)""")
CONDITION = re.compile(r'^(?:if|elif|while|case|switch)\b')
RESULT = re.compile(r'\b(?:throw|raise|return)\b|\b(?:exit|quit|abort|print|echo|send|write|alert|display|render|log|fail)\s*\(')
ENTRY = {'main', '__main__', 'cli', 'run', 'start', 'execute', 'handle', 'dispatch'}
LABELS = {'--help': ['帮助', '用法', '显示帮助', '帮助选项', '帮助信息', 'help', '-h'],
          '--version': ['版本', '版本号', 'version'], '--verbose': ['详细输出', '详细日志'],
          '--quiet': ['静默', '安静模式'], '--output': ['输出文件', '导出']}


def category(path):
    file = PurePosixPath(path.lower())
    if file.name.startswith('readme'):
        return '说明'
    if {'tests', 'test', '__tests__'} & set(file.parts) or file.stem.startswith('test_') or file.stem.endswith(('_test', '.test', '.spec')):
        return '测试'
    if {'examples', 'example', 'samples', 'demo', 'docs'} & set(file.parts):
        return '示例'
    return '实现'


def ref(path, line, role, node=None):
    return dict(file=path, line=line, role=role, node=node and node['id'])


def usage(text, kind):
    """用原文做触发词。纯断言保留出处，但不能充当实现。"""
    flags = set(OPTION.findall(text))
    if kind == '测试':
        role = '断言' if ASSERT.search(text) else '测试配置' if text.startswith('@') else '测试输入'
    elif kind != '实现':
        role = kind
    elif flags:
        role = '参数'
    elif FAIL.search(text):
        role = '报错'
    elif OUTPUT.search(text):
        role = '文案'
    else:
        role = '参数'
    for flag in sorted(flags):
        yield flag, role
    if flags:
        return
    if kind == '说明' and re.match(r'^(?:\$ |>>> |python |npm |npx |pip |curl )', text):
        yield text[:120], role
    if role in ('测试输入', '断言', '文案', '报错', '示例') and not text.startswith(('#', '//', '"""', "'''")):
        for match in QUOTED.finditer(text):
            value = match[2].strip()
            if (len(value) >= 2 and any(c.isalnum() for c in value) and not value.startswith('\\')
                    and value not in ('callback', 'is_flag', 'is_eager', 'expose_value', 'help')):
                yield value, role
    if kind == '实现' and (m := re.search(r'>([^<>\n]{2,80})</', text)):
        yield m[1].strip(), '文案'


def overview(graph, lines, kinds):
    directories, components = Counter(), Counter()
    for path in graph['files']:
        root, sep, _ = path.partition('/')
        directories[root + '/' if sep else '根目录'] += 1
        if path in graph['analysis']:
            parts = path.split('/')
            component = '/'.join(parts[:2] if root in ('src', 'lib', 'packages') else parts[:1])
            components[kinds[path], component] += 1
    purpose = None
    for path in sorted(lines, key=lambda f: (f.count('/'), f)):
        if kinds[path] != '说明':
            continue
        for i, raw in enumerate(lines[path][:80], 1):
            text = raw.strip()
            if len(text) >= 6 and text[0].isalnum() and 'http' not in text:
                purpose = ref(path, i, '项目说明')
                break
        if purpose:
            break
    entries = [ref(n['file'], n['line'], n['qualname'], n) for n in graph['nodes']
               if n['name'] in ENTRY and kinds[n['file']] == '实现']
    for site in graph['sites']:
        if site['phase'] == 'module' and site['status'] == 'resolved' and kinds[site['file']] == '实现':
            entries.append(ref(site['file'], site['line'], site['callee'] + '()'))
    return dict(purpose=purpose, directories=directories.most_common(), entries=entries,
                components=[dict(role=role, path=path, count=count)
                            for (role, path), count in components.most_common()])


def entry_path(start, incoming, nodes, kinds):
    # 逆向寻找有明确调用依据的入口。遇到递归或框架派发时不补造边。
    queue, seen = deque([(start, [])]), {start}
    while queue and len(seen) <= 200:
        current, path = queue.popleft()
        if nodes[current]['name'] in ENTRY:
            return path
        for edge in incoming[current]:
            caller = edge['source']
            if caller not in seen and kinds[nodes[caller]['file']] == '实现':
                seen.add(caller)
                queue.append((caller, [edge] + path))
    return []


def split_comments(raw, intervals):
    """语法树的列按字节计算。保留多个块注释前后及中间的代码。"""
    data = bytearray(raw.encode())
    comments = []
    for start, end in intervals:
        comments.append(data[start:end].decode())
        data[start:end] = b' ' * len(data[start:end])
    return data.decode(), ' '.join(comments)


def result_lines(rows, start, end, cond, lang):
    """只查找条件体里的结果，同时支持单行分支和独占一行的左花括号。"""
    begin = cond or start
    header = rows[begin-1].strip()
    indent = len(rows[begin-1]) - len(rows[begin-1].lstrip())
    braces = False
    for i in range(begin, min(end, begin + 16) + 1):
        raw = rows[i-1]
        text = raw.strip()
        if not text:
            continue
        if cond and i == begin:
            if lang == 'python':
                text = header.partition(':')[2].strip()
            else:
                braces = '{' in header
                text = header.partition('{')[2] if braces else header.partition(')')[2]
                if not braces and header.endswith(')'):
                    text = ''
        elif cond:
            if text == '{':
                braces = True
                continue
            if text.startswith('}') or (not braces and len(raw)-len(raw.lstrip()) <= indent):
                break
        if match := RESULT.search(text):
            yield i
            if match[0].split('(')[0].strip() in ('exit', 'quit', 'abort', 'raise', 'throw', 'return'):
                break


def index_features(graph, notes):
    lines = {f: s.split('\n') for f, s in graph['sources'].items()}
    tests = {(t['test_id'].split('::')[0], t['line']): t for _, t in candidates(graph)}
    kinds = {f: category(f) for f in lines}
    for file, _ in tests:
        kinds[file] = '测试'
    graph['overview'] = overview(graph, lines, kinds)
    nodes = {n['id']: n for n in graph['nodes']}
    defs, children = defaultdict(list), defaultdict(list)
    for n in nodes.values():
        defs[n['file']].append(n)
        children[n['file'], n['parent'], n['name']].append(n)
    incoming, outgoing = defaultdict(list), defaultdict(list)
    for edge in graph['edges']:
        incoming[edge['target']].append(edge)
        outgoing[edge['source']].append(edge)
    refs, callbacks, test_refs, triggers = (defaultdict(list) for _ in range(4))
    test_nodes, inputs = {}, set()
    for file in sorted(lines):
        rows = lines[file]
        kind = kinds[file]
        if file not in graph['analysis'] and kind == '实现' and not file.endswith(('.html', '.vue', '.svelte')):
            continue
        starts, active = defaultdict(list), []
        for n in defs[file]:
            starts[n['line']].append(n)
        for i, raw in enumerate(rows, 1):
            while active and active[-1]['end'] < i:
                active.pop()
            active.extend(starts[i])
            node = active[-1] if active else None
            text = raw.strip()
            if not text or len(text) > 2000:
                continue
            # 说明文字可供检索，但不能把注释里的命令当成实现。
            if i in notes.get(file, ()):
                rows[i-1], comment = split_comments(raw, notes[file][i])
                for flag in sorted(set(OPTION.findall(comment))):
                    refs[flag].append(ref(file, i, '注释', node))
                text = rows[i-1].strip()
                if not text:
                    continue
            if kind == '实现' and (m := CALLBACK.search(text)):
                targets = (node and children[file, node['id'], m[1]]) or [
                    n for n in children[file, None, m[1]] if not n.get('class_id')]
                for target in targets:
                    # 模块顶层的登记只能关联到本行的选项，不能串到其他登记。
                    key = node['id'] if node else (file, i)
                    callbacks[key].append((i, target))
            if kind == '测试' and active:
                test = tests.get((file, active[0]['line']))
                if test and i == active[0]['line']:
                    test_nodes[test['test_id']] = active[0]
                    title = active[0]['name'].removeprefix('test_').replace('_', ' ')
                    if title:
                        triggers[test['test_id']].append(title)
                        refs[title].append(ref(file, i, '测试名称', active[0]))
                if test and ASSERT.search(text):
                    test_refs[test['test_id']].append(ref(file, i, '断言', node))
            else:
                test = None
            for term, role in usage(text, kind):
                if term:
                    refs[term].append(ref(file, i, role, node))
                    if test and (role == '测试输入' or role == '断言' and '(' in text):
                        triggers[test['test_id']].append(term)
                        if role == '测试输入':
                            inputs.add((test['test_id'], term))

    related = defaultdict(list)
    for test in tests.values():
        tid = test['test_id']
        for term in set(triggers[tid]):
            # 优先选把触发词作为输入、有输出断言、测试名也相关的用例。
            name = tid.split('::')[-1]
            score = ((tid, term) not in inputs, not test_refs[tid], term.strip('-') not in name,
                     len(triggers[tid]), tid)
            related[term].append((score, test))

    def add_assertion(steps, tid, trigger):
        if not tid:
            return
        for assertion in test_refs[tid]:
            if trigger and trigger['file'] == assertion['file'] and assertion['line'] < trigger['line']:
                continue
            if assertion not in steps:
                steps.append(assertion)
            break

    def route(anchor, callback, trigger_ref, tid):
        steps, gaps = [], []
        if trigger_ref:
            steps.append(trigger_ref)
        if not anchor:
            add_assertion(steps, tid, trigger_ref)
            return steps, None, ['缺少可定位的实现，请查看原文或搜索文件。']
        n = nodes[anchor['node']] if anchor['node'] else None
        path = entry_path(n['id'], incoming, nodes, kinds) if n else []
        for j, edge in enumerate(path):
            owner = nodes[edge['source']]
            role = '入口' if j == 0 else '参数解析' if 'parse' in nodes[edge['target']]['name'] else '静态引用'
            step = ref(owner['file'], edge['line'], role, owner)
            step['site_id'] = edge['site_id']
            steps.append(step)
        if not path and n:
            steps.append(ref(n['file'], n['line'], '入口候选', n))
            if n['name'] not in ENTRY:
                gaps.append('未沿明确引用找到更上层的入口。')
        if not n or (anchor['line'] != n['line'] and not CONDITION.match(
                lines[anchor['file']][anchor['line']-1].strip())):
            steps.append(anchor)
        if callback:
            line, target = callback
            steps.append(ref(anchor['file'], line, '回调登记', n))
            gaps.append('回调登记与实际派发之间有动态连接，需核对同次运行。')
            n = target
        if not n:
            return steps, None, gaps + ['未定位到所属定义。']
        file = n['file']
        start = n['line'] if callback else anchor['line']
        rows = lines[file]
        if callback or anchor['role'] == '直接引用':
            cond = next((i for i in range(start, min(n['end'], start + 60) + 1)
                         if CONDITION.match(rows[i-1].strip())), None)
        else:
            # 只考虑触发行本身或直接包围它的条件，避免误选后面无关的 if。
            cond = start if CONDITION.match(rows[start-1].strip()) else None
            if not cond and n['language'] == 'python':
                indent = len(rows[start-1]) - len(rows[start-1].lstrip())
                for i in range(start-1, n['line'], -1):
                    text = rows[i-1].strip()
                    if text and len(rows[i-1])-len(rows[i-1].lstrip()) < indent:
                        if CONDITION.match(text):
                            cond = i
                        break
        if cond:
            steps.append(ref(file, cond, '关键判断', n))
        else:
            gaps.append('未找到与该触发方式关联的条件。')
        target = anchor if anchor['role'] in ('文案', '报错') and not callback else None
        if not target and (callback or anchor['role'] == '直接引用' or cond == start):
            for i in result_lines(rows, start, n['end'], cond, n['language']):
                target = ref(file, i, '结果候选', n)
                steps.append(target)
        if not target:
            target = ref(file, cond or start, '核对位置', n)
            gaps.append('尚未定位结果，先核对候选行。')
        add_assertion(steps, tid, trigger_ref)
        return steps, target, gaps

    features = []
    for term, evidence in refs.items():
        matches = [test['test_id'] for _, test in sorted(related[term])]
        tid = matches[0] if matches else None
        test_node = test_nodes.get(tid)
        usage_ref = next((r for r in evidence if test_node and r['file'] == test_node['file']
                          and test_node['line'] <= r['line'] <= test_node['end']
                          and r['role'] in ('测试输入', '测试名称', '断言')), None)
        usage_ref = usage_ref or next((r for r in evidence if r['role'] in ('示例', '说明', '测试输入')), None)
        choices = {}
        for r in evidence:
            if kinds[r['file']] != '实现' or r['role'] == '注释':
                continue
            key = r['node'] or (r['file'], r['line'])
            text = lines[r['file']][r['line']-1].strip()
            priority = (0 if callbacks.get(key) else 1 if CONDITION.match(text) else 2,
                        not r['node'], '"""' in text or text.startswith(('#', ':', '//')),
                        not ('=' in text or '(' in text), len(text))
            if key not in choices or choices[key][0] > priority:
                choices[key] = priority, r
        if not choices and usage_ref and usage_ref['node']:
            # 字面量只跟随触发行的引用。测试名可指向唯一直接调用的实现。
            by_title = usage_ref['role'] == '测试名称'
            targets = {edge['target'] for edge in outgoing[usage_ref['node']]
                       if (by_title or edge['line'] == usage_ref['line'])
                       and kinds[nodes[edge['target']]['file']] == '实现'}
            if not by_title or len(targets) == 1:
                for key in sorted(targets):
                    dest = nodes[key]
                    choices[key] = (3,), ref(dest['file'], dest['line'], '直接引用', dest)
        # 同一触发词可能对应多个实现，保留可分别选择的候选。
        alternatives = sorted(choices.values(), key=lambda item: item[0]) or [((), None)]
        for _, anchor in alternatives[:6]:
            registrations = []
            if anchor and anchor['role'] == '参数':
                key = anchor['node'] or (anchor['file'], anchor['line'])
                registrations = callbacks.get(key, [])
                inline = [r for r in registrations if r[0] == anchor['line']]
                registrations = inline or registrations
            for callback in (registrations or [None])[:4]:
                steps, target, gaps = route(anchor, callback, usage_ref, tid)
                identity = (graph['snapshot_id'], term, anchor, callback and (callback[0], callback[1]['id']))
                key = sha256(repr(identity).encode()).hexdigest()[:20]
                features.append(dict(feature_id=key, snapshot_id=graph['snapshot_id'], trigger=term,
                                     aliases=LABELS.get(term, []), steps=steps, target=target,
                                     test_ids=matches, gaps=gaps, source_refs=evidence[:30]))
    features.sort(key=lambda f: (not any(s['role'] == '回调登记' for s in f['steps']),
                                 not f['target'], not f['trigger'].startswith('--'), not f['test_ids'],
                                 -len(f['test_ids']), f['trigger']))
    graph['features'] = features
