"""仅允许程序选中的用例，每次在全新的 runsc 容器内执行。"""
import os
from pathlib import Path
import re
import subprocess
from threading import Thread
from uuid import uuid4

from events import decode
from selection import candidates, choose
from snapshot import inventory

IMAGE = 'codeatlas-runner:a2'
TIMEOUT = 30
MAX_OUTPUT = 1024**2
POLICY = ['--runtime=runsc', '--network=none', '--user=65534:65534', '--read-only',
          '--cap-drop=ALL', '--security-opt=no-new-privileges', '--cpus=1', '--memory=1g',
          '--pids-limit=64', '--ulimit=nproc=64', '--log-driver=none',
          '--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=64m,mode=1777']


def linux():
    distro = os.getenv('CODEATLAS_WSL')
    config = Path(__file__).resolve().parent/'sandbox'/'wsl.local'
    if distro is None and os.name == 'nt' and config.is_file():
        distro = config.read_text('utf8').strip()
    return ['wsl.exe', '-d', distro, '--exec'] if distro else []


def output(args):
    return subprocess.check_output(args, timeout=12, stderr=subprocess.DEVNULL).decode().strip()


def capture(args):
    # 独立读线程保证日志洪泛不会无限占用内存，超时仍可返回完整的前缀事件。
    data = bytearray()
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        def read():
            while chunk := proc.stdout.read1(16384):
                data.extend(chunk)
                if len(data) > MAX_OUTPUT:
                    proc.kill()
                    break

        reader = Thread(target=read, daemon=True)
        reader.start()
        try:
            code = proc.wait(timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            proc.kill()
            code = None
        finally:
            reader.join(timeout=2)
    return code, bytes(data[:MAX_OUTPUT]), len(data) > MAX_OUTPUT


def image_id():
    image = output([*linux(), 'docker', 'image', 'inspect', '--format', '{{.Id}}', IMAGE])
    if not re.fullmatch('sha256:[0-9a-f]{64}', image):
        raise ValueError('无法核实隔离镜像')
    return image


def execute(root, graph, run):
    run['reason'] = 'Docker 或 gVisor (runsc) 不可用'
    prefix = linux()
    docker = [*prefix, 'docker']
    info = output(docker + ['info', '--format', '{{.Runtimes.runsc.Path}} '
                            '{{.MemoryLimit}} {{.PidsLimit}} {{.CPUCfsQuota}}'])
    runtime, _, limits = info.partition(' ')
    if Path(runtime).name != 'runsc':
        return
    if limits != 'true true true':
        run['reason'] = '未确认内存、进程或 CPU 配额支持'
        return
    run['reason'] = '缺少固定镜像 ' + IMAGE
    image = image_id()
    run.update(environment_id=image, policy=POLICY, seconds=TIMEOUT,
               reason='无法创建只读隔离环境')
    path = output(prefix + ['wslpath', '-a', str(root)]) if prefix else str(root)
    if ',' in path or not path:
        return
    name = 'codeatlas-' + run['run_id']
    command = docker + ['create', '--pull=never', '--name', name, *POLICY,
                        '--mount', f'type=bind,src={path},dst=/repo,readonly',
                        '--entrypoint=/usr/bin/env', image, '-i', 'HOME=/tmp',
                        'PATH=/usr/local/bin:/usr/bin:/bin', 'PYTEST_DISABLE_PLUGIN_AUTOLOAD=1',
                        'python', '-I', '-B', '/worker.py', run['framework'], run['project'],
                        run['test_id']]
    try:
        output(command)
        run['reason'] = '沙箱启动或隔离自检失败'
        code, raw, overflow = capture(docker + ['start', '-a', name])
        run['exit_code'] = code if not overflow else None
        try:
            del run['reason']
            decode(raw, graph, run)
        except (ValueError, TypeError, KeyError, RecursionError):
            if 'checks' in run:
                run.update(status='error', truncated=True, reason='未收到完整有效的事件流')
            else:
                run.update(reason='沙箱启动或隔离自检失败')
        if code is None or overflow:
            run.update(status='timeout' if code is None else 'output_limit', truncated=True,
                       reason=f'超过 {TIMEOUT} 秒' if code is None else '输出超过 1 MiB')
    finally:
        try:
            run['removed'] = output(docker + ['rm', '-f', name]) == name
        except (OSError, subprocess.SubprocessError):
            run['removed'] = False
        if not run['removed']:
            graph['warnings'].append('无法确认清理状态：' + name)


def replay(root, graph, enabled=True):
    if graph['runs'] or graph['events']:
        raise ValueError('禁止叠加其他运行的记录')
    graph['execution_enabled'] = enabled
    run_test(root, graph, choose(graph), enabled=enabled)


def run_test(root, graph, test, *, enabled=True, feature=None):
    key = uuid4().hex
    run = dict(run_id=key, snapshot_id=graph['snapshot_id'], scenario_id=key + '/1',
               status='not_run', truncated=False, exit_code=None,
               scope='sys.monitoring · 测试函数及其调用期间的项目主线程，不含收集、其他线程及子进程',
               **(test or {}))
    if feature:
        run.update(feature_id=feature['feature_id'], trigger=feature['trigger'])
    graph['runs'].append(run)
    if not enabled or not test:
        run['reason'] = '已停用隔离执行' if not enabled else '未发现可定位的同步测试'
        return
    if any(p not in graph['sources'] for p in graph['dependencies']):
        run['reason'] = '依赖清单不完整'
        return
    # 重新核对挂载目录，不信任外部提供的测试编号或文件位置。
    sources, files, deps, _ = inventory(root, '://' in graph['source'])
    if (files != graph['files'] or sources != graph['sources'] or deps != graph['dependencies']
            or test not in (t for _, t in candidates(dict(sources=sources, files=files)))):
        run['reason'] = '快照已变化，请重新导入'
        return
    try:
        execute(root, graph, run)
    except (OSError, ValueError, subprocess.SubprocessError):
        # 保留最近一个准备步骤的失败原因，绝不在宿主机重试。
        run.setdefault('reason', '隔离执行器启动异常，请检查 Docker 和 gVisor')
        return
