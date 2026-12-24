import json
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
