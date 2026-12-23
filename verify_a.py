"""生成 A 阶段可打开的独立验收报告。正常分析不使用这些固定用例。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from atlas import analyze
from runner import replay
from serve import publish
from snapshot import snapshot

SIX = 'https://github.com/benjaminp/six'
APP = 'https://github.com/ActiveState/appdirs'
CASES = [
    ('timeout', '超时', 'import time\ndef test_wait():\n    time.sleep(60)\n'),
    ('missing', '缺少依赖', 'def test_unavailable():\n    assert False\n'),
    ('failure', '断言失败', 'def test_failure():\n    assert 2 + 2 == 5\n'),
    ('caught', '异常由外层捕获', '''def inner():
    raise ValueError()

def test_caught():
    try:
        inner()
    except ValueError:
        return
    assert False
'''),
    ('coroutine', '协程暂停与恢复', '''import asyncio

async def task():
    await asyncio.sleep(0)
    return 12

def test_async():
    assert asyncio.run(task()) == 12
'''),
    ('limit', '事件截断', 'def test_loop():\n    for i in range(5000):\n        pass\n'),
]


def fixture(key, label, source):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        root.chmod(0o755)
        (root/'test_case.py').write_text(source, 'utf8')
        if key == 'missing':
            (root/'requirements.txt').write_text('missing-atlas-package==1\n', 'utf8')
        graph = snapshot(root, 'fixture/' + key)
        graph['sample'] = label
        with patch('runner.TIMEOUT', 5 if key == 'timeout' else 30):
            replay(root, graph)
        return graph


def record(key, graph):
    run, = graph['runs']
    assert run['snapshot_id'] == graph['snapshot_id']
    assert run.get('removed', True)
    for seq, event in enumerate(graph['events'], 1):
        assert event['seq'] == seq and event['run_id'] == run['run_id']
        assert event['scenario_id'] == run['scenario_id']
        assert 1 <= event['line'] <= len(graph['sources'][event['file']].splitlines())
    print(key, run['status'], run['exit_code'], len(graph['events']), run.get('reason', ''), flush=True)
    publish(key, graph)
    return dict(key=key, source=graph['source'], revision=graph['revision'], run=run,
                count=len(graph['events']), unmatched=sum(not e['node'] for e in graph['events']),
                preview=graph['events'][:12])


def main():
    results = []
    for key, label, source in CASES:
        results.append(record(key, fixture(key, label, source)))
    for key, url, sha, target in [
        ('six-old', SIX, '65486e4383f9f411da95937451205d3c7b61b9e1', None),
        ('blocked', SIX, 'c8e394065cd541a16c040515dc0afb85cf22a7c3', None),
        ('appdirs', APP, '8734277956c1df3b85385e6b308e954910533884', ('appdirs.py', 76)),
        ('six', SIX, 'c8e394065cd541a16c040515dc0afb85cf22a7c3', ('six.py', 82)),
    ]:
        graph = analyze(url, revision=sha, static=key == 'blocked')
        if key == 'blocked':
            graph['sample'] = 'benjaminp/six · 隔离停用'
        results.append(record(key, graph))
        if target:
            assert any((e['file'], e['line']) == target and e['node'] for e in graph['events'])
    assert len(set(r['run']['run_id'] for r in results)) == len(results)
    (Path('reports')/'evidence.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), 'utf8')


if __name__ == '__main__':
    main()
