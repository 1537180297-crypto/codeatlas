"""Run only explicitly trusted local scripts in a fresh interpreter."""
import json
from pathlib import Path
import runpy
import sys


def record(entry, graph, output):
    lookup = {}
    for n in graph['nodes']:
        if n['language'] == 'python':
            for line in {n['first'], n['line']}:
                lookup[str(Path(n['file']).resolve()), line, n['name']] = n['id']

    def identify(frame):
        code = frame.f_code
        return lookup.get((code.co_filename, code.co_firstlineno, code.co_name))

    with open(output, 'w', encoding='utf8') as stream:
        def profile(frame, event, arg):
            if event in ('call', 'return') and (key := identify(frame)):
                parent = frame.f_back
                row = dict(event=event, node=key, caller=identify(parent) if parent else None,
                           line=frame.f_lineno)
                stream.write(json.dumps(row) + '\n')
                stream.flush()

        sys.argv = [entry]
        sys.path.insert(0, str(Path(entry).parent))
        sys.setprofile(profile)
        try:
            runpy.run_path(entry, run_name='__main__')
        finally:
            sys.setprofile(None)


if __name__ == '__main__':
    record(sys.argv[1], json.loads(sys.stdin.buffer.read()), sys.argv[2])

