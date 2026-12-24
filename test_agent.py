"""只用通用快照索引。运行样例只允许读取标签。"""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import reader


class LabelOnly:
    def __init__(self, label):
        self.label = label

    def get(self, field, default=None):
        if field != 'label':
            raise AssertionError('禁止读取样例答案')
        return self.label


def report(name):
    path = Path(__file__).parent / 'reports' / 'web' / name / 'atlas.json'
    if not path.exists():
        raise unittest.SkipTest('本地未提供 ' + name)
    graph = json.loads(path.read_bytes())
    for run in graph['runs']:
        run['example'] = LabelOnly((run.get('example') or {}).get('label'))
    for feature in graph['features']:
        for step in feature['steps']:
            step['explanation'] = '禁止使用的手写讲解'
    return graph


def query(g, **fields):
    data = dict(mode='explain', snapshot_id=g['snapshot_id'], profile='deepseek',
                question='为什么默认运行、显示帮助和关闭自动帮助的结果不同？',
                runs=[r['run_id'] for r in g['runs'][:3]])
    return dict(data, **fields)


class SnapshotTests(unittest.TestCase):
    def test_three_runs_without_answers(self):
        g = report('c-greet')
        preview = reader.respond(g, query(g), True)
        self.assertLessEqual(len(preview['content']), 24000)
        self.assertNotIn('禁止使用的手写讲解', preview['content'])
        for key in ('A#774', 'A#851', 'B#1485', 'C#326', 'C#327', 'C#374'):
            self.assertIn(key, preview['content'])
        self.assertLessEqual(preview['budget']['tool_calls'], 9)

    def test_real_click_repository(self):
        g = report('b-click')
        data = query(g, question='显示帮助时走哪个入口？', runs=[g['runs'][1]['run_id']])
        result = reader.respond(g, data, True)
        for file in ('tests/test_options.py', 'src/click/decorators.py', 'src/click/core.py'):
            self.assertIn(file, result['content'])
        self.assertNotIn('禁止使用的手写讲解', result['content'])
        self.assertIn('A#', result['content'])
