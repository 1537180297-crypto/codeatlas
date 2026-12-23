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
    def test_language_counts_and_skip_reasons(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'ok.py').write_text('pass')
            (root/'bad.py').write_bytes(b'\xff')
            (root/'big.py').write_bytes(b'x' * 2_000_001)
            graph = analyze(tmp)
            self.assertEqual(graph['languages'], {'python': 1})
            for file in ('bad.py', 'big.py'):
                self.assertIn(f"{file}: {graph['skipped'][file]}", graph['warnings'])

    @unittest.skipUnless(os.name == 'posix', '需要 POSIX 权限位')
    def test_unpack_under_restrictive_umask(self):
        with TemporaryDirectory() as tmp, ZipFile(archive('pkg/sub/test_a.py')) as z:
            root = Path(tmp)/'repo'
            old = os.umask(0o077)
            try:
                unpack(z, root, None)
            finally:
                os.umask(old)
            for folder in (root, root/'pkg', root/'pkg/sub'):
                self.assertEqual(folder.stat().st_mode & 0o777, 0o755)
            self.assertEqual((root/'pkg/sub/test_a.py').stat().st_mode & 0o777, 0o644)

    def test_pytest_collection_rules(self):
        for path, code in [('testing.py', 'def test_helper(): pass'),
                           ('testutils.py', 'def test_example(): pass'),
                           ('test_bad.py', 'class TestX:\n    def __init__(self): pass\n'
                                           '    def test_wrong(self): pass')]:
            with self.subTest(path):
                self.assertIsNone(choose(dict(files={}, sources={path: code})))
        sources = {'unit_test.py': 'class TestX:\n    def test_ok(self): pass'}
        self.assertEqual(choose(dict(files={}, sources=sources))['test_id'], 'unit_test.py::TestX::test_ok')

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

    def test_root_must_finish_and_no_events_after_return(self):
        header = ['ready', '3.12.16', '8.4.2', '4.19.0-gvisor', dict.fromkeys(CHECKS, True)]
        run = dict(test_id='x.py::test_x', line=1, exit_code=0, run_id='r', scenario_id='s')
        start = ['call', 'x.py', 'test_x', 1, 1, 1, None]
        end = ['end', 'passed', False, None, None]
        graph = dict(nodes=[], sources={'x.py': 'def test_x(): pass'}, events=[])
        decode('\n'.join(map(json.dumps, [header, start, end])).encode(), graph, run)
        self.assertTrue(run['truncated'])
        rows = [header, start, ['return', *start[1:]],
                ['call', 'x.py', 'tearDown', 1, 1, 3, None], end]
        with self.assertRaises(ValueError):
            decode('\n'.join(map(json.dumps, rows)).encode(), dict(graph, events=[]), run)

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
    def run_files(self, files, expected='passed'):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            root.chmod(0o755)
            for name, source in files.items():
                path = root/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source, 'utf8')
            graph = snapshot(root, 'fixture/regression')
            replay(root, graph)
            run, = graph['runs']
            self.assertTrue(run.get('removed'), run)
            self.assertEqual(run['status'], expected, run.get('reason'))
            return graph

    def test_unfinished_generator_stops_at_root(self):
        for body, status, last in [('self.g = gen()\n        next(self.g)', 'passed', 'return'),
                                   ('next(gen())', 'passed', 'return'),
                                   ('self.g = gen()\n        next(self.g)\n        self.fail()', 'failed', 'unwind')]:
            with self.subTest(body):
                graph = self.run_files({'test_gen.py': f'''import unittest
def gen():
    yield 1
    yield 2
class TestG(unittest.TestCase):
    def tearDown(self):
        self.cleaned = True
    def test_first(self):
        {body}
'''}, status)
                events = graph['events']
                self.assertIn('yield', [e['event'] for e in events])
                self.assertNotIn('TestG.tearDown', [e['qualname'] for e in events])
                self.assertEqual((events[-1]['frame_id'], events[-1]['event']), (1, last))
                self.assertFalse(graph['runs'][0]['truncated'])

    def test_test_requirements_do_not_shadow_project(self):
        files = {'pyproject.toml': '[project]\nrequires-python = ">=3.12"',
                 'src/business.py': 'value = 42',
                 'tests/requirements.txt': 'pytest',
                 'tests/test_value.py': 'from business import value\ndef test_value(): assert value == 42'}
        self.assertEqual(self.run_files(files)['runs'][0]['project'], '.')
        files['pyproject.toml'] = '[project]\nrequires-python = ">=3.14"'
        self.assertIn('3.12', self.run_files(files, 'not_run')['runs'][0]['reason'])

    def test_unittest_package_relative_import(self):
        graph = self.run_files({'tests/__init__.py': '', 'tests/nested/__init__.py': '',
                                'tests/helper.py': 'EXPECTED = 42',
                                'tests/nested/test_u.py': '''import unittest
from ..helper import EXPECTED
class T(unittest.TestCase):
    def test_import(self): self.assertEqual(EXPECTED, 42)
'''})
        self.assertEqual(graph['events'][0]['qualname'], 'T.test_import')

    def test_optional_tools_and_runtime_requirements(self):
        files = {'test_basic.py': 'def test_ok(): assert True',
                 'requirements-dev.txt': '-e .\n-r requirements.txt\nruff\nmypy\nblack',
                 'requirements-test.txt': 'pytest\npytest-cov\n--index-url https://example.invalid',
                 'requirements.txt': '-e .\n-r deps/base.txt\n-c constraints.txt',
                 'constraints.txt': 'pytest>=8',
                 'deps/base.txt': 'pytest>=8'}
        self.run_files(files)
        files['deps/base.txt'] = 'missing-atlas-package'
        self.assertIn('missing-atlas-package', self.run_files(files, 'not_run')['runs'][0]['reason'])
        files['requirements.txt'] = '-r ../outside.txt'
        self.assertIn('依赖声明', self.run_files(files, 'not_run')['runs'][0]['reason'])

    def test_ignore_helper_and_constructor(self):
        graph = self.run_files({'testing.py': 'def test_helper(): assert False',
                                'test_a.py': 'class TestBad:\n    def __init__(self): pass\n'
                                             '    def test_a(self): assert False',
                                'test_z.py': 'def test_ok(): assert True'})
        self.assertEqual(graph['runs'][0]['test_id'], 'test_z.py::test_ok')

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
