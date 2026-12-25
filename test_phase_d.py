from copy import deepcopy
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import json
import os
import unittest
from unittest.mock import Mock, patch

import reader
import serve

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
        data = dict(snapshot_id='s', profile='openkodo', file='a.py', start=1, end=1,
                    runs=['a', 'b'], question='为什么？')
        data.update(changes)
        return data

    def test_context_and_sampling(self):
        with self.assertRaises(ValueError):
            read_evidence(self.graph, 'a.py', True, True)
        self.graph['runs'][0].update(example=None, exit_code=0)
        self.graph['runs'][1].update(status='not_run', reason='未发现同步测试')
        self.graph['events'] = [dict(self.event, seq=i, frame_id=4, parent_frame_id=2,
                                     qualname='outer.inner') for i in range(1, 1501)]
        ctx, refs, content, _ = reader.prepare(self.graph, self.question())
        runs = json.loads(content)['runs']
        self.assertEqual(runs['A']['total_events'], 1500)
        self.assertTrue(runs['A']['events_truncated'])
        self.assertEqual(len(runs['A']['events']), 100)
        self.assertIn('outer.inner frame=4 parent=2', runs['A']['events']['A#1'])
        self.assertIn('A#1500', refs)
        self.assertNotIn('A#751', refs)
        self.assertEqual(runs['A']['exit_code'], 0)
        self.assertEqual(runs['B']['reason'], '未发现同步测试')
        result = reader.verify_answer({'facts': [dict(text='省略事件', refs=['A#751'])]}, ctx, refs)
        self.assertFalse(result['facts'])

    def test_partial_answer(self):
        ctx, refs, _, _ = reader.prepare(self.graph, self.question())
        item = dict(text='已知', refs=['L1'])
        result = reader.verify_answer(dict(facts=[item]*13, hypotheses=None,
            unknowns=[' ', {'text': '缺变量'}, None]), ctx, refs)
        self.assertEqual(len(result['facts']), 12)
        self.assertEqual(len(result['unknowns']), 2)
        self.assertIn('缺变量', result['unknowns'])
        self.assertIn('事实超过 12 条', result['unknowns'][0])
        self.assertNotIn('facts', result['unknowns'][0])

    @patch('reader.HTTPSConnection')
    def test_key_and_fenced_json(self, connection):
        for key in ('   ', 'sk-中文', 'sk-\nx', 'a b'):
            with patch.dict(os.environ, DEEPSEEK_API_KEY=key):
                self.assertFalse(reader.profiles()[0]['configured'])
                with self.assertRaisesRegex(ValueError, 'DEEPSEEK_API_KEY'):
                    reader.complete('deepseek', '{}')
        connection.assert_not_called()
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({'choices': [{'message': {'content': '```json\n{}\n```'}}]})
        with patch.dict(os.environ, DEEPSEEK_API_KEY='  test-key\n'):
            self.assertEqual(reader.complete('deepseek', '{}'), {})
        self.assertEqual(connection.return_value.request.call_args.args[3]['Authorization'], 'Bearer test-key')

    @patch('builtins.print')
    def test_diagnostic_codes(self, log):
        for body, code in [({'error': {'code': 'bad-request'}}, 'bad-request'),
                           ({'error': {'code': None, 'type': 'invalid_request_error'}}, 'invalid_request_error'),
                           ({'code': 'InvalidParameter'}, 'InvalidParameter')]:
            response = Mock(status=400, headers={})
            response.read.return_value = json.dumps(dict(body, message='private', request_id='req-1'))
            self.assertIn(code, str(reader.service_error(response)))
            self.assertIn('req-1', log.call_args.args)
            self.assertNotIn('private', str(log.call_args))
        no_headers = Mock(status=400, headers=None)
        no_headers.read.return_value = b'{"error":{"code":"bad"}}'
        self.assertIn('bad', str(reader.service_error(no_headers)))

    @patch('reader.complete')
    def test_http_routes(self, complete):
        with TemporaryDirectory() as tmp, patch.object(serve, 'STORE', Path(tmp)), \
                serve.ThreadingHTTPServer(('127.0.0.1', 0), serve.Handler) as server:
            folder = Path(tmp)/'demo'
            folder.mkdir()
            (folder/'atlas.json').write_text(json.dumps(self.graph), 'utf8')
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            def request(path, status, data=None, **headers):
                conn = HTTPConnection(*server.server_address, timeout=5)
                try:
                    defaults = {'Host': serve.ADDRESS, 'Origin': 'http://'+serve.ADDRESS,
                                'Content-Type': 'application/json; charset=utf-8'}
                    conn.request('GET' if data is None else 'POST', path,
                                 None if data is None else json.dumps(data), defaults | headers)
                    res = conn.getresponse()
                    self.assertEqual(res.status, status)
                    body = res.read()
                    if status != 403:
                        return json.loads(body)
                finally:
                    conn.close()
            try:
                self.assertEqual(request('/models', 200), reader.profiles())
                request('/models', 403, Host='wrong')
                data = self.question()
                preview, ask = '/report/demo/preview', '/report/demo/ask'
                for bad in [{'Host': 'wrong'}, {'Origin': 'wrong'}, {'Content-Type': 'text/plain'}]:
                    request(ask, 403, data, **bad)
                request(preview, 400, 'x'*16384)
                request(ask, 400, data)
                with serve.ASKING:
                    request(ask, 409, data)
                    self.assertIn('stamp', request(preview, 200, data))
                data['stamp'] = request(preview, 200, data)['stamp']
                complete.assert_not_called()
                complete.return_value = {'unknowns': ['缺条件']}
                self.assertEqual(request(ask, 200, data)['unknowns'], ['缺条件'])
                complete.side_effect = RuntimeError('离线')
                self.assertEqual(request(ask, 502, data)['error'], '离线')
            finally:
                server.shutdown()
                thread.join()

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

    @patch.dict(os.environ, OPENKODO_API_KEY='test-secret', DEEPSEEK_API_KEY='test-secret')
    @patch('reader.HTTPSConnection')
    def test_both_providers(self, connection):
        before = deepcopy(self.graph)
        response = connection.return_value.getresponse.return_value
        response.status = 200
        answer = dict(facts=[dict(text='测试', refs=['A#1'])])
        encoded = json.dumps(answer)
        response.read.return_value = json.dumps(dict(choices=[dict(message=dict(content=encoded))]))
        stream_lines = [
            b': keep-alive\n',
            ('data: ' + json.dumps({'choices': [{'delta': {'reasoning_content': '思考过程不应混入正文'}}]}) + '\n').encode(),
            ('data: ' + json.dumps({'choices': [{'delta': {'content': encoded[:12]}}]}) + '\n').encode(),
            ('data: ' + json.dumps({'choices': [{'delta': {'content': encoded[12:]}, 'finish_reason': 'stop'}]}) + '\n').encode(),
            b'data: [DONE]\n',
            b'',
        ]
        response.readline.side_effect = stream_lines
        contexts = []
        for profile, model in [('openkodo', 'glm-5.3'), ('deepseek', 'deepseek-v4-flash')]:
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
            if profile == 'openkodo':
                connection.assert_called_with('api.openkodo.ai', timeout=120)
                self.assertEqual(path, '/v1/chat/completions')
                self.assertEqual(body['max_tokens'], 4000)
                self.assertEqual(body['reasoning_effort'], 'low')
                self.assertIs(body['stream'], True)
                self.assertNotIn('enable_thinking', body)
                self.assertNotIn('thinking', body)
            else:
                connection.assert_called_with('api.deepseek.com', timeout=35)
                self.assertEqual(body['max_tokens'], 1400)
                self.assertEqual(body['thinking'], {'type': 'disabled'})
                self.assertNotIn('stream', body)
            contexts.append(body['messages'])
        self.assertEqual(contexts[0], contexts[1])
        self.assertEqual(self.graph, before)

    @patch.dict(os.environ, OPENKODO_API_KEY='test-secret')
    @patch('reader.HTTPSConnection')
    def test_provider_failure_is_bounded(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 400
        response.read.return_value = b'{"error":{"code":"InvalidParameter","message":"test-secret"}}'
        with self.assertRaisesRegex(RuntimeError, '400.*InvalidParameter') as error:
            reader.complete('openkodo', '{}')
        self.assertNotIn('test-secret', str(error.exception))
        response.status = 200
        response.readline.side_effect = [b'data: not json\n', b'']
        with self.assertRaisesRegex(reader.FormatError, 'JSON'):
            reader.complete('openkodo', '{}')
        response.readline.side_effect = [
            ('data: ' + json.dumps({'choices': [{'delta': {'content': '{"a":1'}, 'finish_reason': 'length'}]}) + '\n').encode(),
            b'data: [DONE]\n',
        ]
        with self.assertRaisesRegex(reader.FormatError, '长度上限'):
            reader.complete('openkodo', '{}')
        response.readline.side_effect = [
            ('data: ' + json.dumps({'error': {'message': 'rate_limit'}}) + '\n').encode(),
            b'data: [DONE]\n',
        ]
        with self.assertRaisesRegex(RuntimeError, '流式响应返回错误'):
            reader.complete('openkodo', '{}')
        # 提前断流（既无 [DONE] 也无正常 finish_reason）应拒绝作为完整成功
        response.readline.side_effect = [
            ('data: ' + json.dumps({'choices': [{'delta': {'content': '{"ok":true}'}}]}) + '\n').encode(),
            b'',
        ]
        with self.assertRaisesRegex(reader.FormatError, '提前中断'):
            reader.complete('openkodo', '{}')
        # 非法 chunk 结构（delta 非 dict）应归类为 FormatError
        response.readline.side_effect = [
            ('data: ' + json.dumps({'choices': [{'delta': 'bad', 'finish_reason': 'stop'}]}) + '\n').encode(),
            b'data: [DONE]\n',
        ]
        with self.assertRaisesRegex(reader.FormatError, '结构无效'):
            reader.complete('openkodo', '{}')
        # 上游在 stream=True 下返回 HTTP 200 application/json 普通响应时自动回退解析
        response.headers = {'Content-Type': 'application/json; charset=utf-8'}
        response.read.return_value = json.dumps({'choices': [{'message': {'content': '{"fallback":1}'}}]}).encode()
        self.assertEqual(reader.complete('openkodo', '{}'), {'fallback': 1})
        # 非流式响应超出 256000 字节应报长度上限，避免截断后误解析
        response.read.return_value = b'x' * 256001
        with self.assertRaisesRegex(reader.FormatError, '长度上限'):
            reader.complete('openkodo', '{}')
        response.headers = {}
        # M-06: SSE 合法空 usage 块应通过；非法 choices/delta.content/finish_reason/编码应拒绝
        response.readline.side_effect = [
            ('data: ' + json.dumps({'choices': [{'delta': {'content': '{"ok":1}'}, 'finish_reason': 'stop'}]}) + '\n').encode(),
            ('data: ' + json.dumps({'choices': [], 'usage': {'total_tokens': 10}}) + '\n').encode(),
            b'data: [DONE]\n',
        ]
        self.assertEqual(reader.complete('openkodo', '{}'), {'ok': 1})
        # 已有完整 JSON 后插入非法 choices 类型也必须失败
        response.readline.side_effect = [
            ('data: ' + json.dumps({'choices': [{'delta': {'content': '{"ok":1}'}, 'finish_reason': 'stop'}]}) + '\n').encode(),
            ('data: ' + json.dumps({'choices': 'invalid'}) + '\n').encode(),
            b'data: [DONE]\n',
        ]
        with self.assertRaisesRegex(reader.FormatError, '结构无效'):
            reader.complete('openkodo', '{}')
        # delta.content 非字符串必须失败
        response.readline.side_effect = [
            ('data: ' + json.dumps({'choices': [{'delta': {'content': 123}, 'finish_reason': 'stop'}]}) + '\n').encode(),
            b'data: [DONE]\n',
        ]
        with self.assertRaisesRegex(reader.FormatError, '结构无效'):
            reader.complete('openkodo', '{}')
        # 异常 finish_reason（如 content_filter）即使收到 [DONE] 也必须失败
        response.readline.side_effect = [
            ('data: ' + json.dumps({'choices': [{'delta': {'content': '{"ok":1}'}, 'finish_reason': 'content_filter'}]}) + '\n').encode(),
            b'data: [DONE]\n',
        ]
        with self.assertRaisesRegex(reader.FormatError, '异常结束'):
            reader.complete('openkodo', '{}')
        # R3-M06: 异常 finish_reason（content_filter / length）后即使紧跟正常 stop 也必须坚持拒绝
        response.readline.side_effect = [
            ('data: ' + json.dumps({'choices': [{'delta': {'content': '{"ok":1}'}, 'finish_reason': 'content_filter'}]}) + '\n').encode(),
            ('data: ' + json.dumps({'choices': [{'delta': {}, 'finish_reason': 'stop'}]}) + '\n').encode(),
            b'data: [DONE]\n',
        ]
        with self.assertRaisesRegex(reader.FormatError, '异常结束'):
            reader.complete('openkodo', '{}')
        response.readline.side_effect = [
            ('data: ' + json.dumps({'choices': [{'delta': {'content': '{"ok":1}'}, 'finish_reason': 'length'}]}) + '\n').encode(),
            ('data: ' + json.dumps({'choices': [{'delta': {}, 'finish_reason': 'stop'}]}) + '\n').encode(),
            b'data: [DONE]\n',
        ]
        with self.assertRaisesRegex(reader.FormatError, '长度上限'):
            reader.complete('openkodo', '{}')
        # R4-M04: 重复携带正常 stop 且继续追加正文必须拒绝
        response.readline.side_effect = [
            ('data: ' + json.dumps({'choices': [{'delta': {'content': '{"v":'}, 'finish_reason': 'stop'}]}) + '\n').encode(),
            ('data: ' + json.dumps({'choices': [{'delta': {'content': '1}'}, 'finish_reason': 'stop'}]}) + '\n').encode(),
            b'data: [DONE]\n',
        ]
        with self.assertRaisesRegex(reader.FormatError, '结束标记后'):
            reader.complete('openkodo', '{}')
        # 非法 UTF-8 字节流应报编码无效
        response.readline.side_effect = [b'data: \xff\xfe\n', b'']
        with self.assertRaisesRegex(reader.FormatError, '编码无效'):
            reader.complete('openkodo', '{}')
        self.assertEqual(connection.return_value.request.call_count, 16)
        with patch.dict(os.environ, OPENKODO_API_KEY=''):
            with self.assertRaisesRegex(ValueError, 'OPENKODO_API_KEY'):
                reader.complete('openkodo', '{}')
