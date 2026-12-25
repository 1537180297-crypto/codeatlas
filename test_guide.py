"""D3-A 项目导览与逐步讲解自动化测试，覆盖检索有效性、防泄题、凭据与并发缓存边界。"""
from copy import deepcopy
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Barrier, Event, Thread
import unittest
from unittest.mock import patch

import guide
import reader
import report
import serve


class LabelOnly:
    def __init__(self, label):
        self.label = label

    def get(self, field, default=None):
        if field != 'label':
            raise AssertionError('禁止读取样例预写答案字段: ' + str(field))
        return self.label


class IndexedStep(dict):
    def __getitem__(self, key):
        if key == 'explanation':
            raise AssertionError('不允许读取预写讲解')
        return super().__getitem__(key)

    def get(self, key, default=None):
        return self[key] if key in self else default


def load_real_report(name):
    path = Path(__file__).parent / 'reports' / 'web' / name / 'atlas.json'
    if not path.exists():
        raise unittest.SkipTest('本地未提供 ' + name)
    g = json.loads(path.read_bytes())
    for r in g.get('runs', []):
        r['example'] = LabelOnly((r.get('example') or {}).get('label'))
    for f in g.get('features', []):
        f['steps'] = [IndexedStep(s, explanation='SENTINEL_HANDWRITTEN_EXPLANATION') for s in f.get('steps', [])]
    return g


def mini_graph():
    return {
        'snapshot_id': 'repo@abc123',
        'source': 'https://github.com/example/demo',
        'revision': 'a' * 40,
        'languages': {'python': 2},
        'dependencies': ['pyproject.toml'],
        'files': {
            'README.md': {'language': 'text', 'bytes': 120},
            'src/app.py': {'language': 'python', 'bytes': 200},
            'src/helper.py': {'language': 'python', 'bytes': 120},
            'src/secret_cfg.py': {'language': 'python', 'bytes': 80},
            'src/empty.py': {'language': 'python', 'bytes': 0},
            'src/unshown_extra.py': {'language': 'python', 'bytes': 40},
        },
        'sources': {
            'README.md': '# Demo\n\n[![badge](img)]\n\n帮助用户处理字幕翻译与导出。\n',
            'src/app.py': (
                'def handle_request(flag):\n'
                '    if flag:\n'
                '        return run_translate("hello")\n'
                '    return "skip"\n'
            ),
            'src/helper.py': (
                'def run_translate(text):\n'
                '    # api_key="supersecretvalue12345"\n'
                '    token = "sk-1234567890abcdefghij"\n'
                '    return text.upper()\n'
            ),
            'src/secret_cfg.py': 'AUTH = "Bearer abcdefghijklmnopqrstuvwxyz123456"\n',
            'src/empty.py': '',
            'src/unshown_extra.py': 'x = 1\n',
        },
        'nodes': [
            {'id': 'src/app.py:1:1', 'name': 'handle_request', 'qualname': 'handle_request',
             'file': 'src/app.py', 'line': 1, 'end': 4, 'column': 1},
            {'id': 'src/helper.py:1:1', 'name': 'run_translate', 'qualname': 'run_translate',
             'file': 'src/helper.py', 'line': 1, 'end': 4, 'column': 1},
        ],
        'sites': [
            {'site_id': 'site-1', 'caller_id': 'src/app.py:1:1', 'file': 'src/app.py', 'line': 3,
             'column': 16, 'callee': 'run_translate', 'expression': 'run_translate("hello")',
             'status': 'resolved', 'candidates': ['src/helper.py:1:1'], 'evidence': 'import'},
        ],
        'edges': [
            {'source': 'src/app.py:1:1', 'target': 'src/helper.py:1:1', 'site_id': 'site-1', 'line': 3},
        ],
        'overview': {
            'entries': [{'file': 'src/app.py', 'line': 1, 'role': 'handle_request', 'node': 'src/app.py:1:1'}],
        },
        'features': [],
        'runs': [
            {'snapshot_id': 'repo@abc123', 'run_id': 'run-1', 'scenario_id': 'run-1/s1',
             'test_id': 'tests/test_translate.py::test_translate', 'status': 'passed', 'exit_code': 0, 'truncated': False},
        ],
        'events': [
            {'snapshot_id': 'repo@abc123', 'run_id': 'run-1', 'scenario_id': 'run-1/s1',
             'seq': 1, 'file': 'src/app.py', 'line': 1, 'event': 'call', 'node': 'src/app.py:1:1', 'qualname': 'handle_request', 'frame_id': 1},
            {'snapshot_id': 'repo@abc123', 'run_id': 'run-1', 'scenario_id': 'run-1/s1',
             'seq': 2, 'file': 'src/app.py', 'line': 2, 'event': 'line', 'node': 'src/app.py:1:1', 'qualname': 'handle_request', 'frame_id': 1},
            {'snapshot_id': 'repo@abc123', 'run_id': 'run-1', 'scenario_id': 'run-1/s1',
             'seq': 3, 'file': 'src/helper.py', 'line': 1, 'event': 'call', 'node': 'src/helper.py:1:1', 'qualname': 'run_translate', 'frame_id': 2, 'parent_frame_id': 1},
        ],
        'warnings': [],
    }


