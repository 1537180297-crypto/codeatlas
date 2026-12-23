import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from snapshot import download, github, snapshot
from report import export
from runner import replay

HERE = Path(__file__).resolve().parent


def analyze(source, entry=None, *, revision=None, static=False, on_snapshot=None):
    with TemporaryDirectory() as tmp:
        if '://' in source:
            if entry:
                raise ValueError('禁止在宿主机执行远程仓库')
            root = Path(tmp) / 'repo'
            sha, skipped = download(source, revision, root)
            graph = snapshot(root, source, sha, skipped)
            if on_snapshot:
                on_snapshot(graph)
            replay(root, graph, enabled=not static)
            return graph
        if revision or (static and entry):
            raise ValueError('本地目录不接受提交号，静态模式不执行脚本')
        root = Path(source).resolve()
        if not root.is_dir():
            raise ValueError('找不到项目目录')
        graph = snapshot(root, source)
        if entry:
            script = (root / entry).resolve()
            if not script.is_relative_to(root) or script.suffix != '.py' or not script.is_file():
                raise ValueError('请指定项目内的 .py 文件')
            log = Path(tmp) / 'events'
            try:
                result = subprocess.run([sys.executable, '-I', HERE / 'trace_local.py', script, log],
                                        input=json.dumps(graph).encode(), cwd=root, timeout=30)
                if result.returncode:
                    graph['warnings'].append(f'脚本退出码 {result.returncode}')
            except subprocess.TimeoutExpired:
                graph['warnings'].append('运行超过 30 秒，轨迹可能不完整')
            if log.exists():
                for row in log.read_text('utf8').splitlines():
                    try:
                        graph['events'].append(json.loads(row))
                    except json.JSONDecodeError:
                        graph['warnings'].append('轨迹写入中断')
        return graph


def main():
    cli = argparse.ArgumentParser(description='CodeAtlas · B 阶段')
    cli.add_argument('source', help='GitHub URL 或本地项目目录')
    cli.add_argument('--trace-trusted', metavar='ENTRY', help='在本机执行可信 Python 脚本，无沙箱')
    cli.add_argument('--out', default='.')
    cli.add_argument('--revision', help='GitHub 的完整 40 位提交号')
    cli.add_argument('--static', action='store_true', help='停用隔离执行')
    args = cli.parse_args()
    out = Path(args.out)
    try:
        graph = analyze(args.source, args.trace_trusted, revision=args.revision,
                        static=args.static, on_snapshot=lambda g: export(g, out))
        page = export(graph, out)
        for run in graph['runs']:
            print(graph['revision'], run.get('test_id', ''), run['status'],
                  run['exit_code'], run.get('reason', ''))
    except (ValueError, subprocess.SubprocessError, OSError) as exc:
        cli.error(str(exc))
    print(graph['languages'], {k: len(graph[k]) for k in ('nodes','edges','events','warnings')})
    print(page.resolve())


if __name__ == '__main__':
    main()
