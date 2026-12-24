"""B 阶段离线回归。真实 Click 隔离与复用另见 verify_b.py。"""
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

import runner
import serve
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
            note = check_feature(self.g,self.id)
            self.assertIn('快照已变化', note)
            self.assertIn('未消耗', note)
        execute.assert_not_called()
        self.assertIn('快照已变化', self.g['runs'][-1]['reason'])

    @patch('runner.execute')
    def test_failed_supplement_can_retry(self, execute):
        def fetch(url, revision, root):
            root.mkdir()
            self.write_files(root)

        execute.side_effect = OSError('offline')
        with patch('coverage_check.download', side_effect=fetch):
            note = check_feature(self.g, self.id)
            self.assertIn('未执行', note)
            self.assertIn('未消耗', note)
            self.assertTrue(self.g['runs'][-1]['reason'])
            execute.side_effect = lambda root, graph, run: run.update(status='failed')
            self.assertIn('补选 1 例', check_feature(self.g, self.id))
            self.assertEqual(len(self.g['runs']), 2)
            self.assertIn('预算已用完', check_feature(self.g, self.id))
            self.assertEqual(execute.call_count, 2)

    @patch('coverage_check.download')
    def test_project_failure_only_blocks_same_project(self, download):
        self.run.update(status='not_run', reason='预置依赖缺失或不兼容 · missing')
        self.assertIn('预置依赖', check_feature(self.g, self.id))
        self.run.update(reason='项目声明不支持 Python 3.12')
        self.assertIn('3.12', check_feature(self.g, self.id))
        download.assert_not_called()
        self.run.update(environment_id='older')
        download.side_effect = OSError('offline')
        with self.assertRaises(OSError):
            check_feature(self.g, self.id)
        download.assert_called_once()

    def test_retry_persisted_when_run_count_stays_constant(self):
        def fetch(url, revision, root):
            root.mkdir()
            self.write_files(root)

        def execute(root, graph, run):
            run.update(status='passed', environment_id='image', policy=runner.POLICY,
                       seconds=runner.TIMEOUT)
            graph['events'].append(dict(self.event, run_id=run['run_id'], scenario_id=run['scenario_id']))

        with TemporaryDirectory() as tmp, patch.object(serve, 'STORE', Path(tmp)), \
                patch('coverage_check.download', side_effect=fetch), \
                patch('runner.execute', side_effect=OSError('offline')) as sandbox, \
                serve.ThreadingHTTPServer(('127.0.0.1', 0), serve.Handler) as server:
            serve.publish('retry', self.g)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def check():
                conn = HTTPConnection(*server.server_address, timeout=5)
                try:
                    conn.request('POST', '/report/retry/check', json.dumps(self.id), {
                        'Host': serve.ADDRESS, 'Origin': 'http://' + serve.ADDRESS,
                        'Content-Type': 'application/json'})
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    data = json.loads(response.read())
                    saved = json.loads((serve.STORE/'retry/atlas.json').read_bytes())
                    self.assertEqual(saved['runs'], data['runs'])
                    self.assertEqual(saved['events'], data['events'])
                    return data['note']
                finally:
                    conn.close()

            try:
                self.assertIn('未消耗', check())
                sandbox.side_effect = execute
                self.assertIn('补选 1 例', check())
                self.assertIn('复用', check())
                self.assertEqual(sandbox.call_count, 2)
            finally:
                server.shutdown()
                thread.join()


