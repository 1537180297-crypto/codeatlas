"""在三个独立的 runsc 沙箱中核对 Click 帮助分支，生成可离线回放的受控样例。"""
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from runner import run_test
from selection import candidates
from serve import publish
from snapshot import download, snapshot
from verify_b import CLICK, REVISION, CORE, DECORATORS

TEST = 'test_codeatlas_greet.py'
PARSER = 'src/click/parser.py'
CASES = [
    ('default', 'greet', [], True, 'OK\n', 0, 1),
    ('help', 'greet --help', ['--help'], True,
     'Usage: greet [OPTIONS]\n\nOptions:\n  --help  Show this message and exit.\n', 0, 0),
    ('disabled', '关闭自动帮助 · greet --help', ['--help'], False,
     "Usage: greet [OPTIONS]\n\nError: No such option '--help'.\n", 2, 0),
]


def fixture():
    # 只为固定样例核对完整输出与业务计数，不开放任意仓库的日志或变量采集。
    source = 'import click\nfrom click.testing import CliRunner\n'
    for key, _, args, enabled, output, code, count in CASES:
        source += f'''

def test_{key}():
    calls = []

    @click.command(add_help_option={enabled})
    def greet():
        calls.append(1)
        click.echo("OK")

    result = CliRunner().invoke(greet, {args!r})
    assert result.exit_code == {code}
    assert len(calls) == {count}
    assert result.output == {output!r}
'''
    return source


def describe(graph, run, case, feature):
    key, label, args, enabled, output, code, count = case
    events = [e for e in graph['events'] if e['run_id'] == run['run_id']]
    assert run['status'] == 'passed' and run['exit_code'] == 0 and not run['truncated'], run
    assert run['removed'] and events and run['snapshot_id'] == graph['snapshot_id']
    assert all(e['scenario_id'] == run['scenario_id'] and e['seq'] == i
               for i, e in enumerate(events, 1))
    callback = [e for e in events if e['file'] == DECORATORS and e['event'] == 'line'
                and e['line'] in (562, 563, 564)]
    assert [e['line'] for e in callback] == {'default': [562], 'help': [562, 563, 564],
                                             'disabled': []}[key]
    assert len({e['frame_id'] for e in callback}) == int(enabled)
    assert sum(e['file'] == TEST and e['event'] == 'call' and e['qualname'].endswith('.greet')
               for e in events) == count
    start = run['line']
    # 这些解释只用于固定样例。每一步都要求同一运行中存在唯一绑定的行事件。
    route = [('测试输入', TEST, start + 8, 'CliRunner 把参数交给 greet。'),
             ('入口', CORE, 1489, '创建命令上下文，业务函数还要等待参数解析。'),
             ('参数解析', CORE, 1300, '解析输入，检查可用选项。')]
    if enabled:
        route += [('回调登记', DECORATORS, 573, '把 show_help 登记为帮助选项的回调。'),
                  ('关键判断', DECORATORS, 562, '没有传入帮助开关，条件为假。' if count
                   else '传入帮助开关且没有启用宽容解析，条件成立。')]
        if count:
            route.append(('业务输出', TEST, start + 6, '参数解析完成，进入 greet 并输出 OK。'))
        else:
            route += [('帮助输出', DECORATORS, 563, '读取帮助文本并输出。'),
                      ('提前退出', DECORATORS, 564, '调用 ctx.exit() 结束命令，退出码为 0。')]
    else:
        route += [('关键判断', CORE, 1161, '命令设置了 add_help_option=False。'),
                  ('关闭帮助', CORE, 1162, '不创建自动帮助选项。'),
                  ('参数错误', PARSER, 367, '解析器拒绝未登记的 --help，命令以 2 退出。')]
    steps = []
    for role, file, line, explanation in route:
        e = next(e for e in events if e['file'] == file and e['line'] == line
                 and e['event'] == 'line' and e['node'])
        steps.append(dict(role=role, file=file, line=line, node=e['node'], seq=e['seq'],
                          explanation=explanation))
    assert [s['seq'] for s in steps] == sorted(s['seq'] for s in steps)
    assert all(any(e['file'] == TEST and e['line'] == start + offset and e['event'] == 'line'
                   for e in events) for offset in (9, 10, 11))
    reasons = Counter(e['reason'] for e in events if not e['node'])
    return dict(label=label, args=args, add_help_option=enabled, output=output,
                command_exit=code, business_calls=count, feature_id=feature['feature_id'],
                steps=steps, total=len(events), matched=len(events)-sum(reasons.values()),
                unmatched=dict(reasons))


def main():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)/'click'
        sha, skipped = download(CLICK, REVISION, root)
        path = root/TEST
        with path.open('x', encoding='utf8', newline='\n') as f:
            f.write(fixture())
        path.chmod(0o644)
        # 新增测试改变了文件清单，按本地内容分配独立快照，不能冒充原仓库记录。
        graph = snapshot(root, 'fixture/click-greet', skipped=skipped)
        graph.update(sample='Click 8.4.2 · greet 三种输入', upstream=dict(source=CLICK, revision=sha),
                     execution_enabled=False)
        feature = next(f for f in graph['features'] if f['trigger'] == '--help'
                       and f['target'] and f['target']['file'] == DECORATORS and f['target']['line'] == 564)
        tests = {t['test_id']: t for _, t in candidates(graph)}
        for case in CASES:
            run_test(root, graph, tests[TEST+'::test_'+case[0]])
            run = graph['runs'][-1]
            print(case[0], run['status'], run.get('reason', ''), flush=True)
            run['example'] = describe(graph, run, case, feature)
            print(run['example']['total'], run['example']['matched'], flush=True)
    publish('c-greet', graph)
    evidence = {k: graph[k] for k in ('upstream', 'snapshot_id', 'runs')}
    Path('reports/phase-c-evidence.json').write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2)+'\n', 'utf8')


if __name__ == '__main__':
    main()
