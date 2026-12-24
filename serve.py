"""本机导入入口。只接受公开仓库根链接，不开放本地文件、命令或 Docker 参数。"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
from threading import Lock
from uuid import uuid4

from atlas import analyze, github, HERE
from report import export, render
from coverage_check import check_feature
from reader import profiles, respond

STORE = HERE / 'reports' / 'web'
ADDRESS = '127.0.0.1:8765'
BUSY = Lock()
ASKING = Lock()


def publish(key, graph):
    out = STORE/key
    export(graph, out)
    runs = graph['runs']
    run = runs[-1] if runs else {}
    label = graph.get('label') or graph.get('sample') or graph['source'].removeprefix('https://github.com/')
    summary = dict(key=key, label=label, run_count=len(runs),
                   revision=graph['revision'], status='pending' if graph.get('pending') else run.get('status', 'static'),
                   framework=run.get('framework'), count=len(graph['events']),
                   run_id=run.get('run_id'), truncated=run.get('truncated'))
    temp = out/'summary.tmp'
    temp.write_text(json.dumps(summary), 'utf8')
    temp.replace(out/'summary.json')


def finish_interrupted(key):
    """从已落盘的版本恢复，避免把执行中途写入的半条记录当成结果。"""
    page = STORE/key/'atlas.json'
    if not page.is_file():
        return
    graph = json.loads(page.read_bytes())
    if graph.pop('pending', False):
        graph['warnings'].append('导入中断，未收到完整测试结果。已保留静态快照，可重新导入。')
        graph['execution_enabled'] = False
    # 终态 JSON 可能已写入，但导出 HTML 或更新摘要时失败。
    publish(key, graph)


def recover_pending():
    # 成功绑定端口后、接收请求前执行，此时没有进行中的导入。
    for folder in STORE.glob('*/'):
        if not (folder/'atlas.json').is_file():
            continue
        summary = folder/'summary.json'
        try:
            if not summary.exists() or json.loads(summary.read_bytes())['status'] == 'pending':
                finish_interrupted(folder.name)
        except (OSError, ValueError, KeyError) as exc:
            print('无法恢复报告', folder.name, exc, flush=True)


class Handler(BaseHTTPRequestHandler):
    def send(self, body, kind='application/json', status=200):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get('Host') != ADDRESS:
            return self.send_error(403)
        if self.path == '/':
            return self.send((HERE/'import.html').read_bytes(), 'text/html')
        if self.path == '/models':
            return self.send(profiles())
        if self.path == '/history':
            rows = sorted(STORE.glob('*/summary.json'), key=lambda f: f.stat().st_mtime, reverse=True)
            return self.send([json.loads(f.read_bytes()) for f in rows])
        match = re.fullmatch(r'/report/([a-z0-9-]{1,48})/atlas\.(html|json)', self.path)
        if match:
            page = STORE/match[1]/'atlas.json'
            if page.is_file():
                # 历史记录保留当时的源码和事件，网页统一用当前查看器渲染。
                if match[2] == 'html':
                    return self.send(render(page.read_text('utf8')).encode(), 'text/html')
                return self.send(page.read_bytes())
        self.send_error(404)

    def drain(self):
        # 提前拒绝 POST 时读掉少量未读请求体，避免 Windows 关连接触发 TCP RST 导致客户端收不到错误响应。
        try:
            size = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            return
        if 0 < size <= 65536:
            self.rfile.read(size)

    def answer(self, key, preview):
        if not preview and not ASKING.acquire(False):
            self.drain()
            return self.send({'error': '已有问答进行中，请稍后再试'}, status=409)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 16384:
                self.drain()
                raise ValueError('问答请求为空或过长')
            data = json.loads(self.rfile.read(size))
            graph = json.loads((STORE/key/'atlas.json').read_bytes())
            result = respond(graph, data, preview)
        except ValueError as exc:
            return self.send({'error': str(exc)}, status=400)
        except (KeyError, OSError, TypeError):
            return self.send({'error': '报告缺失或格式不兼容'}, status=400)
        except RuntimeError as exc:
            return self.send({'error': str(exc)}, status=502)
        finally:
            if not preview:
                ASKING.release()
        self.send(result)

    def do_POST(self):
        qa = re.fullmatch(r'/report/([a-z0-9-]{1,48})/(preview|ask)', self.path)
        check = re.fullmatch(r'/report/([a-z0-9-]{1,48})/check', self.path)
        if (self.headers.get('Host') != ADDRESS or self.headers.get('Origin') != 'http://' + ADDRESS
                or (self.path != '/import' and not check and not qa)
                or self.headers.get_content_type() != 'application/json'):
            self.drain()
            return self.send_error(403)
        if qa:
            return self.answer(qa[1], qa[2] == 'preview')
        if not BUSY.acquire(False):
            self.drain()
            return self.send({'error': '已有导入或补选正在进行，请稍后重试'}, status=409)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 512:
                self.drain()
                raise ValueError('链接过长或为空')
            source = json.loads(self.rfile.read(size))
            if check:
                key = check[1]
                page = STORE/key/'atlas.json'
                if not page.is_file() or not isinstance(source, str):
                    raise ValueError('报告或功能编号无效')
                graph = json.loads(page.read_bytes())
                before = graph['runs'][-1] if graph['runs'] else None
                note = check_feature(graph, source)
                if graph['runs'] and graph['runs'][-1] is not before:
                    publish(key, graph)
                return self.send(dict(note=note, runs=graph['runs'], events=graph['events']))
            if not isinstance(source, str):
                raise ValueError('请输入 GitHub 仓库根链接')
            github(source)
            key = uuid4().hex
            # 静态报告先供阅读。只给磁盘上的中间版本标记等待状态。
            def ready(g):
                publish(key, dict(g, pending=True))

            try:
                graph = analyze(source, on_snapshot=ready)
                publish(key, graph)
            except (ValueError, OSError):
                finish_interrupted(key)
                raise
            self.send({'key': key})
        except (ValueError, OSError) as exc:
            self.send({'error': str(exc)}, status=400)
        finally:
            BUSY.release()


if __name__ == '__main__':
    with ThreadingHTTPServer(('127.0.0.1', 8765), Handler) as server:
        recover_pending()
        print('http://' + ADDRESS, flush=True)
        import sys
        if '--open' in sys.argv:
            import webbrowser
            webbrowser.open('http://' + ADDRESS)
        server.serve_forever()