class RealReportRetrievalTests(unittest.TestCase):
    def test_d3a_01_02_03_subcast_guide_and_walkthrough(self):
        sub = load_real_report('3ce5be1e79ca4f9d8ceef3b92462cc81')
        gp = guide.GuidePlan(sub, 'deepseek', 'deepseek-v4-flash', 'subcast').build()
        self.assertLessEqual(len(gp.text()), guide.GUIDE_MAX_CHARS)
        cat_values = '\n'.join(gp.payload['catalog'].values())
        for must_have in ('src/lib/jobs.ts', 'translateEpisode', 'src/lib/api.ts',
                          'src/components/TranscriptPanel.tsx', 'src-tauri/src/lib.rs',
                          'crates/subcast-core/src/ops.rs', 'crates/subcast-core/src/translate.rs'):
            self.assertIn(must_have, cat_values)

        # H-07 + R3-M07: 14 种自然语言同义问法（含“整期”“整集”“批量”“汉语”“英译中”）均须命中主流程与 Rust 桥接
        for q in (
            '英语字幕怎么变成中文的？',
            '字幕翻译',
            '整期字幕翻译',
            '整期字幕怎么翻译？',
            '一整期播客的字幕是怎么翻译的？',
            '批量翻译',
            '整集字幕怎么翻成中文？',
            '播客英文字幕怎么批量翻成中文？',
            '我想把整个节目的字幕译成中文',
            '如何把一整集英文播客转成中文字幕？',
            '一键翻译整集字幕是怎么实现的？',
            '怎么把英文字幕变成汉语？',
            '整集英文字幕怎么转成汉语？',
            '英译中怎么做的？',
        ):
            wp = guide.WalkthroughPlan(sub, 'deepseek', 'deepseek-v4-flash', 'subcast').build(question=q)
            self.assertLessEqual(len(wp.text()), guide.WALKTHROUGH_MAX_CHARS)
            self.assertEqual(wp.resolved_runs, [])
            self.assertIsNotNone(wp.source_key('src/lib/jobs.ts', 401), f'{q} 缺少 translateEpisode')
            self.assertTrue(
                wp.source_key('src/lib/jobs.ts', 506) or wp.source_key('src/lib/jobs.ts', 508),
                f'{q} 缺少引擎分支',
            )
            self.assertTrue(
                any(b['command'] == 'translate_texts' and '静态推测' in b['basis'] for b in wp.bridges),
                f'{q} 缺少 translate_texts 跨语言桥接',
            )
        # 保留原重点行与跨行成员定义桥接（api.ts:253 shareTranslation -> L254 invoke("share_translation")）验证
        wp0 = guide.WalkthroughPlan(sub, 'deepseek', 'deepseek-v4-flash', 'subcast').build(
            question='英语字幕怎么变成中文的？'
        )
        for ln in (401, 409, 434, 506, 508, 535):
            self.assertIsNotNone(wp0.source_key('src/lib/jobs.ts', ln), f'缺少 jobs.ts L{ln}')
        self.assertIsNotNone(wp0.source_key('src/components/TranscriptPanel.tsx', 805))
        self.assertIsNotNone(wp0.source_key('src/lib/api.ts', 273))
        self.assertIsNotNone(wp0.source_key('src-tauri/src/lib.rs', 1295))
        self.assertIsNotNone(wp0.source_key('crates/subcast-core/src/ops.rs', 2938))
        self.assertTrue(any(b['command'] == 'share_translation' and b['from_line'] == 254 for b in wp0.bridges))
        self.assertFalse(any(b['command'] == 'download_episode' for b in wp0.bridges))

    def test_d3a_04_15_click_and_anti_leakage(self):
        cg = load_real_report('c-greet')
        gp = guide.GuidePlan(cg, 'deepseek', 'deepseek-v4-flash', 'c-greet').build()
        self.assertNotIn('SENTINEL_HANDWRITTEN_EXPLANATION', gp.text())
        self.assertNotIn('business_calls', gp.text())
        self.assertNotIn('command_exit', gp.text())

        # M-07: Click 导览文件数统计应准确覆盖源码摘要文件与依赖元数据路径
        gs = gp.summary()
        self.assertEqual(gs['files'], gs['source_files'] + gs['metadata_files'])
        self.assertGreaterEqual(gs['metadata_files'], 1)
        # H-05: 已授权文件内未展示的符号（如 pass_context）不得通过 entry_symbol 越权建立精确锚点
        dec_fkey = next(k for k, v in gp.refs.items() if k.startswith('F') and v['file'] == 'src/click/decorators.py')
        shown_nodes = {v.get('node') for v in gp.refs.values() if v.get('node')}
        unshown_dec = next(n for n in cg['nodes'] if n['file'] == 'src/click/decorators.py' and n['id'] not in shown_nodes)
        verified_unshown = guide.verify_guide(gp, {
            'purpose': {'summary': 'CLI 框架', 'refs': [dec_fkey]},
            'modules': [{'name': '装饰器', 'path': 'src/click', 'summary': '装饰器模块', 'file_refs': [dec_fkey], 'entry_ref': dec_fkey}],
            'business_features': [{
                'name': '上下文传递', 'summary': '测试未展示符号越权拦截',
                'entry_refs': [dec_fkey], 'entry_symbol': unshown_dec['name'], 'evidence_refs': [dec_fkey],
            }],
            'unknowns': [],
        }, reader.FormatError)
        bf_unshown = verified_unshown['business_features'][0]
        self.assertEqual(bf_unshown['anchor']['anchor_level'], 'file')
        self.assertIsNone(bf_unshown['anchor']['node'])
        self.assertIsNone(bf_unshown['entry_symbol'])
        self.assertTrue(any('退回文件级定位' in u for u in verified_unshown['unknowns']))

        # H-04: 真实 Click 报告中 -h 与 -H、不同静态功能（--help vs --version）绝不发生缓存键碰撞
        p_h = reader.respond(cg, dict(snapshot_id=cg['snapshot_id'], mode='walkthrough', profile='deepseek', question='-h'), True, report_key='c-greet')
        p_H = reader.respond(cg, dict(snapshot_id=cg['snapshot_id'], mode='walkthrough', profile='deepseek', question='-H'), True, report_key='c-greet')
        self.assertNotEqual(p_h['cache_key'], p_H['cache_key'])
        self.assertNotEqual(p_h['feature_key'], p_H['feature_key'])
        help_fid = next((f['feature_id'] for f in cg['features'] if f.get('trigger') == '--help'), None)
        ver_fid = next((f['feature_id'] for f in cg['features'] if f.get('trigger') == '--version'), None)
        if help_fid and ver_fid:
            p_f1 = reader.respond(cg, dict(snapshot_id=cg['snapshot_id'], mode='walkthrough', profile='deepseek', question='命令参数怎么工作', feature_ids=[help_fid]), True, report_key='c-greet')
            p_f2 = reader.respond(cg, dict(snapshot_id=cg['snapshot_id'], mode='walkthrough', profile='deepseek', question='命令参数怎么工作', feature_ids=[ver_fid]), True, report_key='c-greet')
            self.assertNotEqual(p_f1['cache_key'], p_f2['cache_key'])

        wp = guide.WalkthroughPlan(cg, 'deepseek', 'deepseek-v4-flash', 'c-greet').build(
            question='为什么加上 --help 选项就提前退出？'
        )
        self.assertEqual(len(wp.resolved_runs), 3)
        self.assertIsNotNone(wp.source_key('src/click/decorators.py', 562))
        self.assertIsNotNone(wp.source_key('src/click/decorators.py', 564))
        self.assertIsNotNone(wp.source_key('src/click/decorators.py', 573))
        self.assertIsNotNone(wp.source_key('src/click/parser.py', 367))
        for sentinel in ('SENTINEL_HANDWRITTEN_EXPLANATION', 'business_calls', 'command_exit'):
            self.assertNotIn(sentinel, wp.text())

        # b-click 自动优选只选真正命中帮助回调的运行，跳过无关参数测试
        bc = load_real_report('b-click')
        wp_bc = guide.WalkthroughPlan(bc, 'deepseek', 'deepseek-v4-flash', 'b-click').build(
            question='为什么加上 --help 选项就提前退出？'
        )
        self.assertEqual([r['test_id'] for r in wp_bc.resolved_runs],
                         ['tests/test_options.py::test_multiple_default_help'])

    def test_h06_m05_real_subcast_and_click_archive_map_contract(self):
        """H-06 + M-05: 针对真实 SubCast 与 Click 快照复现两例地图错误关联与 B#1485 事件类型偏差。"""
        # 1. SubCast 真实快照：primary_ref=jobs.ts:535，refs 同时含 ai.ts:268 调用点 -> 主调用点绝不跨函数错配
        sub = load_real_report('3ce5be1e79ca4f9d8ceef3b92462cc81')
        wp_sub = guide.WalkthroughPlan(sub, 'openkodo', 'glm-5.3', 'subcast').build(question='批量翻译')
        k_jobs535 = wp_sub.source_key('src/lib/jobs.ts', 535)
        k_jobs434 = wp_sub.source_key('src/lib/jobs.ts', 434)
        k_jobs401 = wp_sub.source_key('src/lib/jobs.ts', 401)
        self.assertIsNotNone(k_jobs535)
        ai268_site = next((k for k, v in wp_sub.refs.items() if v.get('site_id') == 'src/lib/ai.ts:268:17-268:37'), None)
        if not ai268_site:
            # 确保 ai.ts:268 存在并注册对应 site 引用
            wp_sub.window('src/lib/ai.ts', 267, 272)
            k_ai268 = wp_sub.source_key('src/lib/ai.ts', 268)
            ai268_site = 'C_TEST_AI268'
            wp_sub.refs[ai268_site] = dict(wp_sub.refs[k_ai268], site_id='src/lib/ai.ts:268:17-268:37')
        jobs535_site = next((k for k, v in wp_sub.refs.items() if v.get('site_id') == 'src/lib/jobs.ts:535:27-544:11'), None)
        ans_sub = {
            'feature_name': '双语字幕生成', 'overview': '测试真实快照地图契约',
            'steps': [
                {'role': '入口', 'title': '进入整期翻译', 'what': '进入 translateEpisode', 'why': '入口触发',
                 'kind': 'fact', 'primary_ref': k_jobs401, 'refs': [k_jobs401], 'terms': []},
                {'role': '关键判断', 'title': '检查已有翻译', 'what': '判断翻译记忆', 'why': '跳过已翻句',
                 'kind': 'fact', 'primary_ref': k_jobs434, 'refs': [k_jobs434], 'terms': []},
                {'role': '核心处理', 'title': '批量翻译调用', 'what': '在 jobs.ts:535 调用 translateBatch', 'why': '分批翻译',
                 'kind': 'fact', 'primary_ref': k_jobs535,
                 'refs': [k_jobs535, ai268_site] + ([jobs535_site] if jobs535_site else []), 'terms': []},
            ],
            'unknowns': [],
        }
        v_sub = guide.verify_walkthrough(wp_sub, ans_sub, reader.FormatError)
        st_sub = v_sub['steps'][2]
        self.assertEqual(st_sub['node_id'], 'src/lib/jobs.ts:504:9')
        self.assertNotEqual(st_sub['primary_site_id'], 'src/lib/ai.ts:268:17-268:37')
        self.assertNotEqual(st_sub['site_id'], 'src/lib/ai.ts:268:17-268:37')
        self.assertIn('src/lib/ai.ts:268:17-268:37', st_sub['related_site_ids'])
        if st_sub['primary_site_id']:
            s_obj = wp_sub.sites[st_sub['primary_site_id']]
            self.assertEqual(s_obj['file'], 'src/lib/jobs.ts')
            self.assertEqual(s_obj['line'], 535)
            self.assertEqual(s_obj['caller_id'], st_sub['node_id'])

        # 2. Click c-greet 真实快照：test_codeatlas_greet.py:41 普通测试调用绝不能进入 condition_refs；B#1485 raise 偏差被检出
        cg = load_real_report('c-greet')
        wp_cg = guide.WalkthroughPlan(cg, 'openkodo', 'glm-5.3', 'c-greet').build(question='为什么加上 --help 选项就提前退出？')
        k_dec562 = wp_cg.source_key('src/click/decorators.py', 562)
        k_dec564 = wp_cg.source_key('src/click/decorators.py', 564)
        k_test41 = wp_cg.source_key('test_codeatlas_greet.py', 41)
        self.assertIsNotNone(k_test41)
        self.assertIn('B#1485', wp_cg.refs)
        ans_cg = {
            'feature_name': '自动帮助选项', 'overview': '测试 Click 地图契约与事件类型核对',
            'steps': [
                {'role': '关键判断', 'title': '判断 value 与 resilient_parsing', 'what': '经过第 562 行条件判断', 'why': '回调入口',
                 'kind': 'fact', 'primary_ref': k_dec562, 'refs': [k_dec562], 'terms': []},
                {'role': '结果输出', 'title': '调用 ctx.exit 退出', 'what': '随后 ctx.exit() 展开调用栈（B#1485 raise、B#1503 unwind）', 'why': '立即中断',
                 'kind': 'fact', 'primary_ref': k_dec564, 'refs': [k_dec564, 'B#1485'], 'terms': []},
                {'role': '关键判断', 'title': '关闭自动帮助后的调用', 'what': '测试调用 CliRunner().invoke(greet, ["--help"])', 'why': '验证禁用分支',
                 'kind': 'fact', 'primary_ref': k_test41, 'refs': [k_test41], 'terms': []},
            ],
            'unknowns': [],
        }
        v_cg = guide.verify_walkthrough(wp_cg, ans_cg, reader.FormatError)
        # step-01 真实 if 条件应命中 condition_refs
        self.assertTrue(v_cg['steps'][0]['condition_refs'])
        # step-02 B#1485 实际是 line 而非 raise -> 降级并提示；合法事件区间 handled(B#1554-1555) 不误报
        self.assertEqual(v_cg['steps'][1]['kind'], 'hypothesis')
        self.assertTrue(any('B#1485' in u and 'raise' in u and 'line' in u for u in v_cg['unknowns']))
        self.assertEqual(
            guide._find_event_type_mismatches('异常被 handled（B#1554-1555）', {'B#1554': 'raise', 'B#1555': 'handled'}),
            [],
        )
        self.assertEqual(
            guide._find_event_type_mismatches('异常被 return（B#1554-1555）', {'B#1554': 'raise', 'B#1555': 'handled'}),
            [('B#1554-1555', 'return', 'raise/handled')],
        )
        # step-03 普通测试调用绝不进入 condition_refs
        self.assertEqual(v_cg['steps'][2]['condition_refs'], [])

        # R3-H02: 真实 Click CliRunner 装饰器调用点（testing.py:485 caller_id=399:5 != node_id=486:9）不得错配为 primary_site_id
        wp_cli = guide.WalkthroughPlan(cg, 'deepseek', 'deepseek-v4-flash', 'c-greet').build(question='CliRunner')
        c_dec485 = next((k for k, v in wp_cli.refs.items() if v.get('site_id') == 'src/click/testing.py:485:10-485:33'), None)
        self.assertIsNotNone(c_dec485)
        v_cli = guide.verify_walkthrough(wp_cli, {
            'feature_name': 'CliRunner', 'overview': '测试装饰器调用点归属',
            'steps': [{'role': '核心处理', 'title': f'步骤{i}', 'what': '装饰器求值', 'why': '入口',
                       'kind': 'fact', 'primary_ref': c_dec485, 'refs': [c_dec485], 'terms': []} for i in range(3)],
        }, reader.FormatError)
        self.assertEqual(v_cli['steps'][0]['node_id'], 'src/click/testing.py:486:9')
        self.assertIsNone(v_cli['steps'][0]['primary_site_id'])
        self.assertIsNone(v_cli['steps'][0]['site_id'])
        self.assertEqual(v_cli['steps'][0]['related_site_ids'], ['src/click/testing.py:485:10-485:33'])

        # R4-H02: 模块级无所属节点调用（_compat.py:13）不得充当 primary_site_id
        wp_compat = guide.WalkthroughPlan(cg, 'deepseek', 'deepseek-v4-flash', 'c-greet').build(question='平台兼容性')
        c_mod = next((k for k, v in wp_compat.refs.items() if v.get('site_id') == 'src/click/_compat.py:13:10-13:43'), None)
        self.assertIsNotNone(c_mod)
        v_mod = guide.verify_walkthrough(wp_compat, {
            'feature_name': '平台兼容', 'overview': '测试模块级调用归属',
            'steps': [{'role': '核心处理', 'title': f'步骤{i}', 'what': '模块初始化', 'why': '入口',
                       'kind': 'fact', 'primary_ref': c_mod, 'refs': [c_mod], 'terms': []} for i in range(3)],
        }, reader.FormatError)
        self.assertIsNone(v_mod['steps'][0]['primary_site_id'])
        self.assertEqual(v_mod['steps'][0]['related_site_ids'], ['src/click/_compat.py:13:10-13:43'])

        # R3-M01: 提示词中不得出现任何与真实 Click/SubCast 计划相交的具体短编号示例
        for plan_refs in (set(wp_sub.refs), set(wp_cg.refs)):
            for inst in (guide.GUIDE_SYSTEM, guide.WALKTHROUGH_SYSTEM):
                found_concrete = set(re.findall(r'\b(?:[SRM]\d+:L\d+|[ABC]#\d+|C\d+)\b', inst))
                self.assertEqual(found_concrete, set(), f'提示词含具体短编号示例: {found_concrete}')
                self.assertEqual(found_concrete & plan_refs, set())

    def test_d3a_11_small_and_legacy_reports(self):
        for name in ('appdirs', 'six', 'b-cache'):
            g = load_real_report(name)
            gp = guide.GuidePlan(g, 'deepseek', 'deepseek-v4-flash', name).build()
            self.assertLessEqual(len(gp.text()), guide.GUIDE_MAX_CHARS)
            self.assertTrue(gp.refs)
            wp = guide.WalkthroughPlan(g, 'deepseek', 'deepseek-v4-flash', name).build(question='主入口怎么工作？')
            self.assertTrue(wp.refs)
            if name == 'b-cache':
                # 无 run_id/scenario_id 的可信本地事件不能伪造成 A# 事件
                self.assertEqual(wp.resolved_runs, [])
                self.assertEqual(wp.payload['runs'], {})


