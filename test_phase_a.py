from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from atlas import analyze
from events import CHECKS, decode
from report import export
from runner import replay
from selection import choose
from snapshot import snapshot, unpack
from verify_a import CASES, fixture, SIX


def archive(path='test_a.py'):
    data = BytesIO()
    with ZipFile(data, 'w') as z:
        z.comment = b'a'*40
        z.writestr('repo/' + path, 'def test_a(): assert True\n')
    data.seek(0)
    return data


class SnapshotTest(unittest.TestCase):
    def test_reject_zip_traversal_and_revision_drift(self):
        for file, sha in [('../test.py', None), ('C:/test.py', None), ('test.py', 'b'*40)]:
            with self.subTest(file), TemporaryDirectory() as tmp, ZipFile(archive(file)) as z:
                with self.assertRaises(ValueError):
                    unpack(z, Path(tmp)/'repo', sha)

    def test_local_version_and_export(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'requirements.txt').write_text('pytest\n')
            (root/'.env').write_text('DO_NOT_EXPORT')
            script = root/'sample.py'
            script.write_text('class C:\n    @staticmethod\n    def f(): return "</script>"')
            first = analyze(tmp)
            page = export(first, root/'report')
            self.assertEqual(first['snapshot_id'], analyze(tmp)['snapshot_id'])
            script.write_text('def f(): pass')
            self.assertNotEqual(first['snapshot_id'], analyze(tmp)['snapshot_id'])
            self.assertEqual(first['dependencies'], ['requirements.txt'])
            self.assertIn('.env', first['skipped'])
            self.assertEqual(first['nodes'][0]['qualname'], 'C.f')
            html = page.read_text('utf8')
            self.assertEqual(html.count('</script>'), 1)
            self.assertNotIn('DO_NOT_EXPORT', html)
            self.assertIn('staticmethod', html)

    def test_selection(self):
        graph = dict(files={'api/pyproject.toml': {}}, sources={
            'api/tests/test_a.py': 'async def test_async(): pass\n@skip\ndef test_deco(): pass'})
        self.assertIsNone(choose(graph))
        graph['sources']['api/tests/test_b.py'] = (
            'class Example(unittest.TestCase):\n    def test_ok(self): self.assertTrue(True)')
        self.assertEqual(choose(graph), dict(framework='unittest', project='api', line=2,
                                             test_id='api/tests/test_b.py::Example::test_ok'))

    @patch('runner.output')
    def test_static_never_executes(self, output):
        with patch('snapshot.urlopen', return_value=archive()):
            graph = analyze(SIX, static=True)
        self.assertEqual(graph['runs'][0]['status'], 'not_run')
        output.assert_not_called()

    @patch('runner.capture')
    @patch('runner.output', side_effect=FileNotFoundError)
    def test_missing_docker(self, output, capture):
        with patch('snapshot.urlopen', return_value=archive()):
            graph = analyze(SIX)
        self.assertEqual(graph['revision'], 'a'*40)
        self.assertIn('Docker', graph['runs'][0]['reason'])
        self.assertIn('test_a.py', graph['sources'])
        self.assertEqual(graph['nodes'][0]['name'], 'test_a')
        self.assertEqual(output.call_count, 1)
        capture.assert_not_called()

    def test_refuse_reuse_and_changed_snapshot(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'test_x.py').write_text('def test_x(): pass')
            graph = snapshot(root, tmp)
            (root/'test_x.py').write_text('def test_y(): pass')
            with patch('runner.output') as docker:
                replay(root, graph)
                docker.assert_not_called()
            self.assertIn('变化', graph['runs'][0]['reason'])
            with self.assertRaises(ValueError):
                replay(root, graph)

    def test_protocol_validation(self):
        header = ['ready', '3.12.16', '8.4.2', '4.19.0-gvisor', dict.fromkeys(CHECKS, True)]
        for row in [['call', '../x.py', 'test_x', 1, 1, 1, None],
                    ['call', 'x.py', 'test_x', 1, 8, 1, None],
                    ['call', 'x.py', 'test_x', 1, 1, 1, 7],
                    ['end', 'passed', False, None, None]]:
            graph = dict(nodes=[], events=[], sources={'x.py': 'def test_x(): pass'})
            run = dict(test_id='x.py::test_x', line=1, exit_code=1)
            with self.subTest(row), self.assertRaises(ValueError):
                decode('\n'.join(map(json.dumps, [header, row])).encode(), graph, run)
            self.assertFalse(graph['events'])

    def test_ambiguous_event_preserves_candidates(self):
        header = ['ready', '3.12.16', '8.4.2', '4.19.0-gvisor', dict.fromkeys(CHECKS, True)]
        common = dict(language='python', file='x.py', qualname='test_x', first=1, line=1, end=1)
        graph = dict(nodes=[dict(id=i, **common) for i in ('a', 'b')], events=[],
                     sources={'x.py': 'def test_x(): pass'})
        run = dict(test_id='x.py::test_x', line=1, exit_code=0, run_id='r', scenario_id='s')
        rows = [header, ['call', 'x.py', 'test_x', 1, 1, 1, None],
                ['return', 'x.py', 'test_x', 1, 1, 1, None], ['end', 'passed', False, None, None]]
        decode('\n'.join(map(json.dumps, rows)).encode(), graph, run)
        self.assertIsNone(graph['events'][0]['node'])
        self.assertEqual(graph['events'][0]['candidates'], ['a', 'b'])

    @patch('runner.output', return_value='/usr/bin/runsc true false true')
    def test_missing_quota(self, docker):
        with patch('snapshot.urlopen', return_value=archive()):
            graph = analyze(SIX)
        self.assertIn('配额', graph['runs'][0]['reason'])
        self.assertEqual(docker.call_count, 1)


