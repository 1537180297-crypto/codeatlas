from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas import analyze, github, HERE


class AtlasTest(unittest.TestCase):
    def test_languages(self):
        samples = {
            'py': 'def a(): return b()\ndef b(): return 1',
            'java': 'class T { int a(){return b();} int b(){return 1;} }',
            'js': 'function a(){return b()} function b(){return 1}',
            'ts': 'const a=()=>b(); const b=()=>1;',
            'c': 'int b(void){return 1;} int a(void){return b();}',
            'cpp': 'int b(){return 1;} int a(){return b();}',
        }
        with TemporaryDirectory() as tmp:
            for ext, code in samples.items():
                (Path(tmp)/('sample.'+ext)).write_text(code)
            g = analyze(tmp)
            self.assertFalse(g['warnings'])
            self.assertEqual(len(g['languages']), 6)
            nodes = {n['id']: n['name'] for n in g['nodes']}
            self.assertEqual([(nodes[e['source']], nodes[e['target']])
                              for e in g['edges']], [('a','b')]*6)

    def test_binding(self):
        g = analyze(str(HERE/'demo'), 'main.py')
        self.assertFalse(g['warnings'])
        self.assertEqual([e['event'] for e in g['events']], ['call','call','return','return'])
        price = next(n for n in g['nodes'] if n['name']=='price')
        self.assertEqual(g['events'][1]['node'], price['id'])
        self.assertEqual(g['events'][1]['caller'], g['events'][0]['node'])
        self.assertEqual(sum(e['target']==price['id'] for e in g['edges']), 2)

    def test_url(self):
        url = 'https://github.com/pallets/click'
        self.assertEqual(github(url+'/'), url+'.git')
        for bad in [url+'/tree/main', 'https://github.com.example/a/b', 'file:///tmp']:
            with self.assertRaises(ValueError):
                github(bad)
        with self.assertRaises(ValueError):
            analyze(url, 'main.py')

    def test_ambiguous(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp)/'a.py').write_text('def start(): f()')
            for name in ['b.py','c.py']:
                (Path(tmp)/name).write_text('def f(): pass')
            self.assertEqual(analyze(tmp)['edges'], [])

    def test_failure(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp)/'entry.py').write_text('def f(): raise SystemExit(2)\nf()')
            g = analyze(tmp, 'entry.py')
            self.assertTrue(g['events'])
            self.assertTrue(g['warnings'])