class GuideVerificationAndSecurityTests(unittest.TestCase):
    def setUp(self):
        self.g = mini_graph()
        self.complete = self.enterContext(patch('reader.complete'))
        self.enterContext(patch.dict(reader.PENDING, clear=True))

    def test_d3a_05_06_ticket_binding_report_model_runs(self):
        req = dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek')
        prev = reader.respond(self.g, req, True, report_key='b-click')
        # 同快照不同 report_key 必须拒绝且 0 模型调用
        with self.assertRaisesRegex(ValueError, '已变化'):
            reader.respond(self.g, dict(req, stamp=prev['stamp']), False, report_key='b-first')
        # 切换模型必须拒绝且 0 模型调用
        prev2 = reader.respond(self.g, req, True, report_key='b-click')
        with self.assertRaisesRegex(ValueError, '已变化'):
            reader.respond(self.g, dict(req, profile='openkodo', stamp=prev2['stamp']), False, report_key='b-click')
        # walkthrough 修改问题或运行后必须拒绝
        wreq = dict(snapshot_id=self.g['snapshot_id'], mode='walkthrough', profile='deepseek', question='字幕翻译流程')
        wprev = reader.respond(self.g, wreq, True, report_key='demo')
        with self.assertRaisesRegex(ValueError, '已变化'):
            reader.respond(self.g, dict(wreq, question='另一个问题', stamp=wprev['stamp']), False, report_key='demo')
        wprev2 = reader.respond(self.g, wreq, True, report_key='demo')
        with self.assertRaisesRegex(ValueError, '已变化'):
            reader.respond(self.g, dict(wreq, runs=[], stamp=wprev2['stamp']), False, report_key='demo')
        self.complete.assert_not_called()

    def test_d3a_07_verify_guide_blocks_unshown_and_garbage(self):
        plan = guide.GuidePlan(self.g, 'deepseek', 'deepseek-v4-flash', 'demo').build()
        # 故意把 unshown_extra.py 从 plan.refs 移出，验证即便文件在 graph['sources'] 内也不得引用
        for k in [k for k, v in plan.refs.items() if v.get('file') == 'src/unshown_extra.py']:
            del plan.refs[k]
        app_key = next(k for k, v in plan.refs.items() if v.get('file') == 'src/app.py' and k.startswith('F'))
        empty_key = next(k for k, v in plan.refs.items() if v.get('file') == 'src/empty.py' and k.startswith('F'))
        readme_key = next(k for k in plan.refs if k.startswith('R1:L'))

        answer = {
            'purpose': {'summary': '演示字幕翻译与处理。', 'refs': [readme_key, 'R1:L999']},
            'modules': [
                {'name': '核心模块', 'path': 'src', 'summary': '主处理', 'file_refs': [app_key], 'entry_ref': app_key},
                {'name': '幻觉模块', 'path': 'src', 'summary': '未展示', 'file_refs': ['F999'], 'entry_ref': 'F999'},
            ],
            'business_features': [
                {'name': '--accent', 'summary': 'CSS噪声', 'entry_refs': [app_key]},
                {'name': '${ep.title}', 'summary': '模板噪声', 'entry_refs': [app_key]},
                {'name': '自动帮助选项（--help）', 'summary': '显示帮助并退出', 'keywords': ['--help', '帮助'],
                 'entry_refs': [app_key], 'entry_symbol': 'handle_request', 'evidence_refs': [readme_key]},
                {'name': '空文件边界测试', 'summary': '文件级锚点', 'entry_refs': [empty_key]},
            ],
            'unknowns': [],
        }
        verified = guide.verify_guide(plan, answer, reader.FormatError)
        self.assertEqual(len(verified['modules']), 1)
        self.assertEqual(len(verified['business_features']), 2)
        bf_help = verified['business_features'][0]
        self.assertEqual(bf_help['anchor']['anchor_level'], 'symbol')
        self.assertEqual(bf_help['anchor']['node'], 'src/app.py:1:1')
        self.assertTrue(bf_help['feature_key'].startswith('bf_'))
        # 空文件不能伪造 line=1
        bf_empty = verified['business_features'][1]
        self.assertEqual(bf_empty['anchor']['anchor_level'], 'file')
        self.assertIsNone(bf_empty['anchor']['line'])
        self.assertTrue(any('幻觉模块' in u for u in verified['unknowns']))

    def test_d3a_12_redaction_map_contract_and_var_downgrade(self):
        # 脱敏在预览签发前生效
        wreq = dict(snapshot_id=self.g['snapshot_id'], mode='walkthrough', profile='deepseek', question='翻译')
        prev = reader.respond(self.g, wreq, True, report_key='demo')
        self.assertNotIn('sk-1234567890abcdefghij', prev['content'])
        self.assertNotIn('supersecretvalue12345', prev['content'])
        self.assertIn('[已脱敏密钥]', prev['content'])
        self.assertIn('[已脱敏]', prev['content'])

        # 验证 D3-B 地图契约字段 + 未采集变量值声明保守降级为 hypothesis + 3 步完整校验
        parsed = json.loads(prev['content'])
        app_l1 = next(k for part in parsed['sources'].values() if part['file'] == 'src/app.py'
                      for k in part['lines'] if k.endswith(':L1'))
        app_l2 = next(k for part in parsed['sources'].values() if part['file'] == 'src/app.py'
                      for k in part['lines'] if k.endswith(':L2'))
        app_l3 = next(k for part in parsed['sources'].values() if part['file'] == 'src/app.py'
                      for k in part['lines'] if k.endswith(':L3'))
        site_key = next(iter(parsed['sites']))
        ev_key = next(iter(parsed['runs']['A']['events']))
        self.complete.return_value = {
            'feature_name': '字幕翻译流程',
            'overview': '从 handle_request 判断后调用 run_translate。',
            'steps': [
                {
                    'role': '入口',
                    'title': '进入请求处理函数',
                    'what': '定义 handle_request 接收 flag 参数。',
                    'why': '作为业务主入口。',
                    'terms': [],
                    'kind': 'fact',
                    'primary_ref': app_l1,
                    'refs': [app_l1, ev_key],
                },
                {
                    'role': '关键判断',
                    'title': '判断开关后进入翻译',
                    'what': '运行时 flag 为真，因此调用 run_translate。',
                    'why': '由 handle_request 入口触发。',
                    'terms': [{'term': '回调', 'meaning': '结合源码说明的术语'}],
                    'kind': 'fact',
                    'primary_ref': app_l2,
                    'refs': [app_l2, site_key, ev_key],
                },
                {
                    'role': '核心处理',
                    'title': '派发到翻译执行器',
                    'what': '在 L3 调用 run_translate 处理文本。',
                    'why': '满足分支条件后执行下游调用。',
                    'terms': [],
                    'kind': 'fact',
                    'primary_ref': site_key,
                    'refs': [app_l3, site_key],
                },
            ],
            'unknowns': [],
        }
        res = reader.respond(self.g, dict(wreq, stamp=prev['stamp']), False, report_key='demo')
        self.assertEqual(res['status'], 'complete')
        step_cond = res['steps'][1]
        self.assertEqual(step_cond['step_id'], 'step-02')
        self.assertEqual(step_cond['primary_ref']['file'], 'src/app.py')
        self.assertEqual(step_cond['primary_ref']['line'], 2)
        self.assertEqual(step_cond['node_id'], 'src/app.py:1:1')
        # H-06: L2 本身不是调用点，site-1 位于 L3，因此归入 related_site_ids 而非 primary_site_id
        self.assertIsNone(step_cond['primary_site_id'])
        self.assertIsNone(step_cond['site_id'])
        self.assertEqual(step_cond['related_site_ids'], ['site-1'])
        self.assertTrue(step_cond['condition_refs'])
        self.assertEqual(step_cond['kind'], 'hypothesis')  # 变量取值声明保守降级
        self.assertEqual(step_cond['evidence_note'], '已核验事件位置，变量值未采集')
        self.assertEqual(step_cond['terms'][0]['term'], '回调')
        # 当主引用本身就在 L3 调用点时，文件/行号/所属节点完全匹配，写入 primary_site_id
        step_call = res['steps'][2]
        self.assertEqual(step_call['primary_site_id'], 'site-1')
        self.assertEqual(step_call['site_id'], 'site-1')
        self.assertEqual(step_call['related_site_ids'], [])

    def test_h01_system_prompt_anti_leakage(self):
        """H-01 + R3-M01: 实际传给 complete() 的系统提示词（含重试提示）不得包含验收仓库答案或具体短编号示例。"""
        seen_instructions = []
        self.complete.side_effect = lambda prov, msg, inst: (seen_instructions.append(inst), {'bad': True})[1]
        gprev = reader.respond(self.g, dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek'), True, report_key='demo')
        with self.assertRaises(reader.FormatError):
            reader.respond(self.g, dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek', stamp=gprev['stamp']), False, report_key='demo')
        wprev = reader.respond(self.g, dict(snapshot_id=self.g['snapshot_id'], mode='walkthrough', profile='deepseek', question='翻译'), True, report_key='demo')
        with self.assertRaises(reader.FormatError):
            reader.respond(self.g, dict(snapshot_id=self.g['snapshot_id'], mode='walkthrough', profile='deepseek', question='翻译', stamp=wprev['stamp']), False, report_key='demo')
        self.assertEqual(len(seen_instructions), 4)
        forbidden = ('decorators.py', '562', '563', '564', 'A#774', 'A#775', 'show_help', 'value 为假',
                     'translateEpisode', 'translate_texts', 'S1:L401', 'S1:L409')
        concrete_ref_re = re.compile(r'\b(?:[SRM]\d+:L\d+|[ABC]#\d+|[FNEC]\d+)\b')
        for inst in seen_instructions:
            for tok in forbidden:
                self.assertNotIn(tok, inst, f'系统提示词泄露了验收仓库信息: {tok}')
            self.assertEqual(concrete_ref_re.findall(inst), [], f'提示词含具体短编号: {concrete_ref_re.findall(inst)}')
        self.assertEqual(guide.GUIDE_PROMPT_VERSION, 'guide-v3')
        self.assertEqual(guide.WALKTHROUGH_PROMPT_VERSION, 'walkthrough-v3')

    def test_h02_full_redaction_multiline_json_and_free_question(self):
        """H-02 + R3-H01: 多行私钥、跨行 Bearer（保持行号）、带前缀凭证、短密钥、JSON、自由问题与运行元数据全脱敏。"""
        g = deepcopy(self.g)
        g['sources']['README.md'] = (
            '# Demo\n'
            '-----BEGIN RSA PRIVATE KEY-----\n'
            'MIIEowIBAAKCAQEAsecretline1\n'
            'secretline2abcdef\n'
            '-----END RSA PRIVATE KEY-----\n'
            '第六行正常项目说明。\n'
        )
        g['sources']['package.json'] = '{\n  "name": "demo",\n  "api_key": "jsonsecretvalue987654"\n}\n'
        g['sources']['src/app.py'] = (
            'def handle_request(flag):\n'
            '    """Bearer\n'
            'abcdefghijklmnopqrst\n'
            '    """\n'
            '    OPENAI_API_KEY="prefixedsecret123456"\n'
            '    api_key="short12"\n'
            '    DEEPSEEK_API_KEY=unquotedsecret123\n'
            '    cfg = {"api_key": "inlinejsonsecret999"}\n'
            '    if flag:\n'
            '        return run_translate("hello")\n'
            '    return "skip"\n'
        )
        g['nodes'][0]['end'] = 11
        g['runs'][0]['example'] = LabelOnly('携带 sk-runlabelsecret1234567890 的运行')
        g['runs'][0]['test_id'] = 'tests/test_sk-runtestidsecret123456.py::test_translate'
        g['guides'] = {
            'deepseek': {
                'status': 'complete', 'schema_version': guide.SCHEMA_VERSION,
                'prompt_version': guide.GUIDE_PROMPT_VERSION, 'report_key': 'demo',
                'snapshot_id': g['snapshot_id'], 'guide_id': 'g1', 'profile': 'deepseek', 'model': 'deepseek-v4-flash',
                'modules': [{'name': '核心', 'path': 'src', 'summary': 'ok', 'files': ['src/app.py'], 'entry_file': 'src/app.py'}],
                'business_features': [{
                    'feature_key': 'bf_sec', 'name': '翻译功能', 'summary': '包含 sk-cardsummarysecret123456 的卡片摘要',
                    'keywords': ['翻译'], 'entry_files': ['src/app.py'], 'entry_symbol': 'handle_request',
                    'anchor': {'snapshot_id': g['snapshot_id'], 'file': 'src/app.py', 'line': 1, 'node': 'src/app.py:1:1', 'anchor_level': 'symbol'},
                }],
            }
        }
        # 1. GuidePlan 脱敏 + 行号保留（README 第 6 行仍是 R1:L6）
        gp = guide.GuidePlan(g, 'deepseek', 'deepseek-v4-flash', 'demo').build()
        gt = gp.text()
        for raw_sec in ('MIIEowIBAAKCAQEAsecretline1', 'secretline2abcdef', 'jsonsecretvalue987654'):
            self.assertNotIn(raw_sec, gt)
        self.assertIn('R1:L6', gp.payload['readme']['lines'])
        self.assertIn('第六行正常项目说明', gp.payload['readme']['lines']['R1:L6'])

        # 2. 跨行 Bearer 与多行私钥严格保持源码行数，原第 9 行 if flag: 仍精确对应 :L9；全大写常量不误脱敏
        self.assertEqual(guide.redact_sensitive('password = DEFAULT_PASSWORD\n'), 'password = DEFAULT_PASSWORD\n')
        self.assertEqual(len(guide.source_lines(g, 'src/app.py', redact=False)),
                         len(guide.source_lines(g, 'src/app.py', redact=True)))
        wprev = reader.respond(g, dict(
            snapshot_id=g['snapshot_id'], mode='walkthrough', profile='deepseek',
            question='我的sk-freequestionsecret12345为什么触发"api_key":"qjsonsecret12345"报错？',
        ), True, report_key='demo')
        wt = wprev['content']
        all_secrets = (
            'abcdefghijklmnopqrst', 'prefixedsecret123456', 'short12', 'unquotedsecret123',
            'inlinejsonsecret999', 'sk-freequestionsecret12345', 'qjsonsecret12345',
            'sk-runlabelsecret1234567890', 'sk-runtestidsecret123456',
        )
        for raw_sec in all_secrets:
            self.assertNotIn(raw_sec, wt)
        # resolved_runs.test_id 也已脱敏
        self.assertNotIn('sk-runtestidsecret123456', json.dumps(wprev['resolved_runs'], ensure_ascii=False))
        parsed = json.loads(wt)
        app_part = next(p for p in parsed['sources'].values() if p['file'] == 'src/app.py')
        l9_key = next(k for k in app_part['lines'] if k.endswith(':L9'))
        self.assertIn('if flag:', app_part['lines'][l9_key])

        # 3. 首次请求与格式重试请求均完全脱敏且与 preview 内容一致
        sent = []
        self.complete.side_effect = lambda prov, msg, inst: (sent.append(msg), {'steps': []})[1]
        bprev = reader.respond(g, dict(
            snapshot_id=g['snapshot_id'], mode='walkthrough', profile='deepseek',
            guide_profile='deepseek', business_feature_id='bf_sec',
        ), True, report_key='demo')
        self.assertNotIn('sk-cardsummarysecret123456', bprev['content'])
        with self.assertRaises(reader.FormatError):
            reader.respond(g, dict(
                snapshot_id=g['snapshot_id'], mode='walkthrough', profile='deepseek',
                guide_profile='deepseek', business_feature_id='bf_sec', stamp=bprev['stamp'],
            ), False, report_key='demo')
        self.assertEqual(len(sent), 2)
        for msg in sent:
            self.assertEqual(msg, bprev['content'])
            for raw_sec in ('prefixedsecret123456', 'short12', 'unquotedsecret123', 'sk-cardsummarysecret123456'):
                self.assertNotIn(raw_sec, msg)

    def test_h04_card_regeneration_changes_cache_key(self):
        """H-04 + R3-M02: 同一业务卡片重新生成后摘要变化，缓存键必须改变；旧版或异报告导览查回被拒绝。"""
        g = deepcopy(self.g)
        bf_base = {
            'feature_key': 'bf_same', 'name': '翻译', 'summary': '旧版摘要：仅支持单句',
            'keywords': ['翻译'], 'entry_files': ['src/app.py'], 'entry_symbol': 'handle_request',
            'anchor': {'snapshot_id': g['snapshot_id'], 'file': 'src/app.py', 'line': 1, 'node': 'src/app.py:1:1', 'anchor_level': 'symbol'},
        }
        g['guides'] = {'deepseek': {
            'status': 'complete', 'schema_version': guide.SCHEMA_VERSION,
            'prompt_version': guide.GUIDE_PROMPT_VERSION, 'report_key': 'demo',
            'snapshot_id': g['snapshot_id'], 'guide_id': 'g1', 'profile': 'deepseek', 'business_features': [bf_base],
        }}
        p1 = reader.respond(g, dict(snapshot_id=g['snapshot_id'], mode='walkthrough', profile='deepseek', guide_profile='deepseek', business_feature_id='bf_same'), True, report_key='demo')
        g['guides']['deepseek']['business_features'][0]['summary'] = '新版摘要：支持整期批量翻译与记忆回填'
        p2 = reader.respond(g, dict(snapshot_id=g['snapshot_id'], mode='walkthrough', profile='deepseek', guide_profile='deepseek', business_feature_id='bf_same'), True, report_key='demo')
        self.assertNotEqual(p1['cache_key'], p2['cache_key'])
        self.assertNotEqual(p1['fingerprint'], p2['fingerprint'])
        # R3-M02: 异报告或旧版本导览查回业务卡片必须拒绝
        with self.assertRaisesRegex(ValueError, '版本不匹配|过期'):
            guide.lookup_business_feature(g, 'deepseek', 'bf_same', report_key='other-report')
        g['guides']['deepseek']['schema_version'] = 'd3a-v1'
        with self.assertRaisesRegex(ValueError, '版本不匹配|过期'):
            guide.lookup_business_feature(g, 'deepseek', 'bf_same', report_key='demo')

    def test_h06_m04_m05_map_contract_structure_and_event_mismatch(self):
        """H-06 + M-04 + M-05: 地图契约一致性、3-7步/0模块/类型错误校验、变量与事件类型偏差降级。"""
        # 1. M-04: 0 模块、entry_refs=123 全部转为 FormatError（绝不抛 TypeError）
        gp = guide.GuidePlan(self.g, 'deepseek', 'deepseek-v4-flash', 'demo').build()
        app_f = next(k for k, v in gp.refs.items() if k.startswith('F') and v['file'] == 'src/app.py')
        with self.assertRaises(reader.FormatError):
            guide.verify_guide(gp, {
                'purpose': {'summary': 'demo', 'refs': [app_f]},
                'modules': [],
                'business_features': [{'name': '翻译', 'summary': 'ok', 'entry_refs': [app_f]}],
            }, reader.FormatError)
        for bad_ans in (
            {'purpose': {'summary': 'demo', 'refs': 123}, 'modules': [], 'business_features': []},
            {'purpose': {'summary': 'demo', 'refs': [app_f]}, 'modules': [{'name': 'm', 'summary': 's', 'file_refs': 123}], 'business_features': []},
            {'purpose': {'summary': 'demo', 'refs': [app_f]}, 'modules': [{'name': 'm', 'summary': 's', 'file_refs': [app_f]}],
             'business_features': [{'name': '翻译', 'summary': 'ok', 'entry_refs': 123}]},
        ):
            with self.assertRaises(reader.FormatError):
                guide.verify_guide(gp, bad_ans, reader.FormatError)

        # 2. H-06 + M-04 + M-05 on walkthrough
        g = deepcopy(self.g)
        g['sources']['tests/test_translate.py'] = 'def test_translate():\n    handle_request(True)\n'
        g['nodes'].append({'id': 'tests/test_translate.py:1:1', 'name': 'test_translate', 'qualname': 'test_translate',
                           'file': 'tests/test_translate.py', 'line': 1, 'end': 2, 'column': 1})
        g['sites'].append({
            'site_id': 'site-other-file', 'caller_id': 'src/helper.py:1:1', 'file': 'src/helper.py', 'line': 4,
            'column': 12, 'callee': 'text.upper', 'expression': 'text.upper()', 'status': 'unknown', 'candidates': [], 'evidence': 'attr',
        })
        wp = guide.WalkthroughPlan(g, 'deepseek', 'deepseek-v4-flash', 'demo').build(question='翻译')
        app_l1 = wp.source_key('src/app.py', 1)
        app_l2 = wp.source_key('src/app.py', 2)
        test_l2 = wp.source_key('tests/test_translate.py', 2)
        other_site_key = next(k for k, v in wp.refs.items() if v.get('site_id') == 'site-other-file')
        ev2 = 'A#2'  # 实际事件类型为 line

        # 2a. 只有 1 步应标记为 incomplete；普通测试调用不得进入 condition_refs；跨文件 site 不得进入 primary_site_id
        one_step = guide.verify_walkthrough(wp, {
            'feature_name': '测试', 'overview': 'ov',
            'steps': [{
                'role': '关键判断', 'title': '测试调用与变量误判',
                'what': '实际观测 flag=False，并在 A#2 raise 抛出异常。',
                'why': '调用入口。', 'kind': 'fact',
                'primary_ref': test_l2, 'refs': [test_l2, other_site_key, ev2], 'terms': [],
            }],
        }, reader.FormatError)
        self.assertEqual(one_step['status'], 'incomplete')
        st0 = one_step['steps'][0]
        self.assertIsNone(st0['primary_site_id'])
        self.assertIsNone(st0['site_id'])
        self.assertEqual(st0['related_site_ids'], ['site-other-file'])
        self.assertEqual(st0['condition_refs'], [])  # 绝不把普通测试调用填入 condition_refs
        self.assertEqual(st0['kind'], 'hypothesis')  # 变量取值 + 事件类型偏差双降级
        self.assertTrue(any('A#2' in u and 'raise' in u and 'line' in u for u in one_step['unknowns']))

        # 2b. 8 步应截断为最多 7 步；非法 refs/terms 类型抛 FormatError
        eight_steps = [{
            'role': '核心处理', 'title': f'步骤{i}', 'what': '执行语句', 'why': '承接上步',
            'kind': 'fact', 'primary_ref': app_l1, 'refs': [app_l1], 'terms': [],
        } for i in range(8)]
        capped = guide.verify_walkthrough(wp, {'feature_name': 't', 'overview': 'o', 'steps': eight_steps}, reader.FormatError)
        self.assertEqual(capped['status'], 'complete')
        self.assertEqual(len(capped['steps']), 7)
        self.assertTrue(any('超过 7 条' in u for u in capped['unknowns']))
        with self.assertRaises(reader.FormatError):
            guide.verify_walkthrough(wp, {'steps': [{'title': 'x', 'what': 'w', 'why': 'y', 'refs': 123}]}, reader.FormatError)
        with self.assertRaises(reader.FormatError):
            guide.verify_walkthrough(wp, {'steps': [{'title': 'x', 'what': 'w', 'why': 'y', 'refs': [app_l2], 'terms': 123}]}, reader.FormatError)

        # 2c. 源码字面量与静态条件说明（如“若 flag 为真”）不应误降级；标题/数字变量取值/中文紧邻事件/长区间/后置区间偏差精确识别
        g_cond = deepcopy(self.g)
        g_cond['sources']['src/app.py'] = (
            'def handle_request(flag):\n'
            '    match = flag\n'
            '    if match:\n'
            '        return run_translate("hello")\n'
            '    return "skip"\n'
        )
        g_cond['nodes'][0]['end'] = 5
        wp_c = guide.WalkthroughPlan(g_cond, 'deepseek', 'deepseek-v4-flash', 'demo').build(question='翻译')
        wp_c.event_types = {'B#1485': 'line', 'B#1502': 'raise', 'B#1503': 'unwind'}
        k_match_assign = wp_c.source_key('src/app.py', 2)
        k_real_if = wp_c.source_key('src/app.py', 3)
        res_m05 = guide.verify_walkthrough(wp_c, {
            'feature_name': 't', 'overview': 'o',
            'steps': [
                {'role': '关键判断', 'title': '条件说明与 match 赋值', 'what': '若 flag 为真，则执行该分支。', 'why': '依据源码条件。',
                 'kind': 'fact', 'primary_ref': k_match_assign, 'refs': [k_match_assign], 'terms': []},
                {'role': '关键判断', 'title': '实测 flag=False', 'what': '普通正文说明。', 'why': '检验标题变量声称。',
                 'kind': 'fact', 'primary_ref': k_real_if, 'refs': [k_real_if], 'terms': []},
                {'role': '核心处理', 'title': '数字变量', 'what': '实际观测 count=3 触发分支。', 'why': '检验数字取值声称。',
                 'kind': 'fact', 'primary_ref': k_real_if, 'refs': [k_real_if], 'terms': []},
                {'role': '结果输出', 'title': '中文紧邻事件偏差', 'what': '实测B#1485抛出异常。', 'why': '检验中文边界。',
                 'kind': 'fact', 'primary_ref': k_real_if, 'refs': [k_real_if], 'terms': []},
                {'role': '结果输出', 'title': '长区间合法匹配', 'what': '经过 raise B#1485-B#1502 退出。', 'why': '区间内 B#1502 确为 raise。',
                 'kind': 'fact', 'primary_ref': k_real_if, 'refs': [k_real_if], 'terms': []},
                {'role': '结果输出', 'title': '区间后置偏差', 'what': 'B#1502-B#1503 发生 call。', 'why': '检验后置区间偏差。',
                 'kind': 'fact', 'primary_ref': k_real_if, 'refs': [k_real_if], 'terms': []},
            ],
        }, reader.FormatError)
        # R3-H02: match = flag 普通赋值绝不进入 condition_refs；R3-M05: 若 flag 为真不误降级
        self.assertEqual(res_m05['steps'][0]['condition_refs'], [])
        self.assertEqual(res_m05['steps'][0]['kind'], 'fact')
        # 标题变量、数字变量、中文紧邻事件、后置区间偏差均降级
        self.assertEqual(res_m05['steps'][1]['kind'], 'hypothesis')
        self.assertTrue(res_m05['steps'][1]['condition_refs'])  # L3 真实 if
        self.assertEqual(res_m05['steps'][2]['kind'], 'hypothesis')
        self.assertEqual(res_m05['steps'][3]['kind'], 'hypothesis')
        # 长区间 raise B#1485-B#1502 不误报
        self.assertEqual(res_m05['steps'][4]['kind'], 'fact')
        # B#1502-B#1503 发生 call 正确检出并降级
        self.assertEqual(res_m05['steps'][5]['kind'], 'hypothesis')
        self.assertTrue(any('B#1485' in u and '抛出异常' in u for u in res_m05['unknowns']))
        self.assertTrue(any('B#1502-1503' in u and 'call' in u for u in res_m05['unknowns']))

    def test_m07_walkthrough_budget_enforced_with_long_run_metadata(self):
        """M-07: 超长测试名与运行原因下，最终外发载荷仍严格 <= WALKTHROUGH_MAX_CHARS。"""
        g = deepcopy(self.g)
        g['sources']['src/big.py'] = '\n'.join(f'def fn_{i}(x):\n    if x > {i}:\n        return x + {i}\n    return 0\n' for i in range(250))
        g['runs'] = [{
            'snapshot_id': g['snapshot_id'], 'run_id': f'r{i}', 'scenario_id': f'r{i}/s1',
            'test_id': 'tests/test_translate.py::' + ('very_long_test_name_' * 150) + str(i),
            'reason': '很长的运行说明_' * 300,
            'status': 'passed', 'exit_code': 0, 'truncated': False,
        } for i in range(3)]
        g['events'] = [
            {'snapshot_id': g['snapshot_id'], 'run_id': f'r{i}', 'scenario_id': f'r{i}/s1',
             'seq': 1, 'file': 'src/app.py', 'line': 2, 'event': 'line', 'node': 'src/app.py:1:1', 'qualname': 'handle_request', 'frame_id': 1}
            for i in range(3)
        ]
        wp = guide.WalkthroughPlan(g, 'deepseek', 'deepseek-v4-flash', 'demo').build(question='翻译')
        self.assertLessEqual(len(wp.text()), guide.WALKTHROUGH_MAX_CHARS)

    def test_m08_l03_verify_d3a_memory_sync_and_fingerprint(self):
        """M-08 + L-03: verify_d3a --live 不带 --persist 时同步内存图；失败步骤留诊断；输出实现唯一指纹。"""
        import verify_d3a
        g = deepcopy(self.g)
        gp = guide.GuidePlan(g, 'deepseek', 'deepseek-v4-flash', 'demo').build()
        app_f = next(k for k, v in gp.refs.items() if k.startswith('F') and v['file'] == 'src/app.py')
        readme_k = next(k for k in gp.refs if k.startswith('R1:L'))
        self.complete.return_value = {
            'purpose': {'summary': '演示项目', 'refs': [readme_k]},
            'modules': [{'name': '核心', 'path': 'src', 'summary': '主逻辑', 'file_refs': [app_f], 'entry_ref': app_f}],
            'business_features': [{'name': '字幕翻译', 'summary': '翻译字幕', 'keywords': ['翻译'], 'entry_refs': [app_f], 'entry_symbol': 'handle_request', 'evidence_refs': [readme_k]}],
            'unknowns': [],
        }
        g_rec = verify_d3a.run_step('demo', g, 'guide', 'deepseek', live=True, persist=False)
        self.assertEqual(g_rec['result']['status'], 'complete')
        self.assertIn('deepseek', g.get('guides', {}))
        bf_key = g['guides']['deepseek']['business_features'][0]['feature_key']
        # 紧接着在不写盘情况下查回业务卡片必须成功
        w_prev = verify_d3a.run_step('demo', g, 'walkthrough', 'deepseek', live=False, persist=False,
                                     extra=dict(guide_profile='deepseek', business_feature_id=bf_key))
        self.assertEqual(w_prev['status'], 'preview_only')
        # 失败步骤保留完整诊断
        self.complete.side_effect = RuntimeError('模拟上游失败')
        f_rec = verify_d3a.run_step('demo', g, 'walkthrough', 'deepseek', live=True, persist=False,
                                    extra=dict(guide_profile='deepseek', business_feature_id=bf_key))
        self.assertEqual(f_rec['status'], 'failed')
        self.assertEqual(f_rec['error_type'], 'RuntimeError')
        self.assertIn('summary', f_rec)
        self.assertEqual(len(f_rec['calls']), 1)
        self.assertFalse(f_rec['calls'][0]['ok'])
        # L-03 实现指纹
        impl = verify_d3a.collect_implementation_info()
        self.assertEqual(len(impl['implementation_fingerprint']), 64)
        self.assertIn('guide.py', impl['source_hashes'])
        self.assertIn('python_version', impl)

    def test_pending_report_blocks_guide_and_walkthrough(self):
        self.g['pending'] = True
        with self.assertRaisesRegex(ValueError, '导入测试'):
            reader.respond(self.g, dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek'), True)
        with self.assertRaisesRegex(ValueError, '导入测试'):
            reader.respond(self.g, dict(snapshot_id=self.g['snapshot_id'], mode='walkthrough', profile='deepseek', question='q'), True)

    def test_prune_walkthrough_cache_evicts_free_questions_first(self):
        cache = {}
        for i in range(10):
            cache[f'bfk_{i}'] = {'feature_key': f'bf_{i}', 'generated_at': f'2026-12-25T00:0{i}:00+00:00'}
        for i in range(5):
            cache[f'qk_{i}'] = {'feature_key': f'q_{i}', 'generated_at': f'2026-12-25T01:0{i}:00+00:00'}
        pruned = guide.prune_walkthrough_cache(cache, keep_key='qk_0')
        self.assertEqual(len(pruned), guide.MAX_CACHED_WALKTHROUGHS)
        self.assertIn('qk_0', pruned)
        self.assertTrue(all(f'bfk_{i}' in pruned for i in range(10)))


class HttpCacheAndConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.g = mini_graph()
        self.complete = self.enterContext(patch('reader.complete'))
        self.enterContext(patch.dict(reader.PENDING, clear=True))

    def _start_server(self, tmp):
        folder = Path(tmp) / 'demo'
        folder.mkdir()
        report.export(self.g, folder)
        server = serve.ThreadingHTTPServer(('127.0.0.1', 0), serve.Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread, folder

    def _post(self, server, path, data, status=200):
        conn = HTTPConnection(*server.server_address, timeout=10)
        try:
            headers = {'Host': serve.ADDRESS, 'Origin': 'http://' + serve.ADDRESS,
                       'Content-Type': 'application/json'}
            conn.request('POST', path, json.dumps(data), headers)
            res = conn.getresponse()
            self.assertEqual(res.status, status)
            return json.loads(res.read())
        finally:
            conn.close()

    def test_d3a_08_09_13_concurrent_check_busy_timeout_and_offline_html(self):
        with TemporaryDirectory() as tmp, patch.object(serve, 'STORE', Path(tmp)):
            server, thread, folder = self._start_server(tmp)
            try:
                # 1. 预览导览并测试 /check 并发修改 atlas.json 后不互相覆盖
                prev = self._post(server, '/report/demo/preview',
                                  dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek'))
                parsed = json.loads(prev['content'])
                app_key = next(k for k, v in parsed['catalog'].items() if v.startswith('src/app.py '))
                readme_key = next(iter(parsed['readme']['lines']))

                def slow_guide(profile, content, instruction):
                    # 模拟模型调用期间 /check 向磁盘写入了新运行记录
                    disk = json.loads((folder / 'atlas.json').read_bytes())
                    disk['runs'].append({
                        'snapshot_id': self.g['snapshot_id'], 'run_id': 'run-new',
                        'scenario_id': 'run-new/s1', 'test_id': 'tests/test_extra.py::test_x',
                        'status': 'passed', 'exit_code': 0, 'truncated': False,
                    })
                    (folder / 'atlas.json').write_text(json.dumps(disk), 'utf8')
                    return {
                        'purpose': {'summary': '字幕翻译工具。', 'refs': [readme_key]},
                        'modules': [{'name': '核心', 'path': 'src', 'summary': '主逻辑', 'file_refs': [app_key], 'entry_ref': app_key}],
                        'business_features': [{
                            'name': '字幕翻译', 'summary': '翻译字幕文本',
                            'keywords': ['翻译'], 'entry_refs': [app_key], 'entry_symbol': 'handle_request',
                            'evidence_refs': [readme_key],
                        }],
                        'unknowns': [],
                    }

                self.complete.side_effect = slow_guide
                res = self._post(server, '/report/demo/ask',
                                 dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek', stamp=prev['stamp']))
                self.assertTrue(res['cached'])
                self.assertTrue(res['offline_exported'])

                # 核对磁盘 atlas.json 同时保留了并发新增的 run-new 和刚缓存的 guides
                saved = json.loads((folder / 'atlas.json').read_bytes())
                self.assertEqual([r['run_id'] for r in saved['runs']], ['run-1', 'run-new'])
                self.assertIn('deepseek', saved['guides'])
                # 核对物理离线 atlas.html 包含 guide.js 且嵌入已缓存的导览
                html = (folder / 'atlas.html').read_text('utf8')
                self.assertIn('validCachedGuides', html)
                self.assertIn('字幕翻译', html)

                # 2. 通过服务端查回业务功能卡片（不信任客户端对象）并验证 BUSY 超时不丢付费回答、不重试
                bf_key = saved['guides']['deepseek']['business_features'][0]['feature_key']
                wprev = self._post(server, '/report/demo/preview', dict(
                    snapshot_id=self.g['snapshot_id'], mode='walkthrough', profile='deepseek',
                    guide_profile='deepseek', business_feature_id=bf_key, runs=['run-1'],
                ))
                wp_json = json.loads(wprev['content'])
                s_key = next(k for part in wp_json['sources'].values() for k in part['lines'])
                self.complete.reset_mock()
                self.complete.side_effect = None
                self.complete.return_value = {
                    'feature_name': '字幕翻译', 'overview': '测试讲解',
                    'steps': [
                        {'role': '入口', 'title': '入口函数', 'what': '处理请求', 'why': '入口触发',
                         'terms': [], 'kind': 'fact', 'primary_ref': s_key, 'refs': [s_key]},
                        {'role': '关键判断', 'title': '判断条件', 'what': '检查条件', 'why': '决定分支',
                         'terms': [], 'kind': 'fact', 'primary_ref': s_key, 'refs': [s_key]},
                        {'role': '结果输出', 'title': '返回结果', 'what': '返回结果', 'why': '结束调用',
                         'terms': [], 'kind': 'fact', 'primary_ref': s_key, 'refs': [s_key]},
                    ],
                    'unknowns': [],
                }
                with patch.object(serve, 'CACHE_WAIT_SECONDS', 0.05), serve.BUSY:
                    wres = self._post(server, '/report/demo/ask', dict(
                        snapshot_id=self.g['snapshot_id'], mode='walkthrough', profile='deepseek',
                        guide_profile='deepseek', business_feature_id=bf_key, runs=['run-1'],
                        stamp=wprev['stamp'],
                    ))
                self.assertEqual(wres['status'], 'complete')
                self.assertFalse(wres['cached'])
                self.assertFalse(wres['offline_exported'])
                self.assertIn('内存中', wres['cache_warning'])
                self.assertNotIn('重新导出', wres['cache_warning'])
                self.assertTrue(wres.get('save_token'))
                self.assertEqual(self.complete.call_count, 1)  # 绝不二次计费重试

                # M-01: 此时 /export 不能假装恢复内存回答，必须通过 /save（零模型调用）落盘并导出 HTML
                self.complete.reset_mock()
                exp0 = self._post(server, '/report/demo/export', {'snapshot_id': self.g['snapshot_id']})
                self.assertTrue(exp0['exported'])
                self.assertNotIn(wres['cache_key'], json.loads((folder / 'atlas.json').read_bytes()).get('walkthroughs', {}))

                # 伪造 save_token 必须被拒绝
                self._post(server, '/report/demo/save', {'save_token': 'forged', 'snapshot_id': self.g['snapshot_id']}, status=400)
                # 合法 save_token 落盘到 atlas.json 并生成离线 HTML，0 次模型调用
                saved_resp = self._post(server, '/report/demo/save', {'save_token': wres['save_token'], 'snapshot_id': self.g['snapshot_id']})
                self.assertTrue(saved_resp['saved'])
                self.assertTrue(saved_resp['cached'])
                self.assertTrue(saved_resp['offline_exported'])
                self.complete.assert_not_called()
                saved_after = json.loads((folder / 'atlas.json').read_bytes())
                self.assertIn(wres['cache_key'], saved_after.get('walkthroughs', {}))
                self.assertEqual(saved_after['walkthroughs'][wres['cache_key']]['request_target']['guide_profile'], 'deepseek')
                self.assertIn('测试讲解', (folder / 'atlas.html').read_text('utf8'))

                # M-01 场景二：atlas.json 已写入但 HTML 渲染 OSError 失败 -> cached=True, offline_exported=False, /export 可零模型恢复
                wprev2 = self._post(server, '/report/demo/preview', dict(
                    snapshot_id=self.g['snapshot_id'], mode='walkthrough', profile='deepseek',
                    question='HTML导出失败恢复测试',
                ))
                wp2_json = json.loads(wprev2['content'])
                s2_key = next(k for part in wp2_json['sources'].values() for k in part['lines'])
                self.complete.reset_mock()
                self.complete.return_value = {
                    'feature_name': 'HTML恢复测试', 'overview': '验证JSON已写HTML失败场景',
                    'steps': [
                        {'role': '入口', 'title': '步骤1', 'what': 'w1', 'why': 'y1', 'terms': [], 'kind': 'fact', 'primary_ref': s2_key, 'refs': [s2_key]},
                        {'role': '关键判断', 'title': '步骤2', 'what': 'w2', 'why': 'y2', 'terms': [], 'kind': 'fact', 'primary_ref': s2_key, 'refs': [s2_key]},
                        {'role': '结果输出', 'title': '步骤3', 'what': 'w3', 'why': 'y3', 'terms': [], 'kind': 'fact', 'primary_ref': s2_key, 'refs': [s2_key]},
                    ],
                    'unknowns': [],
                }
                with patch.object(serve, 'render', side_effect=OSError('disk html error')):
                    wres2 = self._post(server, '/report/demo/ask', dict(
                        snapshot_id=self.g['snapshot_id'], mode='walkthrough', profile='deepseek',
                        question='HTML导出失败恢复测试', stamp=wprev2['stamp'],
                    ))
                self.assertTrue(wres2['cached'])
                self.assertFalse(wres2['offline_exported'])
                self.assertNotIn('save_token', wres2)
                self.assertEqual(self.complete.call_count, 1)
                self.assertNotIn('验证JSON已写HTML失败场景', (folder / 'atlas.html').read_text('utf8'))
                # 调用 /export 即可恢复 HTML，0 次模型调用
                self.complete.reset_mock()
                exp_rec = self._post(server, '/report/demo/export', {'snapshot_id': self.g['snapshot_id']})
                self.assertTrue(exp_rec['exported'])
                self.assertIn('验证JSON已写HTML失败场景', (folder / 'atlas.html').read_text('utf8'))
                self.complete.assert_not_called()

                # L-02: /export 严格校验 JSON 正文、字段白名单、snapshot_id 与错误脱敏
                conn = HTTPConnection(*server.server_address, timeout=10)
                try:
                    headers = {'Host': serve.ADDRESS, 'Origin': 'http://' + serve.ADDRESS, 'Content-Type': 'application/json'}
                    conn.request('POST', '/report/demo/export', '{not-json', headers)
                    self.assertEqual(conn.getresponse().status, 400)
                finally:
                    conn.close()
                self._post(server, '/report/demo/export', {'extra': 'bad'}, status=400)
                self._post(server, '/report/demo/export', {'snapshot_id': 'wrong-snap'}, status=400)
                self._post(server, '/report/demo/export', {'snapshot_id': None}, status=400)
                self._post(server, '/report/demo/save', {'save_token': 'x', 'snapshot_id': None}, status=400)
                with patch.object(serve, 'export_derived_files', side_effect=OSError('/secret/disk/path/denied')):
                    err_exp = self._post(server, '/report/demo/export', {}, status=500)
                    self.assertNotIn('/secret/disk/path', err_exp['error'])
                self.complete.assert_not_called()
            finally:
                server.shutdown()
                thread.join()
                server.server_close()

    def test_r3_h03_m03_h04_save_cas_concurrency_io_retry_and_corrupt_export(self):
        """R3-H03 + R3-M03 + R3-H04: 旧令牌禁止覆盖新回答、并发令牌仅写一次、临时 IO 失败保留令牌、损坏报告不毁 HTML。"""
        with TemporaryDirectory() as tmp, patch.object(serve, 'STORE', Path(tmp)):
            server, thread, folder = self._start_server(tmp)
            try:
                prev1 = self._post(server, '/report/demo/preview',
                                   dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek'))
                parsed = json.loads(prev1['content'])
                app_key = next(k for k, v in parsed['catalog'].items() if v.startswith('src/app.py '))
                readme_key = next(iter(parsed['readme']['lines']))

                def make_guide(summary_text):
                    return {
                        'purpose': {'summary': summary_text, 'refs': [readme_key]},
                        'modules': [{'name': '核心', 'path': 'src', 'summary': '主逻辑', 'file_refs': [app_key], 'entry_ref': app_key}],
                        'business_features': [{'name': '字幕翻译', 'summary': summary_text, 'keywords': ['翻译'],
                                               'entry_refs': [app_key], 'entry_symbol': 'handle_request', 'evidence_refs': [readme_key]}],
                        'unknowns': [],
                    }

                # 1. R3-H03: 导览 A 在 BUSY 超时获得令牌；导览 B 成功落盘后，旧令牌 A 必须报 409 且绝不覆盖 B
                self.complete.return_value = make_guide('旧导览A')
                with patch.object(serve, 'CACHE_WAIT_SECONDS', 0.05), serve.BUSY:
                    res_a = self._post(server, '/report/demo/ask',
                                       dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek', stamp=prev1['stamp']))
                self.assertFalse(res_a['cached'])
                tok_a = res_a['save_token']

                prev2 = self._post(server, '/report/demo/preview',
                                   dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek'))
                self.complete.return_value = make_guide('新导览B')
                res_b = self._post(server, '/report/demo/ask',
                                   dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek', stamp=prev2['stamp']))
                self.assertTrue(res_b['cached'])

                self._post(server, '/report/demo/save', {'save_token': tok_a, 'snapshot_id': self.g['snapshot_id']}, status=409)
                disk_guide = json.loads((folder / 'atlas.json').read_bytes())['guides']['deepseek']
                self.assertEqual(disk_guide['purpose']['summary'], '新导览B')

                # 2. R3-M03: 临时磁盘写入失败应返回 500 并保留令牌，磁盘恢复后再次提交原令牌成功落盘（0 模型调用）
                prev3 = self._post(server, '/report/demo/preview',
                                   dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek'))
                self.complete.return_value = make_guide('可重试导览C')
                with patch.object(serve, 'CACHE_WAIT_SECONDS', 0.05), serve.BUSY:
                    res_c = self._post(server, '/report/demo/ask',
                                       dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek', stamp=prev3['stamp']))
                tok_c = res_c['save_token']
                self.complete.reset_mock()
                with patch.object(Path, 'replace', side_effect=OSError('temp io fail')):
                    self._post(server, '/report/demo/save', {'save_token': tok_c, 'snapshot_id': self.g['snapshot_id']}, status=500)
                ok_c = self._post(server, '/report/demo/save', {'save_token': tok_c, 'snapshot_id': self.g['snapshot_id']}, status=200)
                self.assertTrue(ok_c['saved'])
                self.assertEqual(json.loads((folder / 'atlas.json').read_bytes())['guides']['deepseek']['purpose']['summary'], '可重试导览C')
                self.complete.assert_not_called()

                # 3. R3-H03: 同一令牌并发请求至多只有 1 次成功（其余 409 或 400）
                prev4 = self._post(server, '/report/demo/preview',
                                   dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek'))
                self.complete.return_value = make_guide('并发导览D')
                with patch.object(serve, 'CACHE_WAIT_SECONDS', 0.05), serve.BUSY:
                    res_d = self._post(server, '/report/demo/ask',
                                       dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek', stamp=prev4['stamp']))
                tok_d = res_d['save_token']
                orig_persist = serve.persist_ai_cache_detailed
                started = Event()
                release = Event()

                def slow_persist(*args, **kwargs):
                    started.set()
                    release.wait(2.0)
                    return orig_persist(*args, **kwargs)

                statuses = []
                def call_save():
                    conn = HTTPConnection(*server.server_address, timeout=10)
                    try:
                        headers = {'Host': serve.ADDRESS, 'Origin': 'http://' + serve.ADDRESS, 'Content-Type': 'application/json'}
                        conn.request('POST', '/report/demo/save', json.dumps({'save_token': tok_d, 'snapshot_id': self.g['snapshot_id']}), headers)
                        statuses.append(conn.getresponse().status)
                    finally:
                        conn.close()

                with patch.object(serve, 'persist_ai_cache_detailed', side_effect=slow_persist):
                    t1 = Thread(target=call_save)
                    t1.start()
                    self.assertTrue(started.wait(2.0))
                    t2 = Thread(target=call_save)
                    t2.start()
                    t2.join(2.0)
                    release.set()
                    t1.join(2.0)
                self.assertEqual(statuses.count(200), 1)
                self.assertTrue(any(s in (409, 400) for s in statuses))

                # 4. R3-H04 / R4-H03 / R4-M06: 顶层或嵌套损坏的 atlas.json 返回 400 且绝不覆盖原有正常 HTML，且不残留 .tmp
                good_json = (folder / 'atlas.json').read_bytes()
                good_html_hash = sha256((folder / 'atlas.html').read_bytes()).hexdigest()
                corrupt_payloads = [
                    '[]',
                    json.dumps({'snapshot_id': self.g['snapshot_id']}),
                    json.dumps({**self.g, 'nodes': [None]}),
                    json.dumps({**self.g, 'events': [None]}),
                    json.dumps({**self.g, 'sources': {'src/app.py': 12}}),
                ]
                for corrupt in corrupt_payloads:
                    (folder / 'atlas.json').write_text(corrupt, 'utf8')
                    self._post(server, '/report/demo/export', {'snapshot_id': self.g['snapshot_id']}, status=400)
                    self.assertEqual(sha256((folder / 'atlas.html').read_bytes()).hexdigest(), good_html_hash)
                (folder / 'atlas.json').write_bytes(good_json)
                self.assertEqual(list(folder.glob('*.tmp')), [])

                # 5. R4-H03: 保存期间发生未预期异常时自动释放令牌处理中状态，恢复后原令牌可成功落盘
                prev5 = self._post(server, '/report/demo/preview',
                                   dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek'))
                self.complete.return_value = make_guide('异常恢复导览E')
                with patch.object(serve, 'CACHE_WAIT_SECONDS', 0.05), serve.BUSY:
                    res_e = self._post(server, '/report/demo/ask',
                                       dict(snapshot_id=self.g['snapshot_id'], mode='guide', profile='deepseek', stamp=prev5['stamp']))
                tok_e = res_e['save_token']
                with patch.object(serve, 'persist_ai_cache_detailed', side_effect=RuntimeError('unexpected')):
                    conn = HTTPConnection(*server.server_address, timeout=10)
                    try:
                        headers = {'Host': serve.ADDRESS, 'Origin': 'http://' + serve.ADDRESS, 'Content-Type': 'application/json'}
                        conn.request('POST', '/report/demo/save', json.dumps({'save_token': tok_e, 'snapshot_id': self.g['snapshot_id']}), headers)
                        try:
                            conn.getresponse().read()
                        except Exception:
                            pass
                    finally:
                        conn.close()
                ok_e = self._post(server, '/report/demo/save', {'save_token': tok_e, 'snapshot_id': self.g['snapshot_id']}, status=200)
                self.assertTrue(ok_e['saved'])
                self.assertEqual(json.loads((folder / 'atlas.json').read_bytes())['guides']['deepseek']['purpose']['summary'], '异常恢复导览E')
            finally:
                server.shutdown()
                thread.join()
                server.server_close()


if __name__ == '__main__':
    unittest.main()
