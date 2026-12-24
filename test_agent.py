"""只用通用快照索引。运行样例只允许读取标签。"""
import json
from pathlib import Path
import unittest
from copy import copy
from http.client import HTTPConnection
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

import reader
import serve


class LabelOnly:
    def __init__(self, label):
        self.label = label

    def get(self, field, default=None):
        if field != 'label':
            raise AssertionError('禁止读取样例答案')
        return self.label


class IndexedStep(dict):
    def __getitem__(self, key):
        if key == 'explanation':
            raise AssertionError('不允许使用预写讲解')
        return super().__getitem__(key)

    def get(self, key, default=None):
        return self[key] if key in self else default


def report(name):
    path = Path(__file__).parent / 'reports' / 'web' / name / 'atlas.json'
    if not path.exists():
        raise unittest.SkipTest('本地未提供 ' + name)
    graph = json.loads(path.read_bytes())
    for run in graph['runs']:
        run['example'] = LabelOnly((run.get('example') or {}).get('label'))
    for feature in graph.get('features', []):
        feature['steps'] = [IndexedStep(step, explanation='禁止使用的手写讲解') for step in feature['steps']]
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

    def test_supplement_maps_new_events_and_unique_lines(self):
        g = report('c-greet')
        data = query(g, runs=[r['run_id'] for r in g['runs'][:2]])
        for req in [dict(kind='definition', symbol='Context.exit'),
                    dict(kind='source', file='src/click/core.py', start=815, end=823)]:
            plan = reader.agent_plan(g, data)
            self.assertNotIn('B#1486', plan.refs)
            self.assertTrue(plan.supplement([req]))
            for seq in [1486, 1487, 1496, 1500, 1501]:
                self.assertIn('B#'+str(seq), plan.payload['runs']['B']['events'])
        plan = reader.agent_plan(g, query(g, mode='compare', runs=[]))
        self.assertTrue(plan.source_key('src/click/core.py', 1266))
        self.assertEqual(plan.definition('echo')['qualname'], 'echo')
        self.assertEqual(plan.definition('click.core.Command.make_context')['id'], 'src/click/core.py:1266:5')
        self.assertIsNone(plan.definition('wrong.module.Command.make_context'))
        self.assertTrue(plan.supplement([dict(kind='source', file='src/click/decorators.py', start=551, end=575)]))
        keys = [(v['file'], v['line']) for k,v in plan.refs.items() if k.startswith('S')]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(plan.source_key('src/click/decorators.py', 562), 'S1:L562')

    def test_limit_loop(self):
        g = report('limit')
        plan = reader.agent_plan(g, query(g))
        keys = list(plan.payload['runs']['A']['events'])
        self.assertEqual(len(keys), 100)
        self.assertEqual(keys[49:51], ['A#50','A#2951'])
        self.assertEqual(keys[-1], 'A#3000')

    def test_click_selection_and_tail(self):
        g = report('b-click')
        for a, b in [(17,21),(19,21),(488,490)]:
            data = query(g, question='为什么加上 --help 会提前退出？', runs=[g['runs'][1]['run_id']],
                         selection=dict(file='src/click/_compat.py', start=a, end=b))
            plan = reader.agent_plan(g, data)
            if a == 488:
                self.assertIn('A#2544', plan.refs)
                self.assertIn('A#2704', plan.refs)
            else:
                self.assertTrue(any(s['callee']=='get_best_encoding' for s in plan.payload['sites'].values()))

    def test_appdirs_runtime_fallback(self):
        g = report('3935160d0aea4a208192e88754ccd634')
        plan = reader.agent_plan(g, query(g, question='用户缓存目录是怎么计算的？'))
        self.assertEqual(plan.definition('user_cache_dir')['qualname'], 'user_cache_dir')
        self.assertTrue(plan.source_key('appdirs.py', 264))

    def test_subcast_trigger_diversity(self):
        g = report('3ce5be1e79ca4f9d8ceef3b92462cc81')
        plan = reader.agent_plan(g, query(g, question='字幕怎么送去翻译？'))
        self.assertEqual({c['trigger'] for c in plan.payload['candidates'].values()}, {'字幕','翻译'})
        self.assertIn('SelectionTools.tsx', plan.text())


    def test_replay_online_evidence(self):
        from hashlib import sha256
        g = report('c-greet')
        path = Path(__file__).parent/'docs'/'phase-d-evidence.json'
        archive = json.loads(path.read_bytes())['round2']
        ids = [r['run_id'] for r in archive['cases']['explain']['runs']]
        if ids != [r['run_id'] for r in g['runs']]:
            self.skipTest('本机报告已重新采集，运行编号与存档不同')
        for mode, case in archive['cases'].items():
            for model in case['models'].values():
                data = query(g, mode=mode, question=case['input']['question'],
                             runs=[r['run_id'] for r in case['runs']])
                plan = reader.agent_plan(g, data)
                for trial in [model] + ([model['supplement']] if 'supplement' in model else []):
                    if trial is not model:
                        plan.supplement(model['calls'][0]['output']['requests'])
                    expected = case if trial is model else trial
                    # 新版会附加定义并去重。按文件和行号还原旧键，只允许当时发出的证据。
                    archived = expected['input']
                    original = json.dumps(archived, ensure_ascii=False, separators=(',', ':'))
                    self.assertEqual(sha256(original.encode()).hexdigest(), expected['input_sha256'])
                    replay = copy(plan)
                    replay.payload = archived
                    replay.refs = {k: v for k, v in plan.refs.items() if not k.startswith('S')}
                    for key in ('runs', 'sites', 'candidates', 'question', 'mode'):
                        self.assertEqual(plan.payload[key], archived[key])
                    if mode == 'explain':
                        self.assertEqual(plan.text(), original)
                    for part in archived['sources'].values():
                        for old_key, text in part['lines'].items():
                            line = int(old_key.split(':L')[1])
                            key = plan.source_key(part['file'], line)
                            self.assertIn(key, plan.refs)
                            self.assertEqual(plan.payload['sources'][key.split(':')[0]]['lines'][key], text)
                            replay.refs[old_key] = plan.refs[key]
                    for call in trial['calls']:
                        if 'output' in call:
                            result, gaps = reader.checked_items(replay, call['output'])
                            self.assertFalse(gaps)
                            items = result.get('steps') or result['candidates']
                            self.assertEqual(sum(len(item['refs']) for item in items), call['valid_refs'])