@unittest.skipUnless(os.environ.get('CODEATLAS_INTEGRATION') == '1', '需要 Docker 和 gVisor')
class SandboxTest(unittest.TestCase):
    def test_unsupported_python(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            root.chmod(0o755)
            (root/'pyproject.toml').write_text('[project]\nrequires-python = ">=3.14"')
            (root/'test_x.py').write_text('def test_x(): assert False')
            graph = snapshot(root, 'fixture/version')
            replay(root, graph)
            self.assertEqual(graph['runs'][0]['status'], 'not_run')
            self.assertIn('3.12', graph['runs'][0]['reason'])
            self.assertFalse(graph['events'])

    def test_real_sandbox(self):
        for key, label, source in CASES:
            with self.subTest(label):
                g = fixture(key, label, source)
                run, = g['runs']
                events = g['events']
                kinds = [e['event'] for e in events]
                self.assertTrue(run.get('removed'), run)
                self.assertEqual(set(run['checks']), CHECKS)
                self.assertEqual(run['status'], dict(timeout='timeout', failure='failed',
                                                     missing='not_run').get(key, 'passed'), run)
                self.assertEqual(run['truncated'], key in ('timeout', 'limit'))
                if key == 'missing':
                    self.assertIn('missing-atlas-package', run['reason'])
                    self.assertEqual(events, [])
                elif key == 'timeout':
                    self.assertTrue(events)
                elif key == 'limit':
                    self.assertEqual(len(events), 3000)
                elif key == 'failure':
                    self.assertEqual(kinds[-1], 'unwind')
                    self.assertEqual(run['exit_code'], 1)
                elif key == 'caught':
                    self.assertLess(kinds.index('unwind'), kinds.index('handled'))
                    self.assertEqual(kinds[-1], 'return')
                elif key == 'coroutine':
                    task = [e for e in events if e['qualname'] == 'task' and e['event'] != 'line']
                    self.assertEqual([e['event'] for e in task], ['call', 'yield', 'resume', 'return'])
                    self.assertEqual(len({e['frame_id'] for e in task}), 1)

    def test_src_subproject_and_decorator(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            root.chmod(0o755)
            (root/'api/src').mkdir(parents=True)
            (root/'api/pyproject.toml').write_text('[project]\nrequires-python = ">=3.12"')
            (root/'api/src/example.py').write_text(
                'def identity(f): return f\nclass C:\n    @identity\n    def f(self): return 2\n')
            (root/'api/test_c.py').write_text('from example import C\ndef test_c(): assert C().f()==2')
            graph = snapshot(root, 'fixture/subproject')
            replay(root, graph)
            self.assertEqual(graph['runs'][0]['status'], 'passed', graph['runs'])
            child = next(e for e in graph['events'] if e['qualname'] == 'C.f')
            self.assertEqual(child['node'], 'api/src/example.py:4:5')
            self.assertEqual(child['parent_frame_id'], 1)
