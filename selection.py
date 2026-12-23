"""只通过语法树定位已有测试，不在分析端导入模块。"""
from pathlib import PurePosixPath
import re

from graph import field, parser


def candidates(graph):
    for path in sorted(graph['sources']):
        file = PurePosixPath(path)
        if not (re.fullmatch(r'[\w./-]+', path) and not path.startswith(('-', '/'))
                and '..' not in file.parts and file.suffix == '.py' and file.stem.isidentifier()
                and (file.stem.startswith('test') or file.stem.endswith('_test'))):
            continue
        project = PurePosixPath('.')
        for folder in file.parents:
            if any((folder / name).as_posix() in graph['files']
                   for name in ('pyproject.toml', 'setup.cfg', 'setup.py', 'requirements.txt')):
                project = folder
                break
        tree = parser('python').parse(graph['sources'][path].encode())
        if tree.root_node.has_error:
            continue
        for item in tree.root_node.named_children:
            methods, prefix, framework = [item], '', 'pytest'
            if item.type == 'class_definition':
                cls = field(item, 'name').text.decode()
                bases = field(item, 'superclasses')
                if bases and re.search(rb'\bTestCase\b', bases.text):
                    framework = 'unittest'
                elif not cls.startswith('Test'):
                    continue
                methods = field(item, 'body').named_children
                prefix = cls + '::'
            for method in methods:
                if method.type != 'function_definition' or method.children[0].type == 'async':
                    continue
                name = field(method, 'name').text.decode()
                if not name.startswith('test') or not name.isidentifier():
                    continue
                body = field(method, 'body').text
                score = (not re.search(rb'\bassert\b|\bself\.assert\w+', body),
                         len(field(method, 'parameters').named_children) > bool(prefix),
                         len(body) > 1500, not re.search(rb'\b(?!self\b)\w+\.\w+\s*\(', body))
                yield score, dict(framework=framework, test_id=path+'::'+prefix+name,
                                  project=project.as_posix(), line=method.start_point.row+1)


def choose(graph):
    return min(candidates(graph), key=lambda pair: pair[0], default=(None, None))[1]
