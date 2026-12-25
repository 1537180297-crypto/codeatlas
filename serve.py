"""本机导入入口。只接受公开仓库根链接，不开放本地文件、命令或 Docker 参数。"""
from hashlib import sha256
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


def _slot_key(mode, result):
    return result.get('cache_key') if mode == 'walkthrough' else result.get('profile')


def _slot_digest(graph, mode, slot_key):
    if not isinstance(graph, dict) or not slot_key:
        return '__EMPTY__'
    bucket = graph.get('walkthroughs' if mode == 'walkthrough' else 'guides') or {}
    if not isinstance(bucket, dict) or slot_key not in bucket:
        return '__EMPTY__'
    return sha256(json.dumps(bucket[slot_key], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _prune_unsaved_locked(now):
    for tok in list(UNSAVED_CACHE):
        if UNSAVED_CACHE[tok]['expires_at'] <= now:
            del UNSAVED_CACHE[tok]


def store_unsaved_result(key, expected_snapshot, mode, result, expected_prev_digest=None):
    """缓存尚未落盘的已付费模型回答（服务端托管令牌，记录目标槽位基线版本防止旧结果覆盖新回答）。"""
    entry = {k: v for k, v in result.items() if k not in TRANSIENT_RESULT_KEYS}
    with UNSAVED_LOCK:
        now = monotonic()
        _prune_unsaved_locked(now)
        while len(UNSAVED_CACHE) >= UNSAVED_CAPACITY:
            del UNSAVED_CACHE[next(iter(UNSAVED_CACHE))]
        tok = token_urlsafe(24)
        UNSAVED_CACHE[tok] = {
            'expires_at': now + UNSAVED_TTL,
            'key': key,
            'snapshot_id': expected_snapshot,
            'mode': mode,
            'entry': entry,
            'expected_prev_digest': expected_prev_digest,
            'in_flight': False,
        }
        return tok


def claim_unsaved_result(token, report_key, req_snap=None):
    """原子领取待保存令牌，防止同一令牌并发写入两次。"""
    with UNSAVED_LOCK:
        now = monotonic()
        _prune_unsaved_locked(now)
        rec = UNSAVED_CACHE.get(token)
        if not rec:
            return 'missing', None
        if rec['key'] != report_key or (req_snap is not None and req_snap != rec['snapshot_id']):
            return 'mismatch', None
        if rec['in_flight']:
            return 'in_flight', None
        rec['in_flight'] = True
        return 'ok', dict(rec)


def release_unsaved_result(token, keep=False):
    with UNSAVED_LOCK:
        rec = UNSAVED_CACHE.get(token)
        if not rec:
            return
        if keep:
            rec['in_flight'] = False
        else:
            del UNSAVED_CACHE[token]


def validate_report_graph(graph):
    """校验报告核心结构完整性，防止损坏的 atlas.json 覆盖已有正常离线 HTML。"""
    if not isinstance(graph, dict):
        raise ValueError('报告根结构不是 JSON 对象')
    if not isinstance(graph.get('snapshot_id'), str) or not graph['snapshot_id']:
        raise ValueError('报告缺少有效的 snapshot_id')
    if not isinstance(graph.get('source'), str) or not isinstance(graph.get('revision'), str):
        raise ValueError('报告缺少仓库来源或提交版本')
    sources = graph.get('sources')
    if not isinstance(sources, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in sources.items()):
        raise ValueError('报告缺少有效的源码字典')
    for list_field in ('runs', 'events', 'nodes', 'edges'):
        items = graph.get(list_field)
        if not isinstance(items, list) or not all(isinstance(x, dict) for x in items):
            raise ValueError(f'报告缺少有效的 {list_field} 列表')
    if not all(isinstance(n.get('id'), str) and n['id'] for n in graph['nodes']):
        raise ValueError('报告 nodes 缺少有效的 id')
    return graph


def _atomic_write_text(path, text):
    """原子替换单个文本文件，失败时自动清理残留临时文件。"""
    temp = path.parent / (uuid4().hex + '.tmp')
    try:
        temp.write_text(text, 'utf8')
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def build_summary_json(key, graph):
    validate_report_graph(graph)
    runs = graph['runs']
    run = runs[-1] if runs else {}
    if not isinstance(run, dict):
        raise ValueError('报告运行记录结构无效')
    label = graph.get('label') or graph.get('sample') or graph['source'].removeprefix('https://github.com/')
    summary = dict(key=key, label=label, run_count=len(runs),
                   revision=graph['revision'], status='pending' if graph.get('pending') else run.get('status', 'static'),
                   framework=run.get('framework'), count=len(graph['events']),
                   run_id=run.get('run_id'), truncated=run.get('truncated'))
    return json.dumps(summary)


def write_summary(out, graph):
    _atomic_write_text(out / 'summary.json', build_summary_json(out.name, graph))


def export_derived_files(key, graph):
    """仅先在内存中完整校验并渲染 HTML 与 summary，无错后再原子替换派生文件，绝不重写 atlas.json。"""
    validate_report_graph(graph)
    payload_graph = dict(graph, report_key=key)
    data = json.dumps(payload_graph, ensure_ascii=False)
    html_text = render(data)
    summary_text = build_summary_json(key, payload_graph)
    out = STORE / key
    out.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(out / 'atlas.html', html_text)
    _atomic_write_text(out / 'summary.json', summary_text)


def publish(key, graph):
    validate_report_graph(graph)
    payload_graph = dict(graph, report_key=key)
    summary_text = build_summary_json(key, payload_graph)
    out = STORE / key
    export(payload_graph, out)
    _atomic_write_text(out / 'summary.json', summary_text)


def persist_ai_cache_detailed(key, expected_snapshot, mode, result, expected_prev_digest=None):
    """在模型完成后有界获取 BUSY，重读最新 atlas.json 校验版本与并发冲突，返回明确状态码。"""
    if not BUSY.acquire(timeout=CACHE_WAIT_SECONDS):
        return 'busy', False, False, '后台任务正忙，本次回答仅保留在内存中、尚未写入本地磁盘缓存，请稍后点击保存（无需重调模型）。'
    try:
        out = STORE / key
        page = out / 'atlas.json'
        if not page.is_file():
            return 'stale', False, False, '报告文件不存在，未写入缓存。'
        latest = validate_report_graph(json.loads(page.read_bytes()))
        if latest.get('snapshot_id') != expected_snapshot or latest.get('pending'):
            return 'stale', False, False, '报告快照已变化或仍在导入中，本次结果已返回但未覆盖磁盘缓存。'
        slot_k = _slot_key(mode, result)
        if not slot_k:
            return 'stale', False, False, '回答缺少有效的缓存键，未写入缓存。'
        if expected_prev_digest is not None:
            current_digest = _slot_digest(latest, mode, slot_k)
            if current_digest != expected_prev_digest:
                return 'conflict', False, False, '本地报告已存在更新的回答，已阻止旧结果覆盖新内容。'
        if mode == 'walkthrough':
            valid_pairs = {(r.get('run_id'), r.get('scenario_id')) for r in latest.get('runs', [])}
            for rr in result.get('resolved_runs') or []:
                if (rr.get('run_id'), rr.get('scenario_id')) not in valid_pairs:
                    return 'stale', False, False, '关联运行已失效，本次结果已返回但未写入磁盘缓存。'
            cache = dict(latest.get('walkthroughs') or {})
            entry = {k: v for k, v in result.items() if k not in TRANSIENT_RESULT_KEYS}
            entry['saved_revision'] = uuid4().hex
            cache[slot_k] = entry
            latest['walkthroughs'] = prune_walkthrough_cache(cache, keep_key=slot_k)
        else:
            cache = dict(latest.get('guides') or {})
            entry = {k: v for k, v in result.items() if k not in TRANSIENT_RESULT_KEYS}
            entry['saved_revision'] = uuid4().hex
            cache[slot_k] = entry
            latest['guides'] = cache
        latest['report_key'] = key
        # 先在内存中完成摘要校验和序列化，再落盘 atlas.json 与离线 HTML，避免写后才报错。
        summary_text = build_summary_json(key, latest)
        data = json.dumps(latest, ensure_ascii=False)
        _atomic_write_text(page, data)
        try:
            html_text = render(data)
            _atomic_write_text(out / 'atlas.html', html_text)
            _atomic_write_text(out / 'summary.json', summary_text)
            return 'ok', True, True, ''
        except OSError:
            return 'html_failed', True, False, '回答已保存至 atlas.json，但离线 HTML 导出失败，可点击「重新导出离线页面」恢复离线文件。'
    except OSError:
        return 'io_error', False, False, '回答已生成，但写入本地缓存失败，请稍后重试保存。'
    except (ValueError, KeyError, TypeError):
        return 'stale', False, False, '报告数据格式无效，未写入本地缓存。'
    finally:
        BUSY.release()


def persist_ai_cache(key, expected_snapshot, mode, result, expected_prev_digest=None):
    _, cached, offline_ok, warn = persist_ai_cache_detailed(
        key, expected_snapshot, mode, result, expected_prev_digest=expected_prev_digest,
    )
    return cached, offline_ok, warn


def finish_interrupted(key):
    """从已落盘的版本恢复，避免把执行中途写入的半条记录当成结果。"""
    page = STORE / key / 'atlas.json'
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
        if not (folder / 'atlas.json').is_file():
            continue
        summary = folder / 'summary.json'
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
            return self.send((HERE / 'import.html').read_bytes(), 'text/html')
        if self.path == '/models':
            return self.send(profiles())
        if self.path == '/history':
            rows = sorted(STORE.glob('*/summary.json'), key=lambda f: f.stat().st_mtime, reverse=True)
            return self.send([json.loads(f.read_bytes()) for f in rows])
        match = re.fullmatch(r'/report/([a-z0-9-]{1,48})/atlas\.(html|json)', self.path)
        if match:
            page = STORE / match[1] / 'atlas.json'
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
            graph = json.loads((STORE / key / 'atlas.json').read_bytes())
            result = respond(graph, data, preview, report_key=key)
            if (not preview and isinstance(data, dict)
                    and data.get('mode') in ('guide', 'walkthrough')
                    and isinstance(result, dict)):
                mode = data['mode']
                if result.get('status') == 'complete':
                    base_digest = _slot_digest(graph, mode, _slot_key(mode, result))
                    st, cached, offline_ok, warn = persist_ai_cache_detailed(
                        key, graph['snapshot_id'], mode, result,
                    )
                    result['cached'] = cached
                    result['offline_exported'] = offline_ok
                    if not cached and st in ('busy', 'io_error'):
                        result['save_token'] = store_unsaved_result(
                            key, graph['snapshot_id'], mode, result, expected_prev_digest=base_digest,
                        )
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

    def _parse_optional_snapshot(self, body):
        """显式传入 snapshot_id 时必须为非空字符串（拒绝 null / 空串 / 非字符串），缺省时返回 None。"""
        if 'snapshot_id' not in body:
            return None
        val = body['snapshot_id']
        if not isinstance(val, str) or not val.strip():
            raise ValueError('快照编号无效')
        return val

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
                req_snap = self._parse_optional_snapshot(body)
            except ValueError as exc:
                return self.send({'error': str(exc)}, status=400)
            claim_status, rec = claim_unsaved_result(tok, save_pending[1], req_snap)
            if claim_status == 'missing':
                return self.send({'error': '待保存的回答已过期或已保存'}, status=400)
            if claim_status == 'mismatch':
                return self.send({'error': '保存令牌与当前报告或快照不匹配'}, status=400)
            if claim_status == 'in_flight':
                return self.send({'error': '该回答正在保存中，请勿重复提交'}, status=409)
            try:
                st, cached, offline_ok, warn = persist_ai_cache_detailed(
                    rec['key'], rec['snapshot_id'], rec['mode'], rec['entry'],
                    expected_prev_digest=rec['expected_prev_digest'],
                )
            except Exception:
                release_unsaved_result(tok, keep=True)
                raise
            if st in ('ok', 'html_failed'):
                release_unsaved_result(tok, keep=False)
                resp = dict(saved=True, cached=True, offline_exported=offline_ok,
                            mode=rec['mode'], cache_key=rec['entry'].get('cache_key'))
                if warn:
                    resp['cache_warning'] = warn
                return self.send(resp)
            if st == 'busy':
                release_unsaved_result(tok, keep=True)
                return self.send({'error': '后台仍忙，回答仍保留在内存中，请稍后重试保存'}, status=409)
            if st == 'io_error':
                release_unsaved_result(tok, keep=True)
                return self.send({'error': '写入本地缓存失败，回答仍保留在内存中，请稍后重试保存'}, status=500)
            if st == 'conflict':
                release_unsaved_result(tok, keep=False)
                return self.send({'error': warn}, status=409)
            release_unsaved_result(tok, keep=False)
            return self.send({'error': warn or '保存失败'}, status=400)
        if reexport:
            try:
                body = self._read_small_json_dict(512)
                if not set(body).issubset({'snapshot_id'}):
                    raise ValueError('导出请求仅允许空对象或 snapshot_id')
                req_snap = self._parse_optional_snapshot(body)
            except ValueError as exc:
                return self.send({'error': str(exc)}, status=400)
            if not BUSY.acquire(timeout=CACHE_WAIT_SECONDS):
                return self.send({'error': '后台正忙，请稍后重试导出'}, status=409)
            try:
                page = STORE / reexport[1] / 'atlas.json'
                if not page.is_file():
                    return self.send({'error': '报告不存在'}, status=404)
                graph = validate_report_graph(json.loads(page.read_bytes()))
                if req_snap is not None and graph.get('snapshot_id') != req_snap:
                    return self.send({'error': '快照已变化，请刷新报告后再导出'}, status=400)
                export_derived_files(reexport[1], graph)
                return self.send({'exported': True, 'snapshot_id': graph.get('snapshot_id')})
            except (ValueError, KeyError, TypeError, AttributeError):
                return self.send({'error': '报告数据格式无效或已损坏，无法导出'}, status=400)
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
                page = STORE / key / 'atlas.json'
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
