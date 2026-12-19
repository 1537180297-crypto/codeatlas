import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from graph import scan

HERE = Path(__file__).resolve().parent


def github(url):
    match = re.fullmatch(r'https://github\.com/([\w-]+)/([\w.-]+)/?', url, re.ASCII)
    if not match or not match[2].removesuffix('.git').strip('.'):
        raise ValueError('请输入 https://github.com/owner/repo')
    return f'https://github.com/{match[1]}/{match[2].removesuffix(".git")}.git'


def analyze(source, entry=None):
    with TemporaryDirectory() as tmp:
        if '://' in source:
            url = github(source)
            if entry:
                raise ValueError('远程仓库仅支持静态分析')
            root = Path(tmp) / 'repo'
            subprocess.run(['git', 'clone', '--depth=1', '--no-tags', '--', url, root],
                           check=True, timeout=180)
            revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root,
                                               text=True).strip()
        else:
            root = Path(source).resolve()
            if not root.is_dir():
                raise ValueError('找不到项目目录')
            revision = None
        graph = scan(root)
        graph.update(source=source, revision=revision)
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
    cli = argparse.ArgumentParser(description='CodeAtlas v0.1')
    cli.add_argument('source', help='GitHub URL 或本地项目目录')
    cli.add_argument('--trace-trusted', metavar='ENTRY', help='在本机执行可信 Python 脚本，无沙箱')
    cli.add_argument('--out', default='.')
    args = cli.parse_args()
    out = Path(args.out)
    try:
        graph = analyze(args.source, args.trace_trusted)
    except (ValueError, subprocess.SubprocessError, OSError) as exc:
        cli.error(str(exc))
    out.mkdir(parents=True, exist_ok=True)
    data = json.dumps(graph, ensure_ascii=False)
    (out / 'atlas.json').write_text(data, 'utf8')
    template = (HERE / 'viewer.html').read_text('utf8')
    page = out / 'atlas.html'
    page.write_text(template.replace('__DATA__', data.replace('<', r'\u003c')), 'utf8')
    print(graph['languages'], {k: len(graph[k]) for k in ('nodes','edges','events','warnings')})
    print(page.resolve())


if __name__ == '__main__':
    main()
