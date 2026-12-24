from copy import deepcopy
import unittest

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
