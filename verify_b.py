"""生成 B 阶段验收报告。仅固定的本地 demo 使用可信追踪。"""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from atlas import analyze, HERE
from coverage_check import check_feature, observations
from serve import publish, STORE
from snapshot import snapshot

CLICK = 'https://github.com/pallets/click'
REVISION = 'b2e30a175449cfda909ee4fbf4a29a6a071cad53'
QUESTION = '为什么加上帮助选项就提前退出'
CORE, DECORATORS = 'src/click/core.py', 'src/click/decorators.py'
EXPECTED = [('入口', CORE, 1489), ('参数解析', CORE, 1300), ('参数', DECORATORS, 567),
            ('回调登记', DECORATORS, 573), ('关键判断', DECORATORS, 562),
            ('结果候选', DECORATORS, 563), ('结果候选', DECORATORS, 564)]

MIXED = {
    'README.md': '# Demo\n\n这个示例在六种语言中展示函数调用。\n\n$ demo --compact\n',
    'main.py': 'def compact(): return 1\n\ndef main(args):\n    if "--compact" in args:\n'
               '        return compact()\n    return 0\n',
    'app.js': 'import {save as store} from "./store.js";\nexport function start(){ return store() }\n',
    'store.js': 'export function save(){ return "saved" }\n',
    'app.ts': 'import * as api from "./api";\nexport const run = () => api.fetchData();\n',
    'api.ts': 'export function fetchData(): number { return 123; }\n',
    'Task.java': 'class Task { int run(){ return compute(); } int compute(){ return 3; } }\n',
    'task.c': 'int read_one(void){return 1;}\nint run(void){return read_one();}\n',
    'task.cpp': 'int read_two(){return 2;}\nint run(){return read_two();}\n',
    'broken.py': 'def kept(): return 9\n\ndef broken(:\n    return 0\n',
}

BINDINGS = {
    'calls.py': '''from helpers import save as persist
import helpers as other

def save():
    return "local"

def default():
    return 1

def f(x=default()):
    return x

def main(obj, callback):
    other.save()
    persist()
    obj.save()
    callback()
    missing()
    return f()
''',
    'helpers.py': 'def save(): return "helpers"\ndef missing(): pass\n',
    'unrelated.py': 'def save(): return "unrelated"\ndef missing(): pass\n',
}


def sample(files, name):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for file, content in files.items():
            (root/file).parent.mkdir(parents=True, exist_ok=True)
            (root/file).write_text(content, encoding='utf8', newline='\n')
        return snapshot(root, 'fixture/' + name)


def local_reports():
    mixed = sample(MIXED, 'mixed')
    mixed['label'] = 'B · 六语言与不完整解析'
    assert len(mixed['languages']) == 6 and '解析不完整' in mixed['analysis']['broken.py']
    assert len({s['language'] for s in mixed['sites'] if s['status'] == 'resolved'}) == 6
    publish('b-mixed', mixed)
    calls = sample(BINDINGS, 'bindings')
    calls['label'] = 'B · 同名函数、导入与默认参数'
    sites = {s['callee']: s for s in calls['sites']}
    assert sites['other.save']['candidates'] == sites['persist']['candidates'] == ['helpers.py:1:1']
    assert sites['obj.save']['status'] == sites['callback']['status'] == 'unknown'
    assert len(sites['missing']['candidates']) == 2 and sites['missing']['status'] == 'candidate'
    assert sites['default']['phase'] == 'definition'
    publish('b-bindings', calls)
    demo = analyze(str(HERE/'demo'), 'main.py')
    demo['source'] = 'demo'
    demo['label'] = 'B · 缓存与同一行的两个调用点'
    prices = [s for s in demo['sites'] if s['callee'] == 'price']
    assert len(set(s['site_id'] for s in prices)) == 2
    assert sum(e['event'] == 'call' and e['node'] in prices[0]['candidates'] for e in demo['events']) == 1
    publish('b-cache', demo)
    return dict(languages=mixed['languages'], warnings=mixed['warnings'],
                bindings=calls['sites'], price_sites=prices, demo_events=demo['events'])