class BindingRegressionTest(unittest.TestCase):
    def test_class_body_is_not_module(self):
        g = sample({'app.py': '''from lib import prompt
class Option:
    prompt: str
    from lib import save
    def read(self): return prompt()
def main(): save()
''', 'lib.py': 'def prompt(): pass\ndef save(): pass'}, 'class')
        self.assertEqual([e['target'] for e in g['edges']], ['lib.py:1:1'])

    def test_instance_methods_stay_in_class(self):
        for ext, source in [('js', 'class A { save(){} } function main(){save()}'),
                            ('ts', 'class A { save(){} } function main(){save()}'),
                            ('java', 'class A {void f(){save();}} class B {void save(){}}'),
                            ('cpp', 'class B {void save(){}}; void f(){save();}')]:
            with self.subTest(lang=ext):
                g = sample({'app.'+ext:source}, 'members')
                self.assertTrue(g['sites'])
                self.assertFalse(g['edges'])

    def test_shared_package_and_conflicting_imports(self):
        g = sample({'app.py': '''import pkg.a
import pkg.b
if flag:
    from pkg.a import run
else:
    from pkg.b import run
def main():
    pkg.a.run()
    pkg.b.run()
    run()
''', 'pkg/a.py':'def run(): pass', 'pkg/b.py':'def run(): pass'}, 'pkg')
        self.assertEqual([s['status'] for s in g['sites']], ['resolved','resolved','candidate'])
        self.assertEqual([e['target'] for e in g['edges']], ['pkg/a.py:1:1','pkg/b.py:1:1'])

    def test_package_root(self):
        g = sample({'__init__.py':'def root_fn(): pass',
                    'pkg/app.py':'from .. import root_fn\ndef main(): root_fn()',
                    'index.ts':'export function idx() {}',
                    'sub/app.ts':'import {idx} from ".."; function main(){idx()}'}, 'root')
        self.assertEqual({e['target'].split(':')[0] for e in g['edges']}, {'__init__.py','index.ts'})

    def test_python_binding_patterns(self):
        g = sample({'lib.py':'def run(): pass', 'app.py':'''from lib import run
def loop(items):
    for run in items: run()
def context():
    with manager as run: run()
def handle():
    try: pass
    except Error as run: run()
def unpack():
    a, [b, *run] = values
    run()
def main(): run()
'''}, 'patterns')
        self.assertEqual([s['status'] for s in g['sites']], ['unknown']*4 + ['resolved'])

    def test_script_binding_patterns(self):
        for ext in ('js','ts'):
            with self.subTest(ext=ext):
                g = sample({'lib.'+ext:'export function cb(){}', 'app.'+ext:'''import {cb} from "./lib";
const arrow = cb => cb();
function param({cb}){ cb(); }
function nested({x:[cb]}){ cb(); }
function object(obj){ const {cb} = obj; cb(); }
function array(obj){ let [x, cb] = obj; cb(); }
function loop(items){ for(const cb of items) cb(); cb(); }
function error(){ try{} catch(cb){ cb(); } cb(); }
function alias({cb:other}){ cb(); }
function scope(obj){ { const {cb}=obj; cb(); } cb(); }
'''}, 'patterns')
                self.assertEqual([s['status'] for s in g['sites']],
                                 ['unknown']*6 + ['resolved','unknown','resolved','resolved','unknown','resolved'])


class IndexRegressionTest(unittest.TestCase):
    def test_comment_ranges_and_braces(self):
        for ext in ('java','cpp','c','js','ts'):
            with self.subTest(ext=ext):
                decl = 'function main(args)' if ext in ('js','ts') else 'int main(int args)'
                code = decl + ''' {
    // --danger
    /* --secret
    */ /* 中文 */ if (has("--fast")) /* --ignored */
    {
        return 42;
    }
}'''
                if ext == 'java':
                    code = 'class App {\n'+code+'\n}'
                g = sample({'app.'+ext:code}, 'comments')
                for term in ('--danger','--secret','--ignored'):
                    self.assertIsNone(feature(g,term)['target'])
                target = feature(g,'--fast')['target']
                self.assertEqual(code.splitlines()[target['line']-1].strip(), 'return 42;')

    def test_flag_precedes_output_keywords(self):
        g = sample({'app.py':'''def register_options():
    def show_help(value):
        if value:
            exit()
    register("--help", help="Show this message", callback=show_help)
def main(args, log, exit):
    if "--debug" in args and log:
        return 42
    if "--stop" in args and exit:
        return 0
    if "--short" in args: return 2
'''}, 'options')
        self.assertIn('回调登记', [r['role'] for r in feature(g,'--help')['steps']])
        for term, expected in [('--help',4),('--debug',8),('--stop',10),('--short',11)]:
            f = feature(g, term)
            self.assertEqual([s['line'] for s in f['steps'] if s['role']=='结果候选'], [expected])

    def test_unittest_role_and_addressable_tests(self):
        g = sample({'testapi.py':'''import unittest
class TestApp(unittest.TestCase):
    def test_flag(self):
        result = invoke("--flag")
        self.assertTrue(result)
'''}, 'tests')
        f = feature(g, '--flag')
        self.assertEqual(f['test_ids'], ['testapi.py::TestApp::test_flag'])
        self.assertIsNone(f['target'])

    def test_module_callback_does_not_leak_to_other_flags(self):
        g = sample({'app.py':'''def show_help(value):
    if value:
        exit()
register("--help", help="Show this message", callback=show_help)
register("--other")
'''}, 'module')
        self.assertEqual(feature(g, '--help')['target']['line'], 3)
        self.assertIsNone(feature(g, '--other')['target'])

    def test_no_earlier_or_duplicate_assertion(self):
        g = sample({'test_use.py':'''def test_flags():
    assert call("--early")
    result = call("--later")
    assert result
'''}, 'assertions')
        self.assertEqual([r['line'] for r in feature(g,'--early')['steps']], [2])
        self.assertEqual([r['line'] for r in feature(g,'--later')['steps']], [3,4])
