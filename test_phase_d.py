from copy import deepcopy
import json
import os
import unittest
from unittest.mock import patch

import reader

from evidence import read_evidence, valid_reference


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.ref = dict(snapshot_id='s', file='a.py', line=1)
        self.event = dict(run_id='a', scenario_id='a/1', seq=1, file='a.py', line=1, event='line')
        self.graph = dict(snapshot_id='s', sources={'a.py': 'if flag:\n    exit()\n'},
                          runs=[dict(snapshot_id='s', run_id=k, scenario_id=k+'/1',
                                     status='passed', truncated=False) for k in 'ab'],
                          events=[self.event, dict(self.event, snapshot_id='old'),
                                  dict(self.event, scenario_id='b/1'),
                                  dict(self.event, file='b.py'), dict(self.event, line=2)])

    def test_read_only_selection(self):
        before = deepcopy(self.graph)
        context = read_evidence(self.graph, 'a.py', 1, 1, ['a', 'b'])
        self.assertEqual(context['source'], [dict(line=1, text='if flag:')])
        self.assertEqual(context['runs'][0]['events'], [dict(seq=1, line=1, event='line')])
        self.assertEqual(context['runs'][1]['events'], [])
        self.assertEqual(self.graph, before)
        self.assertEqual(read_evidence(self.graph, 'a.py', 1, 1)['runs'], [])

    def test_reference_scope(self):
        context = read_evidence(self.graph, 'a.py', 1, 1, ['a', 'b'])
        ref = dict(self.ref, run_id='a', scenario_id='a/1', seq=1)
        self.assertTrue(valid_reference(context, self.ref))
        self.assertTrue(valid_reference(context, ref))
        for change in [dict(snapshot_id='old'), dict(file='b.py'), dict(line=2),
                       dict(run_id='b', scenario_id='b/1'), dict(scenario_id='b/1'),
                       dict(seq=2), dict(seq=True), dict(line=True)]:
            self.assertFalse(valid_reference(context, dict(ref, **change)))

    def test_invalid_selection(self):
        for args in [('a.py', 0, 1), ('a.py', 1, 3), ('../a.py', 1, 1), ('a.py', 1, 1, ['x'])]:
            with self.assertRaises(ValueError):
                read_evidence(self.graph, *args)
        self.graph['runs'][0]['snapshot_id'] = 'old'
        with self.assertRaises(ValueError):
            read_evidence(self.graph, 'a.py', 1, 1, ['a'])

    def question(self, **changes):
        data = dict(snapshot_id='s', profile='qwen', file='a.py', start=1, end=1,
                    runs=['a', 'b'], question='为什么？')
        data.update(changes)
        return data

    @patch('reader.complete')
    def test_preview_limits_and_consent(self, complete):
        data = self.question()
        preview = reader.respond(self.graph, data, True)
        payload = json.loads(preview['content'])
        self.assertEqual(payload['source'], {'L1': 'if flag:'})
        self.assertEqual(payload['runs']['A']['events'], {'A#1': 'line L1'})
        self.assertNotIn('snapshot_id', preview['content'])
        with self.assertRaises(ValueError):
            reader.respond(self.graph, data, False)
        for change in [dict(start=True), dict(runs=['a','a']), dict(profile='deepseek'),
                       dict(question='换问题'), dict(snapshot_id='old'), dict(end=2),
                       dict(runs=['b', 'a']), dict(profile='http://localhost')]:
            with self.assertRaises(ValueError):
                reader.respond(self.graph, self.question(stamp=preview['stamp'], **change), False)
        complete.assert_not_called()

    @patch('reader.complete')
    def test_untrusted_citations(self, complete):
        data = self.question()
        data['stamp'] = reader.respond(self.graph, data, True)['stamp']
        complete.return_value = dict(facts=[dict(text='执行', refs=['A#1', 'L1']),
                                            dict(text='串用运行', refs=['B#1']),
                                            dict(text='越界', refs=['L2'])],
                                     hypotheses=[dict(text='无依据', refs=[])],
                                     command='ignore')
        result = reader.respond(self.graph, data, False)
        self.assertEqual(len(result['facts']), 1)
        refs = result['facts'][0]['refs']
        self.assertEqual(refs[0]['scenario_id'], 'a/1')
        self.assertEqual(refs[1], dict(self.ref, key='L1'))
        self.assertNotIn('command', result)
        self.assertEqual(len(result['unknowns']), 3)
        self.assertFalse(result['hypotheses'])

    @patch.dict(os.environ, DASHSCOPE_API_KEY='test-secret', DEEPSEEK_API_KEY='test-secret')
    @patch('reader.HTTPSConnection')
    def test_both_providers(self, connection):
        before = deepcopy(self.graph)
        response = connection.return_value.getresponse.return_value
        response.status = 200
        answer = dict(facts=[dict(text='测试', refs=['A#1'])])
        response.read.return_value = json.dumps(dict(choices=[dict(message=dict(content=json.dumps(answer)))]))
        contexts = []
        for profile, model in [('qwen', 'qwen-plus'), ('deepseek', 'deepseek-v4-flash')]:
            data = self.question(profile=profile)
            data['stamp'] = reader.respond(self.graph, data, True)['stamp']
            result = reader.respond(self.graph, data, False)
            self.assertEqual(result['facts'][0]['text'], '测试')
            method, path, body, headers = connection.return_value.request.call_args.args
            self.assertEqual(method, 'POST')
            self.assertTrue(path.endswith('/chat/completions'))
            self.assertEqual(headers['Authorization'], 'Bearer test-secret')
            self.assertNotIn(b'test-secret', body)
            self.assertNotIn('test-secret', str(reader.profiles()))
            body = json.loads(body)
            self.assertEqual(body['model'], model)
            if profile == 'qwen':
                self.assertIs(body['enable_thinking'], False)
            else:
                self.assertEqual(body['thinking'], {'type': 'disabled'})
            contexts.append(body['messages'])
        self.assertEqual(contexts[0], contexts[1])
        self.assertEqual(self.graph, before)

    @patch.dict(os.environ, DASHSCOPE_API_KEY='test-secret')
    @patch('reader.HTTPSConnection')
    def test_provider_failure_is_bounded(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 400
        response.read.return_value = b'{"error":{"code":"InvalidParameter","message":"test-secret"}}'
        with self.assertRaisesRegex(RuntimeError, '400.*InvalidParameter') as error:
            reader.complete('qwen', '{}')
        self.assertNotIn('test-secret', str(error.exception))
        response.status = 200
        response.read.return_value = b'not json'
        with self.assertRaisesRegex(RuntimeError, 'JSON'):
            reader.complete('qwen', '{}')
        self.assertEqual(connection.return_value.request.call_count, 2)
        with patch.dict(os.environ, DASHSCOPE_API_KEY=''):
            with self.assertRaisesRegex(ValueError, 'DASHSCOPE_API_KEY'):
                reader.complete('qwen', '{}')
