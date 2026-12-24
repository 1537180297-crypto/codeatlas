import json
from http.client import HTTPConnection
from threading import Thread
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from report import export
import serve
from verify_b import sample
from verify_c import CASES, TEST, fixture
from selection import candidates


class PlaybackTest(unittest.TestCase):
    def test_failed_import_leaves_readable_static_report(self):
        def interrupted(source, on_snapshot):
            graph = sample({'a.py': 'def work(): pass'}, 'crash')
            on_snapshot(graph)
            graph['runs'].append({'status': 'partial'})
            raise OSError('simulated failure')

        with TemporaryDirectory() as tmp, patch.object(serve, 'STORE', Path(tmp)), \
                patch.object(serve, 'analyze', side_effect=interrupted), \
                serve.ThreadingHTTPServer(('127.0.0.1', 0), serve.Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            conn = HTTPConnection(*server.server_address, timeout=5)
            try:
                headers = {'Host': serve.ADDRESS, 'Origin': 'http://'+serve.ADDRESS,
                           'Content-Type': 'application/json'}
                conn.request('POST', '/import', json.dumps('https://github.com/benjaminp/six'), headers)
                self.assertEqual(conn.getresponse().status, 400)
                conn.request('GET', '/history', headers=headers)
                row, = json.loads(conn.getresponse().read())
                self.assertEqual(row['status'], 'static')
                saved = json.loads((Path(tmp)/row['key']/'atlas.json').read_bytes())
                self.assertNotIn('pending', saved)
                self.assertEqual(saved['runs'], [])
                self.assertIn('导入中断', saved['warnings'][-1])
            finally:
                conn.close()
                server.shutdown()
                thread.join()

    def test_restart_recovers_pending(self):
        with TemporaryDirectory() as tmp, patch.object(serve, 'STORE', Path(tmp)):
            graph = sample({'a.py': 'def work(): pass'}, 'restart')
            serve.publish('demo', dict(graph, pending=True))
            serve.recover_pending()
            folder = Path(tmp)/'demo'
            self.assertEqual(json.loads((folder/'summary.json').read_bytes())['status'], 'static')
            self.assertNotIn('pending', json.loads((folder/'atlas.json').read_bytes()))

    def test_controlled_tests_have_distinct_inputs_and_assertions(self):
        text = fixture()
        graph = sample({TEST: text}, 'greet')
        tests = {t['test_id']: t for _, t in candidates(graph)}
        self.assertEqual(len(tests), 3)
        for key, _, args, enabled, output, code, calls in CASES:
            test = tests[TEST+'::test_'+key]
            lines = text.splitlines()[test['line']-1:]
            self.assertIn(f'add_help_option={enabled}', lines[3])
            self.assertIn(f'invoke(greet, {args!r})', lines[8])
            self.assertEqual([s.strip() for s in lines[9:12]], [
                f'assert result.exit_code == {code}', f'assert len(calls) == {calls}',
                f'assert result.output == {output!r}'])

    def test_static_report_precedes_final_record(self):
        graph = sample({'a.py': 'def work(): pass'}, 'pending')
        with TemporaryDirectory() as tmp, patch.object(serve, 'STORE', Path(tmp)):
            report = Path(tmp)/'demo'
            serve.publish('demo', dict(graph, pending=True))
            self.assertEqual(json.loads((report/'summary.json').read_bytes())['status'], 'pending')
            self.assertTrue(json.loads((report/'atlas.json').read_bytes())['pending'])
            graph['runs'].append(dict(status='not_run', run_id='1'))
            serve.publish('demo', graph)
            self.assertNotIn('pending', json.loads((report/'atlas.json').read_bytes()))
            self.assertEqual(json.loads((report/'summary.json').read_bytes())['status'], 'not_run')

    def test_offline_player_is_self_contained(self):
        graph = sample({'a.py': 'def work(): return "</script><script>"'}, 'offline')
        with TemporaryDirectory() as tmp:
            html = export(graph, Path(tmp)).read_text('utf8')
            self.assertEqual(html.count('</script>'), 1)
            self.assertNotIn('<script src=', html)
            self.assertLess(html.index('function runEvents('), html.index('function selectRun('))
            self.assertIn('id="returnTo"', html)
            self.assertIn('id="scrub"', html)
