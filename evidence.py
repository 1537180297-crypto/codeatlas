"""D 阶段只读查询。源码和运行均来自同一份已保存的报告。"""
import argparse
from collections import Counter
import json
import re
from pathlib import Path


def read_evidence(graph, file, start, end, run_ids=()):
    snapshot = graph.get('snapshot_id')
    if not snapshot:
        raise ValueError('报告缺少快照编号')
    if file not in graph['sources']:
        raise ValueError('快照中没有该文件')
    lines = graph['sources'][file].replace('\r\n', '\n').replace('\r', '\n').split('\n')
    if lines[-1] == '':
        lines.pop()
    if (type(start) is not int or type(end) is not int
            or not 1 <= start <= end <= len(lines) or end - start >= 80):
        raise ValueError('请选择文件内连续的 1–80 行')

    source = [dict(line=i, text=lines[i-1].removesuffix('\r')) for i in range(start, end+1)]
    runs = []
    for run_id in dict.fromkeys(run_ids):
        records = [r for r in graph['runs'] if r.get('run_id') == run_id]
        if len(records) != 1 or not run_id:
            raise ValueError('运行不存在或编号重复')
        record = records[0]
        scenario = record.get('scenario_id')
        if record.get('snapshot_id') != snapshot or not scenario:
            raise ValueError('运行不属于当前快照或缺少场景编号')
        # C 阶段事件继承所属运行的快照。若事件另有标识，也必须一致。
        fields = ('seq', 'line', 'event', 'qualname', 'frame_id', 'parent_frame_id')
        events = [{k: e[k] for k in fields if k in e}
                  for e in graph['events']
                  if e.get('run_id') == run_id and e.get('scenario_id') == scenario
                  and e.get('snapshot_id', snapshot) == snapshot
                  and e.get('file') == file and start <= e['line'] <= end]
        runs.append(dict(run_id=run_id, scenario_id=scenario, status=record['status'],
                         reason=record.get('reason'), exit_code=record.get('exit_code'),
                         truncated=record.get('truncated'), events=events))
    return dict(snapshot_id=snapshot, file=file, source=source, runs=runs)


def valid_reference(context, ref):
    """仅认可本次查询返回的位置。引用存在与结论成立需分别核对。"""
    if not isinstance(ref, dict) or type(ref.get('line')) is not int:
        return False
    location = dict(snapshot_id=context['snapshot_id'], file=context['file'], line=ref['line'])
    if not any(row['line'] == ref['line'] for row in context['source']):
        return False
    if ref == location:
        return True
    if type(ref.get('seq')) is not int:
        return False
    return any(ref == dict(location, run_id=r['run_id'], scenario_id=r['scenario_id'], seq=e['seq'])
               for r in context['runs'] for e in r['events'] if e['line'] == ref['line'])


MAX_CHARS = 24000
MAX_TOOLS = 12
MAX_FILES = 6
MAX_RANGES = 12


def candidates(graph, question, ids):
    """同名触发词保留不同实现。弱匹配只作候选，不升级为命中。"""
    features = [f for f in graph.get('features', []) if f['snapshot_id'] == graph['snapshot_id']]
    by_id = {f['feature_id']: f for f in features}
    if any(k not in by_id for k in ids):
        raise ValueError('候选不属于当前快照')
    query = question.casefold()

    def score(f):
        def matches(term):
            if term.isascii() and re.fullmatch(r'[a-z0-9_-]+', term):
                return re.search(r'(?<![a-z0-9_-])'+re.escape(term)+r'(?![a-z0-9_-])', query)
            return term in query
        return max((len(t) for t in [f['trigger'], *f.get('aliases', [])]
                    if len(t) > 1 and matches(t.casefold())), default=0)

    ranked = sorted(((score(f), f) for f in features), key=lambda item: item[0], reverse=True)
    pool = [(by_id[k], '用户选择') for k in ids]
    if len(ids) < 2:
        pool += [(f, '触发词匹配') for weight, f in ranked if weight and f['feature_id'] not in ids]
    if len(pool) < 2:
        symbols = set(re.findall(r'(?<![\w-])[A-Za-z_]\w*(?:\.\w+)*', question, re.ASCII))
        targets = {(f.get('target') or {}).get('node') for f, _ in pool}
        for node in graph.get('nodes', []):
            if node['id'] not in targets and symbols.intersection((node['name'], node['qualname'])):
                pool.append((dict(trigger=node['qualname'], target=dict(node, node=node['id'])), '定义匹配'))
            if len(pool) >= 5:
                break
    if len(pool) < 2:
        # 先保留有多处用法的触发词，再补不同项目入口。没有索引时仍可读定义。
        common = sorted(features, key=lambda f: len(f.get('source_refs', [])), reverse=True)
        used = {f['trigger'] for f, _ in pool}
        for f in common:
            if f['trigger'] not in used:
                pool.append((f, '高频出处备选'))
                used.add(f['trigger'])
            if len(pool) >= 3:
                break
        entries = graph.get('overview', {}).get('entries', [])
        for entry in entries or graph.get('nodes', []):
            name = entry.get('role') or entry.get('qualname') or entry['file']
            if name not in used:
                pool.append((dict(trigger=name, target=entry), '项目入口或定义备选'))
                used.add(name)
            if len(pool) >= 5:
                break
    return pool[:5]