def help_feature(graph):
    assert graph['revision'] == REVISION and graph['source'] == CLICK
    feature = next(f for f in graph['features'] if f['trigger'] == '--help')
    assert any(alias in QUESTION for alias in feature['aliases'])
    actual = [(s['role'], s['file'], s['line']) for s in feature['steps']]
    assert [s for s in actual if s in EXPECTED] == EXPECTED
    assert feature['target']['line'] == 564 and feature['target']['file'] == DECORATORS
    assert len({f['feature_id'] for f in graph['features']}) == len(graph['features'])
    return feature


def static_checks(graph):
    """固定 Click 版本上回归类属性、重复包导入和断言顺序。"""
    edges = {edge['site_id']: edge['target'] for edge in graph['edges']}
    sites = [s for s in graph['sites']
             if (s['file'] == CORE and s['line'] == 3372 and s['callee'] == 'prompt')
             or (s['file'] == 'tests/test_utils.py' and 811 <= s['line'] <= 860
                 and s['callee'].startswith('click.utils.'))]
    assert len(sites) == 9
    for site in sites:
        assert site['status'] == 'resolved' and site['candidates'] == [edges[site['site_id']]]
        expected = 'termui' if site['callee'] == 'prompt' else 'utils'
        assert edges[site['site_id']].startswith(f'src/click/{expected}.py:')
    for f in graph['features']:
        steps = f['steps']
        assert len({(s['role'], s['file'], s['line'], s['node']) for s in steps}) == len(steps)
    steps = next(f['steps'] for f in graph['features'] if f['trigger'] == '--debug-logger-name')
    assert [(s['role'], s['line']) for s in steps] == [('测试输入', 507), ('断言', 510)]
    return dict(resolved=[dict(site_id=s['site_id'], target=edges[s['site_id']]) for s in sites],
                edge_count=len(edges), checked_features=len(graph['features']), debug_steps=steps)


def evidence(graph, feature):
    assert len(graph['runs']) == 2
    runs = []
    for run in graph['runs']:
        assert run['status'] == 'passed' and run['removed'] and not run['truncated']
        assert run['snapshot_id'] == graph['snapshot_id']
        events = [e for e in graph['events'] if e['run_id'] == run['run_id']]
        assert all(e['scenario_id'] == run['scenario_id'] for e in events)
        assert [e['seq'] for e in events] == list(range(1, len(events)+1))
        runs.append(dict(run=run, count=len(events), unmatched=sum(not e['node'] for e in events),
                         target_events=observations(graph, run, feature['target'])))
    assert not runs[0]['target_events'] and runs[1]['target_events']
    repeat = check_feature(graph, feature['feature_id'])
    assert '复用' in repeat and len(graph['runs']) == 2
    return dict(source=CLICK, revision=REVISION, question=QUESTION, expected=EXPECTED,
                static_checks=static_checks(graph),
                feature_id=feature['feature_id'], steps=feature['steps'], runs=runs, repeat=repeat)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument('--initial', action='store_true', help='只生成首批结果，留给网页触发补选')
    mode.add_argument('--evidence', action='store_true', help='核对网页已生成的两次运行')
    mode.add_argument('--fresh', action='store_true', help='另建一份可亲自触发补选的首批报告')
    args = cli.parse_args()
    result = local_reports()
    if args.evidence:
        graph = json.loads((STORE/'b-click'/'atlas.json').read_bytes())
    else:
        graph = analyze(CLICK, revision=REVISION)
    feature = help_feature(graph)
    assert graph['runs'][0]['status'] == 'passed'
    assert not observations(graph, graph['runs'][0], feature['target'])
    if args.fresh:
        graph['label'] = 'B · Click 8.4.2 · 体验自动补选'
        publish('b-first', graph)
        print('首批完成，可打开 /report/b-first/atlas.html 搜索', QUESTION)
        return
    graph['label'] = 'B · Click 8.4.2 · 功能定位与运行记录'
    if not args.evidence:
        if not args.initial:
            print(check_feature(graph, feature['feature_id']))
        publish('b-click', graph)
    if args.initial:
        print('首批完成，可打开 /report/b-click/atlas.html 搜索', QUESTION)
        return
    result['click'] = evidence(graph, feature)
    if args.evidence:
        publish('b-click', graph)
    out = Path('reports')/'phase-b-evidence.json'
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf8')
    print(out, [(r['count'], r['target_events']) for r in result['click']['runs']])


if __name__ == '__main__':
    main()
