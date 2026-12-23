"""镜像内的固定入口，使用 python -I 启动，在隔离检查前不接触仓库模块。"""
import configparser
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import sys
import threading
import tomllib
import unittest

import pytest
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

ROOT = Path('/repo')
MON = sys.monitoring
TOOL = 3
EVENTS = {'PY_START': 'call', 'LINE': 'line', 'PY_RETURN': 'return',
          'RAISE': 'raise', 'PY_UNWIND': 'unwind', 'EXCEPTION_HANDLED': 'handled',
          'PY_YIELD': 'yield', 'PY_RESUME': 'resume', 'PY_THROW': 'throw'}


def check_environment():
    status = Path('/proc/self/status').read_text()
    with socket.socket() as sock:
        sock.settimeout(0.5)
        blocked = sock.connect_ex(('192.0.2.1', 443)) != 0
    checks = dict(
        gvisor='gvisor' in os.uname().release, python=sys.version_info[:2] == (3, 12),
        network=blocked and all(name == 'lo' for _, name in socket.if_nameindex()),
        uid=os.getuid() == os.getgid() == 65534,
        privileges='CapEff:\t0000000000000000' in status and 'NoNewPrivs:\t1' in status,
        credentials=set(os.environ) <= {'PATH', 'LC_CTYPE', 'HOME', 'PYTEST_DISABLE_PLUGIN_AUTOLOAD'}
        and not any(os.access(p, os.R_OK) for p in
                    ('/var/run/docker.sock', '/root/.ssh', '/tmp/.aws', '/tmp/.ssh', '/tmp/.git-credentials')),
        readonly=all(os.statvfs(p).f_flag & os.ST_RDONLY for p in ('/', '/repo')),
    )
    probe = Path('/tmp/probe')
    probe.write_text('ok')
    checks['temporary'] = probe.read_text() == 'ok'
    probe.unlink()
    return checks


def read_requirements(path, constraints, seen, constraint=False):
    """只解析仓库内的本地清单。包括索引地址在内的 pip 指令都不执行。"""
    path = path.resolve()
    if not path.is_relative_to(ROOT) or not path.is_file() or path.stat().st_size > 2_000_000:
        raise ValueError('无效依赖清单')
    key = path, constraint
    if key in seen:
        return
    seen.add(key)
    for raw in path.read_text('utf-8-sig').splitlines():
        line = raw.partition('#')[0].strip()
        if not line:
            continue
        include = re.fullmatch(r'(-[rc]|--requirement|--constraint)(?:\s+|=)(.+)', line)
        if include:
            nested = path.parent / include[2].strip()
            yield from read_requirements(nested, constraints, seen,
                                         constraint or include[1] in ('-c', '--constraint'))
        elif re.fullmatch(r'(?:-e|--editable)(?:\s+|=)\./?(?:\[[\w,.-]+\])?', line):
            continue  # 当前项目由源码路径提供，不调用 pip。
        elif line.split('=', 1)[0].split()[0] in (
                '-i', '--index-url', '--extra-index-url', '--no-index', '--trusted-host',
                '-f', '--find-links'):
            continue
        elif constraint:
            constraints.append(Requirement(line))
        else:
            yield Requirement(line)


def requirements():
    versions, deps = [], []
    if Path('pyproject.toml').exists():
        project = tomllib.loads(Path('pyproject.toml').read_text()).get('project', {})
        versions.append(project.get('requires-python', ''))
        deps.extend(project.get('dependencies', []))
    if Path('setup.cfg').exists():
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.read('setup.cfg')
        versions.append(cfg.get('options', 'python_requires', fallback=''))
        deps.extend(cfg.get('options', 'install_requires', fallback='').splitlines())
    if any(not SpecifierSet(v).contains(sys.version.split()[0]) for v in versions):
        return 'python', None

    # 开发清单仅供阅读。测试清单中的格式化、检查和覆盖率工具不参与本次固定测试。
    required = [Requirement(s) for s in deps if s.strip() and not s.lstrip().startswith('#')]
    constraints = []
    for filename in ('requirements.txt', 'requirements-test.txt'):
        path = Path(filename)
        if path.is_file():
            for req in read_requirements(path, constraints, set()):
                if filename == 'requirements-test.txt' and canonicalize_name(req.name) in {
                        'black', 'flake8', 'ruff', 'mypy', 'pytest-cov', 'coverage'}:
                    continue
                required.append(req)
    names = {canonicalize_name(r.name) for r in required if not r.marker or r.marker.evaluate()}
    required.extend(c for c in constraints if canonicalize_name(c.name) in names)
    for req in required:
        if req.marker and not req.marker.evaluate():
            continue
        try:
            if req.url or req.extras or importlib.metadata.version(req.name) not in req.specifier:
                return 'dependency', req.name
        except importlib.metadata.PackageNotFoundError:
            return 'dependency', req.name
    return None, None