def small_graph():
    graph = dict(snapshot_id='v', nodes=[], sources={}, features=[], sites=[], edges=[], runs=[], events=[])
    for i, name in enumerate(('save', 'export', 'cancel', 'close', 'read', 'check', 'outside')):
        file = name+'.py'
        graph['sources'][file] = f'def {name}():\n    return {i}\n'
        node = dict(id=name, name=name, qualname=name, file=file, line=1, end=2)
        graph['nodes'].append(node)
        if i < 3:
            graph['features'].append(dict(snapshot_id='v', feature_id=name, trigger=name,
                target=dict(file=file, line=1, node=name), aliases=[], source_refs=[node]))
    graph['overview'] = dict(entries=graph['nodes'][3:5], purpose=dict(file='save.py', line=1))
    return graph


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.g = small_graph()
        self.data = query(self.g, question='save')
        self.complete = self.enterContext(patch('reader.complete'))
        self.enterContext(patch.dict(reader.PENDING, clear=True))
        self.good = dict(steps=[dict(kind='fact', text='test', refs=['S1:L1'])], unknowns=[])

    def start(self, **fields):
        data = dict(self.data, **fields)
        preview = reader.respond(self.g, data, True)
        return dict(data, stamp=preview['stamp'])

    def ask(self, data):
        return reader.respond(self.g, data, False)

    def test_three_missed_requests_keep_paid_answer(self):
        invalid = [dict(kind='definition', symbol='missing'+str(i)) for i in range(3)]
        self.complete.return_value = dict(steps=self.good['steps']+[dict(text='越界', refs=['S1:L900'])],
                                          requests=invalid)
        result = self.ask(self.start())
        self.assertEqual(result['steps'][0]['text'], 'test')
        self.assertTrue(any('上限' in item for item in result['unknowns']))
        self.assertEqual(self.complete.call_count, 1)

    def test_compare_filters_unfunded_candidates(self):
        for name in ('close','read'):
            self.g['features'].append(dict(snapshot_id='v', feature_id=name, trigger=name,
                target=dict(file=name+'.py', line=1, node=name)))
        data = dict(self.data, mode='compare', feature_ids=[f['feature_id'] for f in self.g['features']],
                    selection=dict(file='outside.py', start=1, end=1))
        preview = reader.respond(self.g, data, True)
        pool = json.loads(preview['content'])['candidates']
        self.assertEqual(len(pool), 4)
        self.assertTrue(all(c['refs'] for c in pool.values()))
        self.assertTrue(any('F5' in w for w in preview['warnings']))
        self.complete.return_value = dict(candidates=[dict(id=k, text=k, refs=c['refs']) for k,c in pool.items()])
        result = self.ask(dict(data, stamp=preview['stamp']))
        self.assertEqual(len(result['candidates']), 4)
        self.assertEqual(self.complete.call_count, 1)

    def test_selection_retries_invalid_structure_once(self):
        args = dict(mode='selection', file='save.py', start=1, end=2)
        for malformed in ([1,2,3], {}):
            self.complete.reset_mock()
            self.complete.side_effect = [malformed, dict(unknowns=['缺条件'])]
            self.assertEqual(self.ask(self.start(**args))['unknowns'], ['缺条件'])
            self.assertEqual(self.complete.call_count, 2)
        self.complete.side_effect = [{},{}]
        with self.assertRaises(reader.FormatError):
            self.ask(self.start(**args))

    def test_http_consent_flow(self):
        with TemporaryDirectory() as tmp, patch.object(serve, 'STORE', Path(tmp)), \
                serve.ThreadingHTTPServer(('127.0.0.1', 0), serve.Handler) as server:
            folder = Path(tmp)/'demo'
            folder.mkdir()
            (folder/'atlas.json').write_text(json.dumps(self.g), 'utf8')
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def post(route, status=200, **extra):
                conn = HTTPConnection(*server.server_address, timeout=5)
                try:
                    headers = {'Host': serve.ADDRESS, 'Origin': 'http://'+serve.ADDRESS,
                               'Content-Type': 'application/json'}
                    conn.request('POST', '/report/demo/'+route, json.dumps(dict(self.data, **extra)), headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, status)
                    return json.loads(response.read())
                finally:
                    conn.close()

            try:
                self.complete.side_effect = [dict(requests=[dict(kind='definition',symbol='check')]), self.good]
                with serve.ASKING:
                    first = post('preview')['stamp']
                    post('ask', 409, stamp=first)
                self.complete.assert_not_called()
                extra = post('ask', stamp=first)
                self.assertEqual(extra['status'], 'needs_confirmation')
                self.assertIn('check.py', extra['content'])
                post('ask', 400, stamp=first)
                self.assertEqual(self.complete.call_count, 1)
                self.assertEqual(post('ask', stamp=extra['stamp'])['status'], 'complete')
                post('ask', 400, stamp=extra['stamp'])
                self.assertEqual(self.complete.call_count, 2)
            finally:
                server.shutdown()
                thread.join()


    def test_fallback_node_keeps_incoming_path(self):
        self.g['overview'] = {}
        self.g['features'] = []
        self.g['sites'] = [dict(site_id='id', caller_id='save', file='save.py', line=2,
                               callee='outside', status='resolved', candidates=['outside'], evidence='local')]
        self.g['edges'] = [dict(source='save', target='outside', site_id='id')]
        p = reader.agent_plan(self.g, dict(self.data, question='没有触发词'))
        self.assertIn('save.py', p.text())
        self.assertIsNotNone(p.source_key('outside.py', 1))
        self.assertEqual(p.payload['sites']['C1']['targets'], ['outside'])

    def test_event_sampling_at_character_cap(self):
        self.g['runs'] = [dict(snapshot_id='v', run_id='r', scenario_id='x', status='passed')]
        self.g['events'] = [dict(run_id='r', scenario_id='x', file='save.py', line=2,
                                 seq=i, event='line', qualname='x'*500) for i in range(100)]
        plan = reader.agent_plan(self.g, dict(self.data, runs=['r']))
        self.assertLess(len(plan.payload['runs']['A']['events']), 100)
        self.assertIn('A#0', plan.refs)
        self.assertIn('A#99', plan.refs)
        self.assertLessEqual(len(plan.text()), 21500)


    def test_zero_and_one_hit(self):
        for q in ['save', '按下按钮后窗口消失']:
            p = reader.agent_plan(self.g, dict(self.data, mode='compare', question=q))
            self.assertGreaterEqual(len(p.payload['candidates']), 2)
            self.assertTrue(any('备选' in c['basis'] for c in p.payload['candidates'].values()))
            self.assertTrue(any('项目入口' in c['basis'] for c in p.payload['candidates'].values()))
        self.complete.assert_not_called()

    def test_compare_minimal_output(self):
        data = self.start(mode='compare', feature_ids=['save','export'])
        self.complete.return_value = dict(candidates=[
            dict(id='F1', recommended=True, text='保存', refs=['S1:L1']),
            dict(id='F2', text='导出', refs=['S2:L1'])])
        result = self.ask(data)
        self.assertEqual(len(result['candidates']), 2)
        self.assertNotIn('steps', result)
        self.assertNotIn('facts', result)
        self.assertTrue(result['candidates'][0]['recommended'])

    def test_dense_valid_citations_not_dropped(self):
        self.g['runs'] = [dict(snapshot_id='v', run_id='r', scenario_id='x', status='passed')]
        self.g['events'] = [dict(run_id='r', scenario_id='x', file='save.py', line=1,
                                 seq=i, event='line') for i in range(1, 26)]
        refs = ['S1:L1'] + [f'A#{i}' for i in range(1, 25)]
        self.complete.return_value = dict(steps=[dict(kind='fact', text='多事件汇总', refs=refs)], unknowns=[])
        result = self.ask(self.start(runs=['r']))
        self.assertEqual(len(result['steps']), 1)
        self.assertEqual(len(result['steps'][0]['refs']), 25)
        self.assertFalse(result['unknowns'])
        self.assertEqual(self.complete.call_count, 1)

    def test_limits_and_isolation(self):
        for fields in [dict(feature_ids=['foreign']), dict(runs=['a']*4), dict(mode='command'),
                       dict(selection=dict(file='../save.py', start=1, end=2)), dict(snapshot_id='old')]:
            with self.assertRaises(ValueError):
                self.start(**fields)
        with self.assertRaises(ValueError):
            self.ask(dict(self.start(), question='other'))
        self.complete.assert_not_called()

    def test_expiry_and_capacity(self):
        with patch('reader.monotonic', return_value=0):
            first = self.start()
            for _ in range(reader.CAPACITY):
                current = self.start()
            self.assertEqual(len(reader.PENDING), reader.CAPACITY)
            with self.assertRaises(ValueError):
                self.ask(first)
        with patch('reader.monotonic', return_value=reader.TTL+1):
            with self.assertRaises(ValueError):
                self.ask(current)
            self.assertFalse(reader.PENDING)

    def test_whitelist_and_double_consent(self):
        requests = [dict(kind='source', file='outside.py', start=1, end=1),
                    dict(kind='definition', symbol='check'), dict(kind='exec', command='ignore'),
                    dict(kind='definition', symbol='read')]
        self.complete.side_effect = [dict(self.good, requests=requests), self.good]
        data = self.start()
        pending = self.ask(data)
        self.assertEqual(pending['status'], 'needs_confirmation')
        self.assertIn('outside.py', pending['content'])
        self.assertIn('check.py', pending['content'])
        self.assertNotIn('read.py', pending['content'])
        self.assertNotIn('outside.py', self.complete.call_args.args[1])
        self.assertEqual(self.complete.call_count, 1)
        with self.assertRaises(ValueError):
            self.ask(data)
        confirmed = dict(data, stamp=pending['stamp'])
        result = self.ask(confirmed)
        self.assertEqual(result['diagnostics']['model_calls'], 2)
        self.assertEqual(self.complete.call_args.args[1], pending['content'])
        with self.assertRaises(ValueError):
            self.ask(confirmed)

    def test_no_extra_access(self):
        self.complete.return_value = dict(self.good, requests=[
            dict(kind='source', file='../outside.py', start=1, end=1),
            dict(kind='event', run='D', seq=1), dict(kind='definition', symbol='check', command='x')])
        result = self.ask(self.start())
        self.assertEqual(result['status'], 'complete')
        self.assertTrue(result['unknowns'])
        self.assertEqual(self.complete.call_count, 1)

    def test_event_request_bound_to_scene(self):
        r = dict(snapshot_id='v', run_id='r', scenario_id='x', status='passed')
        self.g['runs'] = [r]
        e = dict(run_id='r', scenario_id='x', file='outside.py', line=2, seq=1, event='line')
        self.g['events'] = [e, dict(e, scenario_id='wrong', seq=2)]
        self.complete.return_value = dict(requests=[dict(kind='event', run='A', seq=i) for i in (1,2)])
        result = self.ask(self.start(runs=['r']))
        self.assertIn('A#1', result['content'])
        self.assertNotIn('A#2', result['content'])
        self.assertLessEqual(result['budget']['tool_calls'], 12)

    def test_shared_retry_budget(self):
        bad = dict(steps=[dict(text='不存在', refs=['S1:L500'])])
        self.complete.side_effect = [reader.FormatError('JSON'), bad, bad]
        result = self.ask(self.start())
        self.assertEqual(result['diagnostics'], dict(model_calls=3, supplement_count=1, format_retry_count=1))
        self.assertFalse(result['steps'])
        self.assertTrue(result['unknowns'])
        self.assertEqual(self.complete.call_count, 3)

    def test_two_format_errors_stop(self):
        self.complete.side_effect = reader.FormatError('JSON')
        with self.assertRaises(reader.FormatError):
            self.ask(self.start())
        self.assertEqual(self.complete.call_count, 2)

    def test_symbol_and_caller(self):
        self.g['sites'] = [dict(site_id='call', file='outside.py', line=1, caller_id='outside',
                               callee='check', candidates=['check'], status='resolved', evidence='import')]
        self.g['edges'] = [dict(source='outside', target='check', site_id='call')]
        p = reader.agent_plan(self.g, dict(self.data, question='check 的引用'))
        self.assertEqual(p.payload['candidates']['F1']['trigger'], 'check')
        self.assertEqual(p.refs['C1']['file'], 'outside.py')
        self.assertEqual(p.refs['C1']['site_id'], 'call')
        self.assertIn('check.py', p.text())

    def test_recheck_after_supplement_cannot_loop(self):
        request = dict(kind='definition', symbol='check')
        self.complete.side_effect = [dict(self.good, requests=[request]), reader.FormatError('JSON'),
                                     dict(self.good, requests=[request])]
        first = self.ask(self.start())
        final = self.ask(dict(self.data, stamp=first['stamp']))
        self.assertEqual(final['diagnostics'], dict(model_calls=3, supplement_count=1, format_retry_count=1))
        self.assertEqual(final['status'], 'complete')
        self.assertTrue(final['unknowns'])

    def test_changed_supplement_invalidates_consent(self):
        self.complete.return_value = dict(self.good, requests=[dict(kind='definition', symbol='check')])
        first = self.ask(self.start())
        self.g['sources']['check.py'] = 'changed\nsecret\n'
        with self.assertRaises(ValueError):
            self.ask(dict(self.data, stamp=first['stamp']))
        self.assertEqual(self.complete.call_count, 1)
    def test_failing_service_never_retries(self):
        self.complete.side_effect = RuntimeError('offline')
        with self.assertRaisesRegex(RuntimeError, 'offline'):
            self.ask(self.start())
        self.assertEqual(self.complete.call_count, 1)
