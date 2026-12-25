"""本机导入入口。只接受公开仓库根链接，不开放本地文件、命令或 Docker 参数。"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from uuid import uuid4

from atlas import analyze, github, HERE
from report import export, render
from coverage_check import check_feature
from guide import prune_walkthrough_cache
from reader import profiles, respond

STORE = HERE / 'reports' / 'web'
ADDRESS = '127.0.0.1:8765'
BUSY = Lock()
ASKING = Lock()
CACHE_WAIT_SECONDS = 5.0
UNSAVED_CACHE = {}
UNSAVED_LOCK = Lock()
UNSAVED_TTL = 600
UNSAVED_CAPACITY = 16
TRANSIENT_RESULT_KEYS = ('stamp', 'content', 'cached', 'offline_exported', 'cache_warning', 'save_token')


def _prune_unsaved_locked(now):
    for tok in list(UNSAVED_CACHE):
        if UNSAVED_CACHE[tok][0] <= now:
            del UNSAVED_CACHE[tok]


def store_unsaved_result(key, expected_snapshot, mode, result):
    """缓存尚未落盘的已付费模型回答（服务端托管令牌，防止客户端伪造任意写入）。"""
    entry = {k: v for k, v in result.items() if k not in TRANSIENT_RESULT_KEYS}
    with UNSAVED_LOCK:
        now = monotonic()
        _prune_unsaved_locked(now)
        while len(UNSAVED_CACHE) >= UNSAVED_CAPACITY:
            del UNSAVED_CACHE[next(iter(UNSAVED_CACHE))]
        tok = token_urlsafe(24)
        UNSAVED_CACHE[tok] = (now + UNSAVED_TTL, key, expected_snapshot, mode, entry)
        return tok


def lookup_unsaved_result(token):
    with UNSAVED_LOCK:
        now = monotonic()
        _prune_unsaved_locked(now)
        rec = UNSAVED_CACHE.get(token)
        return rec[1:] if rec else None


def drop_unsaved_result(token):
    with UNSAVED_LOCK:
        UNSAVED_CACHE.pop(token, None)


def write_summary(out, graph):
    runs = graph['runs']
    run = runs[-1] if runs else {}
    label = graph.get('label') or graph.get('sample') or graph['source'].removeprefix('https://github.com/')
    summary = dict(key=out.name, label=label, run_count=len(runs),
                   revision=graph['revision'], status='pending' if graph.get('pending') else run.get('status', 'static'),
                   framework=run.get('framework'), count=len(graph['events']),
                   run_id=run.get('run_id'), truncated=run.get('truncated'))
    temp = out/'summary.tmp'
    temp.write_text(json.dumps(summary), 'utf8')
    temp.replace(out/'summary.json')


def publish(key, graph):
    out = STORE/key
    export(graph, out)
    write_summary(out, graph)


def persist_ai_cache(key, expected_snapshot, mode, result):
    """在模型完成后有界获取 BUSY，重读最新 atlas.json 仅合并目标缓存字段，绝不覆盖并发 /check 结果。"""
    if not BUSY.acquire(timeout=CACHE_WAIT_SECONDS):
        return False, False, '后台任务正忙，本次回答仅保留在内存中、尚未写入本地磁盘缓存，请稍后点击保存（无需重调模型）。'
    try:
        out = STORE/key
        page = out/'atlas.json'
        if not page.is_file():
            return False, False, '报告文件不存在，未写入缓存。'
        latest = json.loads(page.read_bytes())
        if latest.get('snapshot_id') != expected_snapshot or latest.get('pending'):
            return False, False, '报告快照已变化或仍在导入中，本次结果已返回但未覆盖磁盘缓存。'
        if mode == 'walkthrough':
            valid_pairs = {(r.get('run_id'), r.get('scenario_id')) for r in latest.get('runs', [])}
            for rr in result.get('resolved_runs') or []:
                if (rr.get('run_id'), rr.get('scenario_id')) not in valid_pairs:
                    return False, False, '关联运行已失效，本次结果已返回但未写入磁盘缓存。'
            cache = dict(latest.get('walkthroughs') or {})
            entry = {k: v for k, v in result.items() if k not in TRANSIENT_RESULT_KEYS}
            cache[result['cache_key']] = entry
            latest['walkthroughs'] = prune_walkthrough_cache(cache, keep_key=result['cache_key'])
        else:
            cache = dict(latest.get('guides') or {})
            entry = {k: v for k, v in result.items() if k not in TRANSIENT_RESULT_KEYS}
            cache[result['profile']] = entry
            latest['guides'] = cache
        # 以 atlas.json 作为权威数据源先落盘，再渲染离线 atlas.html；两者独立汇报状态。
        data = json.dumps(latest, ensure_ascii=False)
        tmp_json = out / (uuid4().hex + '.tmp')
        tmp_json.write_text(data, 'utf8')
        tmp_json.replace(page)
        try:
            tmp_html = out / (uuid4().hex + '.tmp')
            tmp_html.write_text(render(data), 'utf8')
            tmp_html.replace(out/'atlas.html')
            write_summary(out, latest)
            return True, True, ''
        except OSError:
            return True, False, '回答已保存至 atlas.json，但离线 HTML 导出失败，可点击「重新导出离线页面」恢复离线文件。'
    except (OSError, ValueError, KeyError):
        return False, False, '回答已生成，但写入本地缓存失败，请稍后重试保存。'
    finally:
        BUSY.release()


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
            result = respond(graph, data, preview, report_key=key)
            if (not preview and isinstance(data, dict)
                    and data.get('mode') in ('guide', 'walkthrough')
                    and isinstance(result, dict)):
                if result.get('status') == 'complete':
                    cached, offline_ok, warn = persist_ai_cache(key, graph['snapshot_id'], data['mode'], result)
                    result['cached'] = cached
                    result['offline_exported'] = offline_ok
                    if not cached:
                        result['save_token'] = store_unsaved_result(key, graph['snapshot_id'], data['mode'], result)
                    if warn:
                        result['cache_warning'] = warn
                elif result.get('status') == 'incomplete':
                    result['cached'] = False
                    result['offline_exported'] = False
                    result['cache_warning'] = '本次讲解结果不完整（有效步骤不足 3 步），仅在当前页面展示、未写入本地缓存。'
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

    def _read_small_json_dict(self, max_bytes=512):
        try:
            size = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            self.drain()
            raise ValueError('请求长度无效')
        if not 0 < size <= max_bytes:
            self.drain()
            raise ValueError('请求体为空或过长')
        try:
            body = json.loads(self.rfile.read(size))
        except ValueError:
            raise ValueError('请求正文不是有效 JSON')
        if not isinstance(body, dict):
            raise ValueError('请求正文必须为 JSON 对象')
        return body

    def do_POST(self):
        qa = re.fullmatch(r'/report/([a-z0-9-]{1,48})/(preview|ask)', self.path)
        check = re.fullmatch(r'/report/([a-z0-9-]{1,48})/check', self.path)
        reexport = re.fullmatch(r'/report/([a-z0-9-]{1,48})/export', self.path)
        save_pending = re.fullmatch(r'/report/([a-z0-9-]{1,48})/save', self.path)
        if (self.headers.get('Host') != ADDRESS or self.headers.get('Origin') != 'http://' + ADDRESS
                or (self.path != '/import' and not check and not qa and not reexport and not save_pending)
                or self.headers.get_content_type() != 'application/json'):
            self.drain()
            return self.send_error(403)
        if qa:
            return self.answer(qa[1], qa[2] == 'preview')
        if save_pending:
            try:
                body = self._read_small_json_dict(512)
                if not set(body).issubset({'save_token', 'snapshot_id'}):
                    raise ValueError('保存请求包含不支持的字段')
                tok = body.get('save_token')
                if not isinstance(tok, str) or not tok.strip():
                    raise ValueError('缺少有效的保存令牌')
                req_snap = body.get('snapshot_id')
                if req_snap is not None and (not isinstance(req_snap, str) or not req_snap):
                    raise ValueError('快照编号无效')
            except ValueError as exc:
                return self.send({'error': str(exc)}, status=400)
            rec = lookup_unsaved_result(tok)
            if not rec:
                return self.send({'error': '待保存的回答已过期或已保存'}, status=400)
            rec_key, rec_snap, rec_mode, rec_entry = rec
            if rec_key != save_pending[1] or (req_snap is not None and req_snap != rec_snap):
                return self.send({'error': '保存令牌与当前报告或快照不匹配'}, status=400)
            cached, offline_ok, warn = persist_ai_cache(rec_key, rec_snap, rec_mode, rec_entry)
            if cached:
                drop_unsaved_result(tok)
                resp = dict(saved=True, cached=True, offline_exported=offline_ok,
                            mode=rec_mode, cache_key=rec_entry.get('cache_key'))
                if warn:
                    resp['cache_warning'] = warn
                return self.send(resp)
            if '正忙' in warn:
                return self.send({'error': '后台仍忙，回答仍保留在内存中，请稍后重试保存'}, status=409)
            drop_unsaved_result(tok)
            return self.send({'error': warn or '保存失败'}, status=400)
        if reexport:
            try:
                body = self._read_small_json_dict(512)
                if not set(body).issubset({'snapshot_id'}):
                    raise ValueError('导出请求仅允许空对象或 snapshot_id')
                req_snap = body.get('snapshot_id')
                if req_snap is not None and (not isinstance(req_snap, str) or not req_snap):
                    raise ValueError('快照编号无效')
            except ValueError as exc:
                return self.send({'error': str(exc)}, status=400)
            if not BUSY.acquire(timeout=CACHE_WAIT_SECONDS):
                return self.send({'error': '后台正忙，请稍后重试导出'}, status=409)
            try:
                page = STORE/reexport[1]/'atlas.json'
                if not page.is_file():
                    return self.send({'error': '报告不存在'}, status=404)
                graph = json.loads(page.read_bytes())
                if req_snap is not None and graph.get('snapshot_id') != req_snap:
                    return self.send({'error': '快照已变化，请刷新报告后再导出'}, status=400)
                publish(reexport[1], graph)
                return self.send({'exported': True, 'snapshot_id': graph.get('snapshot_id')})
            except ValueError:
                return self.send({'error': '报告数据格式无效，无法导出'}, status=400)
            except OSError as exc:
                print('离线报告导出失败', reexport[1], type(exc).__name__, flush=True)
                return self.send({'error': '离线报告导出失败，请检查本地报告目录权限'}, status=500)
            finally:
                BUSY.release()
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