class Recorder:
    """按实际 Python 帧分配编号。挂起时保留编号，跨非项目帧不推断父调用。"""
    def __init__(self, path, name, emit):
        self.path, self.name, self.emit = path, name, emit
        self.frames = {}
        self.root_frame = None
        self.finished = False
        self.thread = threading.get_ident()
        self.count = 0
        self.truncated = False
        self.mask = 0

    def callback(self, kind):
        def record(code, offset, *ignored):
            if (self.finished or self.truncated or not code.co_filename.startswith('/repo/')
                    or threading.get_ident() != self.thread):
                return
            frame = sys._getframe(1)
            if kind == 'call':
                if self.root_frame is None:
                    if code.co_filename != self.path or code.co_qualname != self.name:
                        return
                    self.root_frame = frame
                self.frames[frame] = self.count + 1
            if frame not in self.frames:
                return
            if self.count >= 3000:
                self.truncated = True
                MON.set_events(TOOL, 0)
                return
            self.count += 1
            line = offset if kind == 'line' else frame.f_lineno
            self.emit(kind, code.co_filename[6:], code.co_qualname, code.co_firstlineno,
                      line or code.co_firstlineno, self.frames[frame], self.frames.get(frame.f_back))
            if kind in ('return', 'unwind'):
                del self.frames[frame]
                if frame is self.root_frame:
                    # 测试结束即关闭采集窗口，悬挂的生成器不应延长到 tearDown。
                    self.finished = True
                    self.root_frame = None
                    self.frames.clear()
        return record

    def start(self):
        MON.use_tool_id(TOOL, 'CodeAtlas')
        for event, kind in EVENTS.items():
            flag = getattr(MON.events, event)
            MON.register_callback(TOOL, flag, self.callback(kind))
            self.mask |= flag
        MON.set_events(TOOL, self.mask)

    def stop(self):
        self.truncated |= self.root_frame is not None or MON.get_events(TOOL) != self.mask
        MON.set_events(TOOL, 0)
        MON.free_tool_id(TOOL)
        self.frames.clear()
        self.root_frame = None


def run_unittest(path, cls, name):
    # 从连续的包目录恢复模块名，保留相对导入及测试包的初始化语义。
    parent = path.parent
    while parent != ROOT and (parent/'__init__.py').is_file():
        parent = parent.parent
    if parent != path.parent:
        sys.path.insert(0, str(parent))
        module = importlib.import_module('.'.join(path.relative_to(parent).with_suffix('').parts))
        if Path(module.__file__).resolve() != path:
            raise ImportError('测试路径不匹配')
    else:
        spec = importlib.util.spec_from_file_location('_atlas_case', path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    suite = unittest.TestSuite([getattr(module, cls)(name)])
    result = unittest.TestResult()
    suite.run(result)
    if result.skipped:
        return 'skipped'
    if result.errors:
        return 'error'
    return 'passed' if result.wasSuccessful() else 'failed'


def run_pytest(test_id):
    class Report:
        outcome = 'prepare_failed'

        def pytest_runtest_logreport(self, report):
            if report.when == 'call' or report.skipped:
                self.outcome = report.outcome
            elif report.failed:
                self.outcome = 'error'

        def pytest_collection_modifyitems(self, items):
            if len(items) != 1 or items[0].nodeid != test_id:
                raise pytest.UsageError('Unexpected collection')

    plugin = Report()
    code = pytest.main(['-c', '/dev/null', '--rootdir=.', '-p', 'no:cacheprovider',
                        '-s', '-q', '--', test_id], plugins=[plugin])
    return 'error' if plugin.outcome == 'passed' and code else plugin.outcome


def main(framework, project, test_id):
    checks = check_environment()
    if not all(checks.values()):
        return 3
    # 日志、测试输出和异常消息不进入报告。仅向独立描述符写入结构化事件。
    stream = os.fdopen(os.dup(1), 'w', buffering=1)
    with open(os.devnull, 'w') as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)

    def emit(*fields):
        stream.write(json.dumps(fields) + '\n')

    emit('ready', sys.version.split()[0], pytest.__version__, os.uname().release, checks)
    path, *names = test_id.split('::')
    os.chdir(ROOT / project)
    recorder = Recorder('/repo/' + path, '.'.join(names), emit)
    try:
        reason, missing = requirements()
    except Exception:
        reason, missing = 'manifest', None
    status = 'not_run'
    if not reason:
        sys.path[:0] = [str(Path.cwd() / 'src'), os.getcwd(), str((ROOT/path).parent)]
        recorder.start()
        try:
            if framework == 'unittest':
                status = run_unittest(ROOT/path, *names)
            else:
                relative = (ROOT/path).relative_to(Path.cwd()).as_posix()
                status = run_pytest('::'.join([relative, *names]))
        except ModuleNotFoundError as exc:
            status, reason, missing = 'prepare_failed', 'dependency', exc.name
        except BaseException:
            status = 'error' if recorder.count else 'prepare_failed'
        finally:
            recorder.stop()
    emit('end', status, recorder.truncated, reason, missing)
    return {'passed': 0, 'failed': 1, 'error': 2, 'skipped': 4}.get(status, 3)


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
