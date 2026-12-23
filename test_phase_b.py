"""B 阶段离线回归。真实 Click 隔离与复用另见 verify_b.py。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import runner
from coverage_check import check_feature, compatible, observations
from selection import candidates
from snapshot import snapshot
from verify_b import BINDINGS, MIXED, sample


def feature(graph, trigger):
    return next(f for f in graph['features'] if f['trigger'] == trigger)


class ReferenceTest(unittest.TestCase):
    def test_mixed_and_partial(self):
        g = sample(MIXED, 'mixed')
        self.assertEqual(len(g['languages']), 6)
        self.assertIn('解析不完整', g['analysis']['broken.py'])
        self.assertIn('broken.py: partial parse', g['warnings'])
        self.assertIn('kept', {n['name'] for n in g['nodes']})
        self.assertEqual(len({s['language'] for s in g['sites'] if s['status']=='resolved'}), 6)
        self.assertEqual(g['overview']['purpose']['line'], 3)
        self.assertTrue(any(e['role']=='main' for e in g['overview']['entries']))
        self.assertTrue(any(e['role']=='说明' for e in feature(g, '--compact')['source_refs']))

    def test_ambiguity_and_aliases(self):
        g = sample(BINDINGS, 'bindings')
        sites = {s['callee']: s for s in g['sites']}
        for callee in ('persist', 'other.save'):
            self.assertEqual(sites[callee]['candidates'], ['helpers.py:1:1'])
            self.assertIn('显式导入', sites[callee]['evidence'])
        for callee in ('callback', 'obj.save'):
            self.assertEqual(sites[callee]['candidates'], [])
        self.assertEqual(set(sites['missing']['candidates']), {'helpers.py:2:1', 'unrelated.py:2:1'})
        self.assertEqual(sites['missing']['status'], 'candidate')
        self.assertEqual({e['site_id'] for e in g['edges']},
                         {sites[c]['site_id'] for c in ('persist','other.save','f')})

    def test_python_relative_and_shadowed(self):
        g = sample({'src/pkg/tools.py': 'def save(): pass',
                    'src/pkg/main.py': '''from .tools import save as s
from . import tools as t
import pkg.tools
def main():
    s()
    t.save()
    pkg.tools.save()
def other(s):
    s()
def indirect():
    s = pick()
    s()
''', 'extra.py': 'def save(): pass'}, 'relative')
        self.assertEqual([e['target'] for e in g['edges']], ['src/pkg/tools.py:1:1']*3)
        self.assertEqual([s['status'] for s in g['sites'] if s['callee']=='s'],
                         ['resolved','unknown','unknown'])

    def test_object_and_indirect(self):
        g = sample({'one.py': '''def save(): pass
def main():
    other.save()
    actions[0]()
    factory()()
class Widget:
    def save(self): pass
    def use(self): self.save()
'''}, 'object')
        self.assertEqual([e['target'] for e in g['edges']], ['one.py:7:5'])
        self.assertTrue(all(not s['candidates'] for s in g['sites'] if s['callee']!='self.save'))

    def test_default_and_utf8_columns(self):
        g = sample({'main.py': '''def default(): return 1
def price(x): return x
def f(x=default()):
    return "价", price(3) + price(3)
'''}, 'columns')
        default, first, second = g['sites']
        self.assertEqual(default['phase'], 'definition')
        self.assertEqual(default['defining'], 'main.py:3:1')
        self.assertIsNone(default['caller_id'])
        self.assertEqual(len(g['edges']), 2)
        self.assertNotEqual(first['site_id'], second['site_id'])
        row = g['sources']['main.py'].splitlines()[3].encode()
        for site in (first,second):
            self.assertEqual(row[site['column']-1:site['end_column']-1], b'price(3)')

    def test_es_module_exports(self):
        g = sample({'lib.ts':'export default function load(){}; export const save = () => 1;',
                    'app.ts':'''import get, {save as put} from "./lib.js";
function main(){ get(); put(); }''',
                    'lib.js':'export function start(){}',
                    'app.js':'import * as api from "./lib.js"; function main(){api.start()}'}, 'es')
        self.assertEqual([e['target'].split(':')[0] for e in g['edges']], ['lib.js','lib.ts','lib.ts'])


class FeatureTest(unittest.TestCase):
    def test_callback_and_role_separation(self):
        g = sample({'main.py': '''from options import install as register
def main():
    register()
''', 'options.py': '''def install():
    """--help only describes its use."""
    def show(value):
        if value:
            print("usage")
            exit()
    opt = "--help"
    configure(opt, callback=show)
''', 'tests/test_use.py': '''def test_help():
    result = invoke("--help")
    assert result == "usage"
'''}, 'route')
        f = feature(g, '--help')
        self.assertIn('显示帮助', f['aliases'])
        self.assertEqual(f['test_ids'], ['tests/test_use.py::test_help'])
        self.assertEqual([(s['role'],s['line']) for s in f['steps']],
                         [('测试输入',2),('入口',3),('参数',7),('回调登记',8),
                          ('关键判断',4),('结果候选',5),('结果候选',6),('断言',3)])
        self.assertEqual(f['target']['file'], 'options.py')
        self.assertTrue(f['gaps'])
        self.assertTrue(any(s['role']=='注释' for s in f['source_refs']))

    def test_do_not_infer_from_an_unrelated_call_or_comment(self):
        g = sample({'tools.py':'def cleanup(): return 0  # --danger',
                    'test_tools.py':'''from tools import cleanup
def test_something():
    cleanup()
    result = unknown("--check")
    assert result == "ok"
'''}, 'gap')
        for key in ('--check', '--danger', 'ok'):
            self.assertIsNone(feature(g,key)['target'])
            self.assertTrue(feature(g,key)['gaps'])

    def test_direct_call_and_alternatives(self):
        g = sample({'tools.py': '''def greet(who):
    if who:
        return who
def first(): print("导出文件")
def second(): print("导出文件")
def fail(): raise ValueError("请求超时")
''', 'examples/use.py': '''from tools import greet
def main(): greet("Alice")
''', 'test_tools.py': '''from tools import greet
def test_greet():
    result = greet("Alice")
    assert result == "Alice"
'''}, 'messages')
        self.assertEqual(feature(g,'Alice')['target']['line'], 3)
        self.assertEqual(feature(g,'greet')['target']['line'], 3)
        self.assertEqual({r['role'] for r in feature(g,'Alice')['source_refs']}, {'示例','测试输入','断言'})
        self.assertEqual(len([f for f in g['features'] if f['trigger']=='导出文件']), 2)
        self.assertEqual(feature(g,'请求超时')['target']['role'], '报错')
        self.assertEqual(len(set(f['feature_id'] for f in g['features'])), len(g['features']))

    def test_sparse_repo(self):
        g = sample({'data.py':'x = 1'}, 'sparse')
        self.assertFalse(g['features'])
        self.assertIsNone(g['overview']['purpose'])
        self.assertEqual(g['sources']['data.py'], 'x = 1')


class CoverageTest(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.write_files(self.root)
        g = self.g = snapshot(self.root, 'https://github.com/example/project', 'b'*40)
        self.f = feature(g, '--compact')
        self.id = self.f['feature_id']
        self.tests = {t['test_id']: t for _, t in candidates(g)}
        self.run = dict(next(iter(self.tests.values())), snapshot_id=g['snapshot_id'], environment_id='image',
                        seconds=runner.TIMEOUT, policy=runner.POLICY, status='passed',
                        run_id='r', scenario_id='r/1', truncated=True)
        self.event = dict(self.f['target'], event='line', seq=10, run_id='r', scenario_id='r/1')
        g.update(runs=[self.run], execution_enabled=True)
        image = patch('runner.image_id', return_value='image')
        image.start()
        self.addCleanup(image.stop)

    @staticmethod
    def write_files(root):
        (root/'tool.py').write_text('def main(arg):\n    if arg == "--compact":\n        return 5\n')
        (root/'test_tool.py').write_text('from tool import main\ndef test_default(): assert True\n'
                                        'def test_compact():\n    result = main("--compact")\n    assert result==5\n')

    def test_observation_scoped_to_version_node_file_and_line(self):
        for changed in [dict(event='call'),dict(file='test_tool.py'),dict(line=2),dict(node=None),
                        dict(run_id='a'),dict(scenario_id='r/2')]:
            self.g['events'] = [dict(self.event, **changed)]
            self.assertFalse(observations(self.g,self.run,self.f['target']))
        self.g['events'] = [self.event]
        self.assertFalse(observations(self.g,dict(self.run,snapshot_id='older'),self.f['target']))
        self.assertEqual(observations(self.g,self.run,self.f['target']), [10])
        self.assertIn('复用', check_feature(self.g,self.id))
        self.assertTrue(self.run['truncated'])

    def test_different_environment_policy_or_test(self):
        for changed in [dict(seconds=1),dict(policy=[]),dict(environment_id='new'),
                        dict(test_id='unexpected'),dict(line=99),dict(snapshot_id='older')]:
            self.assertFalse(compatible(self.g,dict(self.run,**changed),self.tests,'image'))

    def test_definition_only_uses_entry_without_claiming_body_hit(self):
        target = dict(self.f['target'], line=1, role='核对位置')
        self.g['events'] = [dict(self.event, event='call', line=1)]
        self.assertEqual(observations(self.g,self.run,target), [10])
        self.assertFalse(observations(self.g,self.run,self.f['target']))
        self.g['events'][0].update(event='line')
        self.assertFalse(observations(self.g,self.run,target))

    @patch('coverage_check.download')
    def test_budget_and_absent_tests(self, download):
        self.f['test_ids'] = [self.run['test_id']]
        self.assertIn('没有其他', check_feature(self.g,self.id))
        self.run.update(feature_id='used')
        self.assertIn('预算已用完', check_feature(self.g,self.id))
        self.g.update(execution_enabled=False)
        self.assertIn('未开启', check_feature(self.g,self.id))
        with self.assertRaises(ValueError):
            check_feature(self.g, 'foreign-feature')
        download.assert_not_called()

    @patch('runner.execute')
    def test_one_extra_then_reuse(self, execute):
        def fetch(url, revision, root):
            self.assertEqual(revision,self.g['revision'])
            root.mkdir()
            self.write_files(root)

        def run(root, graph, record):
            record.update(environment_id='image', seconds=runner.TIMEOUT, policy=runner.POLICY, status='passed')
            graph['events'].append(dict(self.event, run_id=record['run_id'], scenario_id=record['scenario_id']))

        execute.side_effect = run
        with patch('coverage_check.download', side_effect=fetch) as download:
            self.assertIn('补选 1 例', check_feature(self.g,self.id))
            self.assertIn('复用', check_feature(self.g,self.id))
            self.assertEqual(self.g['runs'][1]['test_id'], 'test_tool.py::test_compact')
            self.assertEqual(len(self.g['runs']), 2)
            download.assert_called_once()
            execute.assert_called_once()

    @patch('runner.execute')
    def test_reject_changed_files_before_supplement(self, execute):
        def fetch(url, revision, root):
            root.mkdir()
            self.write_files(root)
            (root/'tool.py').write_text('pass')
        with patch('coverage_check.download', side_effect=fetch):
            check_feature(self.g,self.id)
        execute.assert_not_called()
        self.assertIn('快照已变化', self.g['runs'][-1]['reason'])