class ReadingPlan:
    """一次请求的快照视图。批量索引查询按工具计数，输出另受行数、文件和字符限制。"""
    def __init__(self, graph, data):
        self.g = graph
        self.snapshot = graph['snapshot_id']
        self.nodes = {n['id']: n for n in graph.get('nodes', [])}
        self.lines = {}
        self.spans = []
        self.refs = {}
        self.tools = []
        self.events = {}
        self.warnings = []
        self.payload = dict(mode=data['mode'], question=data['question'].strip(),
                            candidates={}, sources={}, sites={}, runs={})
        self.lookup('运行与场景')
        for prefix, rid in zip('ABC', data['runs']):
            matches = [r for r in graph['runs'] if r['run_id'] == rid]
            if len(matches) != 1 or matches[0]['snapshot_id'] != self.snapshot or not matches[0].get('scenario_id'):
                raise ValueError('运行或场景无效')
            r = matches[0]
            rows = [e for e in graph['events'] if e.get('run_id') == rid
                    and e.get('scenario_id') == r['scenario_id']
                    and e.get('snapshot_id', self.snapshot) == self.snapshot]
            if len({e['seq'] for e in rows}) != len(rows):
                raise ValueError('事件序号重复')
            self.events[prefix] = rows
            label = (r.get('example') or {}).get('label') or r.get('test_id')
            self.payload['runs'][prefix] = dict(label=label, test=r.get('test_id'), status=r['status'],
                reason=r.get('reason'), exit_code=r.get('exit_code'), truncated=r.get('truncated'),
                total_events=len(rows), events_truncated=bool(rows), events={})

    def lookup(self, name):
        if len(self.tools) >= MAX_TOOLS:
            raise ValueError('只读查询预算已用完')
        self.tools.append(name)

    def rows(self, file):
        if file not in self.lines:
            text = self.g['sources'].get(file, '')
            rows = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
            self.lines[file] = rows[:-1] if not rows[-1] else rows
        return self.lines[file]

    def text(self):
        return json.dumps(self.payload, ensure_ascii=False, separators=(',', ':'))

    def window(self, file, start, end, strict=False):
        rows = self.rows(file)
        if not strict:
            start, end = max(1, start), min(len(rows), end)
        if not 1 <= start <= end <= len(rows) or end-start >= 80:
            return False
        if any(f == file and a <= start and end <= b for f, a, b in self.spans):
            return False
        if len(self.spans) >= (MAX_RANGES if strict else 9) or len({file, *(f for f, _, _ in self.spans)}) > (MAX_FILES if strict else 5):
            self.warnings.append('已达到片段或文件上限')
            return False
        name = 'S' + str(len(self.spans)+1)
        part = {f'{name}:L{i}': rows[i-1] for i in range(start, end+1)}
        sources = self.payload['sources']
        sources[name] = dict(file=file, lines=part)
        if len(self.text()) > (MAX_CHARS if strict else 13500):
            del sources[name]
            self.warnings.append('部分源码超出字符预算')
            return False
        self.spans.append((file, start, end))
        for i, key in enumerate(part, start):
            self.refs[key] = dict(snapshot_id=self.snapshot, file=file, line=i)
        return True

    def around(self, ref, radius=2):
        if ref and ref.get('file') and ref.get('line'):
            self.window(ref['file'], ref['line']-radius, ref['line']+radius)

    def source_key(self, file, line):
        for i, (f, a, b) in enumerate(self.spans, 1):
            if f == file and a <= line <= b:
                return f'S{i}:L{line}'

    def add_event(self, prefix, e, cap=MAX_CHARS):
        run = self.payload['runs'][prefix]
        events = run['events']
        key = f"{prefix}#{e['seq']}"
        source = self.source_key(e['file'], e['line'])
        if not source or key in events or len(events) >= 100:
            return False
        events[key] = (f"{e['event']} {source} {e.get('qualname','?')} "
                       f"frame={e.get('frame_id')} parent={e.get('parent_frame_id')}")
        if len(self.text()) > cap:
            del events[key]
            return False
        run['events_truncated'] = len(events) < run['total_events']
        self.refs[key] = dict(self.refs[source], run_id=e['run_id'], scenario_id=e['scenario_id'], seq=e['seq'])
        return True

    def trace_windows(self):
        self.lookup('测试源码与断言')
        inputs = set()
        for run in self.payload['runs'].values():
            test = (run['test'] or '').split('::')
            if len(test) < 2:
                continue
            node = next((n for n in self.nodes.values() if n['file'] == test[0]
                         and n['qualname'].split('.') == [t.split('[')[0] for t in test[1:]]), None)
            if node:
                end = min(node['end'], node['line']+19)
                self.window(test[0], node['line'], end)
                for line in self.rows(test[0])[node['line']-1:end]:
                    inputs.update(re.findall(r'\b([a-zA-Z_]\w{2,})\s*=(?!=)', line))

        self.lookup('执行分歧与异常来源')
        # 追踪测试输入中的具名参数，以及某次运行独有的显式抛错位置。
        counts = Counter((e['file'], e['line']) for rows in self.events.values()
                         for e in rows if e['event'] == 'line')
        for rows in self.events.values():
            branches, errors = [], []
            for e in rows:
                if e['event'] != 'line':
                    continue
                lines = self.rows(e['file'])
                if not 1 <= e['line'] <= len(lines):
                    continue
                line = lines[e['line']-1].strip()
                if line.startswith(('if ', 'elif ')) and inputs.intersection(re.findall(r'\w+', line)):
                    branches.append(e)
                if line.startswith(('raise ', 'throw ')) and counts[e['file'], e['line']] == 1:
                    errors.append(e)
            for ref in branches[:1] + errors[:1]:
                self.around(ref)

    def plan(self, data):
        self.lookup('候选功能与入口')
        pool = candidates(self.g, data['question'], data.get('feature_ids', []))
        if data.get('selection'):
            sel = data['selection']
            read_evidence(self.g, sel['file'], sel['start'], sel['end'])
            if not self.window(sel['file'], sel['start'], sel['end']):
                raise ValueError('选区超出预算')
        self.lookup('定义与关键判断')
        anchors = []
        nodes = set()
        if data.get('selection'):
            nodes.update(n['id'] for n in self.nodes.values() if n['file'] == sel['file']
                         and n['line'] <= sel['start'] <= n['end'])
        if data['mode'] == 'explain' and not data.get('feature_ids'):
            pool = pool[:2]
        for i, (feature, reason) in enumerate(pool, 1):
            steps = feature.get('steps', [])
            target = feature.get('target') or next(iter(feature.get('source_refs', [])), None)
            if not target:
                continue
            refs = [target]
            for role in ('关键判断', '入口', '入口候选', '回调登记', '测试输入'):
                step = next((s for s in steps if s.get('role') == role), None)
                if step:
                    refs.append(step)
            cid = 'F'+str(i)
            self.payload['candidates'][cid] = dict(trigger=feature['trigger'][:160], basis=reason)
            node = self.nodes.get(target.get('node'))
            if node:
                nodes.add(node['id'])
                refs.insert(1, node)
            anchors.append((cid, refs))
            self.around(target, 4)
        self.trace_windows()
        self.lookup('跨文件局部路径')
        # 最多两跳，静态边始终与观测到的调用分开。
        sites = {s['site_id']: s for s in self.g.get('sites', [])}
        nearby = []
        incoming = nodes.copy()
        for _ in range(2):
            edges = [e for e in self.g.get('edges', []) if e['source'] in nodes or e['target'] in incoming]
            edges = [e for e in edges if e.get('site_id') in sites and e['site_id'] not in nearby][:4]
            nearby.extend(e['site_id'] for e in edges)
            nodes = {e['target'] for e in edges if e['source'] in nodes}
            incoming = {e['source'] for e in edges if e['target'] in incoming}
        self.lookup('源码片段与用法')
        if any('备选' in item['basis'] for item in self.payload['candidates'].values()):
            self.around(self.g.get('overview', {}).get('purpose'), 1)
        for cid, refs in anchors:
            for ref in refs[1:]:
                if self.events and ref.get('role') == '测试输入':
                    continue
                if not self.source_key(ref['file'], ref['line']):
                    self.around(ref, 1)
            self.payload['candidates'][cid]['refs'] = list(dict.fromkeys(
                key for ref in refs if (key := self.source_key(ref['file'], ref['line']))))
        self.lookup('静态调用点')
        follow_external = data.get('selection') or any(reason == '定义匹配' for _, reason in pool)
        for site in sites.values():
            if self.source_key(site['file'], site['line']) and site['site_id'] not in nearby:
                nearby.append(site['site_id'])
                if len(nearby) >= 10:
                    break
        for sid in nearby[:10]:
            site = sites[sid]
            # 行为检索已有跨文件路线，不再沿通用工具函数扩散到无关模块。
            if not follow_external and site['file'] not in {f for f, _, _ in self.spans}:
                continue
            if not self.source_key(site['file'], site['line']):
                self.around(site, 1)
            key = self.source_key(site['file'], site['line'])
            if not key:
                continue
            code = 'C'+str(len(self.payload['sites'])+1)
            self.payload['sites'][code] = dict(source=key, caller=site['caller_id'], callee=site['callee'][:100],
                status=site['status'], targets=site['candidates'][:3], basis=site['evidence'][:160])
            self.refs[code] = dict(self.refs[key], site_id=sid)
            if follow_external:
                for target in site['candidates'][:3]:
                    definition = self.nodes.get(target)
                    if definition and not self.source_key(definition['file'], definition['line']):
                        self.around(definition, 1)
        self.lookup('事件映射')
        # 各场景轮流分配剩余空间，避免第一条长轨迹耗光预算。
        groups = {p: [e for e in rows if self.source_key(e['file'], e['line'])]
                  for p, rows in self.events.items()}
        for i in range(100):
            for p, rows in groups.items():
                if i < len(rows):
                    self.add_event(p, rows[i], 21500)
        if len(self.text()) > MAX_CHARS:
            raise ValueError('资料超出字符预算，请减少候选')
        return self

    def supplement(self, requests):
        """只接受快照内精确位置。不解析表达式，不读取磁盘，不接受模型自定运行。"""
        before = len(self.refs)
        for req in requests[:3]:
            self.lookup('受限补查')
            if not isinstance(req, dict):
                continue
            kind = req.get('kind')
            if kind == 'definition' and set(req) == {'kind', 'symbol'}:
                symbol = req['symbol']
                if not isinstance(symbol, str) or not 0 < len(symbol) <= 200:
                    continue
                matches = [n for n in self.nodes.values() if symbol in (n['qualname'], n['id'], n['name'])]
                if len(matches) == 1:
                    n = matches[0]
                    self.window(n['file'], n['line'], min(n['end'], n['line']+14), True)
            elif kind == 'source' and set(req) == {'kind', 'file', 'start', 'end'}:
                file, a, b = req['file'], req['start'], req['end']
                if isinstance(file, str) and file in self.g['sources'] and type(a) is type(b) is int:
                    self.window(file, a, b, True)
            elif kind == 'event' and set(req) == {'kind', 'run', 'seq'}:
                prefix = req['run']
                if not isinstance(prefix, str) or type(req['seq']) is not int:
                    continue
                e = next((e for e in self.events.get(prefix, []) if e['seq'] == req['seq']), None)
                if e:
                    if not self.source_key(e['file'], e['line']):
                        self.window(e['file'], e['line'], e['line'], True)
                    self.add_event(prefix, e)
        return len(self.refs) > before


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('file')
    parser.add_argument('start', type=int)
    parser.add_argument('end', type=int)
    parser.add_argument('--run', action='append', default=[], help='运行编号，可重复指定')
    args = parser.parse_args()
    try:
        graph = json.loads(args.report.read_bytes())
        evidence = read_evidence(graph, args.file, args.start, args.end, args.run)
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
    print(json.dumps(evidence, ensure_ascii=False, indent=2))
