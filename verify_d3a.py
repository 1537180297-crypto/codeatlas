"""D3-A 双模型同条件实测脚本（SubCast 与 Click c-greet）。

默认仅执行本地零费用预览；显式传入 --live 才调用对应模型并可选写回报告缓存。
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess
import sys
from time import monotonic
from unittest.mock import patch

import guide
import reader
import serve

TARGETS = {
    'subcast': '3ce5be1e79ca4f9d8ceef3b92462cc81',
    'c-greet': 'c-greet',
    'b-click': 'b-click',
}

CORE_FILES = (
    'guide.py', 'guide.js', 'reader.py', 'serve.py',
    'report.py', 'viewer.html', 'viewer.js', 'verify_d3a.py',
)


def collect_implementation_info():
    """采集当前实现版本的唯一指纹、工作区状态与运行环境版本，便于未提交时准确还原代码状态。"""
    root = Path(__file__).parent
    source_hashes = {}
    for rel in CORE_FILES:
        p = root / rel
        if p.is_file():
            source_hashes[rel] = sha256(p.read_bytes()).hexdigest()
    impl_fp = sha256(json.dumps(source_hashes, sort_keys=True).encode()).hexdigest()

    def _run_out(cmd):
        try:
            return subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, cwd=root).strip()
        except (OSError, subprocess.CalledProcessError):
            return ''

    git_head = _run_out(['git', 'rev-parse', 'HEAD'])
    porcelain = _run_out(['git', 'status', '--porcelain'])
    changed = [line.strip() for line in porcelain.splitlines() if line.strip()][:40]
    node_ver = _run_out(['node', '--version'])
    return {
        'git_head': git_head,
        'git_dirty': bool(changed),
        'git_status_summary': changed,
        'implementation_fingerprint': impl_fp,
        'source_hashes': source_hashes,
        'schema_version': guide.SCHEMA_VERSION,
        'guide_prompt_version': guide.GUIDE_PROMPT_VERSION,
        'walkthrough_prompt_version': guide.WALKTHROUGH_PROMPT_VERSION,
        'python_version': sys.version.split()[0],
        'node_version': node_ver,
        'platform': platform.platform(),
        'recorded_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    }


def pick_feature(guide_doc, target_name):
    features = guide_doc.get('business_features') or []
    if not features:
        return None
    if target_name == 'subcast':
        for bf in features:
            if 'src/lib/jobs.ts' in (bf.get('entry_files') or []) and ('翻译' in bf['name'] or '字幕' in bf['name']):
                return bf
        for bf in features:
            if '翻译' in bf['name'] and '划词' not in bf['name'] and '实时' not in bf['name']:
                return bf
        for bf in features:
            if '翻译' in bf['name'] or '字幕' in bf['name']:
                return bf
    else:
        for bf in features:
            blob = (bf['name'] + ' ' + ' '.join(bf.get('keywords') or [])).lower()
            if 'help' in blob or '帮助' in blob:
                return bf
    return features[0]


def run_step(report_key, graph, mode, profile, live=False, persist=False, extra=None):
    data = dict(snapshot_id=graph['snapshot_id'], mode=mode, profile=profile, **(extra or {}))
    prompt_ver = guide.GUIDE_PROMPT_VERSION if mode == 'guide' else guide.WALKTHROUGH_PROMPT_VERSION
    try:
        preview = reader.respond(graph, data, True, report_key=report_key)
    except (RuntimeError, ValueError) as exc:
        return dict(
            mode=mode, profile=profile, model=reader.MODELS[profile][0],
            schema_version=guide.SCHEMA_VERSION, prompt_version=prompt_ver,
            report_key=report_key, extra=dict(extra or {}), calls=[],
            status='failed', error_type=type(exc).__name__, error=str(exc),
        )
    content = preview['content']
    digest = sha256(content.encode()).hexdigest()
    print(f'[{report_key}] {mode} {profile} preview: chars={len(content)} files={preview["summary"]["files"]} sha={digest[:12]}', flush=True)
    if not live:
        return dict(mode=mode, profile=profile, model=reader.MODELS[profile][0],
                    schema_version=guide.SCHEMA_VERSION, prompt_version=prompt_ver,
                    report_key=report_key, input_sha256=digest,
                    fingerprint=preview.get('fingerprint'), summary=preview['summary'],
                    status='preview_only')
    calls = []
    orig_complete = reader.complete

    def wrapped(prov, msg, inst):
        row = dict(instruction_sha256=sha256(inst.encode()).hexdigest())
        calls.append(row)
        t0 = monotonic()
        try:
            out = orig_complete(prov, msg, inst)
            row['ok'] = True
            return out
        except (RuntimeError, ValueError) as exc:
            row['ok'] = False
            row['error_type'] = type(exc).__name__
            row['error'] = str(exc)
            raise
        finally:
            row['seconds'] = round(monotonic() - t0, 2)

    with patch.object(reader, 'complete', wrapped):
        try:
            res = reader.respond(graph, dict(data, stamp=preview['stamp']), False, report_key=report_key)
        except (RuntimeError, ValueError) as exc:
            return dict(
                mode=mode, profile=profile, model=reader.MODELS[profile][0],
                schema_version=guide.SCHEMA_VERSION, prompt_version=prompt_ver,
                report_key=report_key, input_sha256=digest,
                fingerprint=preview.get('fingerprint'), summary=preview['summary'],
                extra=dict(extra or {}), calls=calls,
                status='failed', error_type=type(exc).__name__, error=str(exc),
            )

    # 成功生成后始终同步当前内存图，--persist 只控制是否写入磁盘缓存
    if res.get('status') == 'complete':
        if mode == 'guide':
            graph.setdefault('guides', {})[profile] = res
        else:
            graph.setdefault('walkthroughs', {})[res['cache_key']] = res
        if persist:
            cached, offline_ok, warn = serve.persist_ai_cache(report_key, graph['snapshot_id'], mode, res)
            res['cached'] = cached
            res['offline_exported'] = offline_ok
            if warn:
                res['cache_warning'] = warn

    print(f'[{report_key}] {mode} {profile} DONE: status={res.get("status")} calls={len(calls)} secs={[c["seconds"] for c in calls]} cached={res.get("cached")}', flush=True)
    return dict(
        mode=mode, profile=profile, model=reader.MODELS[profile][0],
        schema_version=guide.SCHEMA_VERSION, prompt_version=prompt_ver,
        report_key=report_key, input_sha256=digest,
        fingerprint=preview.get('fingerprint'), summary=preview['summary'],
        calls=calls, result=res,
    )


def summarize_walkthrough_metrics(result):
    """统一口径统计逐步讲解的引用次数、去重短编号、源码位置、事件与调用点数量（R3-L01）。"""
    steps = (result or {}).get('steps') or []
    ref_occurrences = 0
    unique_ref_keys = set()
    unique_source_locs = set()
    unique_event_keys = set()
    unique_site_ids = set()
    primary_sites = 0
    related_sites = 0
    condition_refs = 0
    terms = 0
    for st in steps:
        if st.get('primary_site_id'):
            primary_sites += 1
        related_sites += len(st.get('related_site_ids') or [])
        condition_refs += len(st.get('condition_refs') or [])
        terms += len(st.get('terms') or [])
        for r in st.get('refs') or []:
            ref_occurrences += 1
            if r.get('key'):
                unique_ref_keys.add(r['key'])
            if r.get('seq') is not None:
                unique_event_keys.add(r.get('key') or (r.get('run_id'), r.get('seq')))
            elif r.get('site_id'):
                unique_site_ids.add(r['site_id'])
            else:
                unique_source_locs.add((r.get('file'), r.get('line')))
    return {
        'steps': len(steps),
        'ref_occurrences': ref_occurrences,
        'unique_ref_keys': len(unique_ref_keys),
        'unique_source_locs': len(unique_source_locs),
        'unique_event_keys': len(unique_event_keys),
        'unique_site_ids': len(unique_site_ids),
        'primary_site_count': primary_sites,
        'related_site_count': related_sites,
        'condition_ref_count': condition_refs,
        'terms': terms,
        'bridges': len((result or {}).get('bridges') or []),
    }


def summarize_evidence_doc(doc):
    """汇总整份 phase-d3a-evidence.json 的确定性统计表，消除手工去重口径偏差。"""
    rows = []
    totals = {
        'walkthroughs': 0, 'steps': 0, 'ref_occurrences': 0, 'unique_ref_keys': 0,
        'unique_source_locs': 0, 'unique_event_keys': 0, 'unique_site_ids': 0,
        'primary_site_count': 0, 'related_site_count': 0, 'condition_ref_count': 0,
        'terms': 0, 'bridges': 0,
    }
    for tname, models in (doc.get('targets') or {}).items():
        for prof, rec in models.items():
            wt = (rec or {}).get('walkthrough') or {}
            m = summarize_walkthrough_metrics(wt.get('result'))
            rows.append({'group': 'business_feature', 'target': tname, 'profile': prof,
                         'input_sha256': (wt.get('input_sha256') or '')[:12], **m})
            totals['walkthroughs'] += 1
            for k in m:
                totals[k] += m[k]
    for tname, grp in (doc.get('same_input_comparisons') or {}).items():
        for prof in ('deepseek', 'openkodo'):
            wt = (grp or {}).get(prof) or {}
            if not wt:
                continue
            m = summarize_walkthrough_metrics(wt.get('result'))
            rows.append({'group': 'same_input', 'target': tname, 'profile': prof,
                         'input_sha256': (wt.get('input_sha256') or '')[:12], **m})
            totals['walkthroughs'] += 1
            for k in m:
                totals[k] += m[k]
    return {'rows': rows, 'totals': totals}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('target', nargs='?', choices=TARGETS)
    p.add_argument('profile', nargs='?', choices=reader.MODELS)
    p.add_argument('--live', action='store_true')
    p.add_argument('--persist', action='store_true')
    p.add_argument('--skip-guide', action='store_true', help='仅运行 walkthrough（适用于同输入对照）')
    p.add_argument('--question', help='可选：用自由现象替代业务功能卡片')
    p.add_argument('--out', type=Path)
    p.add_argument('--stats', type=Path, help='汇总指定证据 JSON 的统一统计口径（零费用只读）')
    args = p.parse_args()
    if args.stats:
        doc = json.loads(args.stats.read_bytes())
        print(json.dumps(summarize_evidence_doc(doc), ensure_ascii=False, indent=2))
        return
    if not args.target or not args.profile:
        p.error('需要指定 target 和 profile，或传入 --stats <evidence.json>')
    key = TARGETS[args.target]
    path = serve.STORE / key / 'atlas.json'
    graph = json.loads(path.read_bytes())

    g_rec = None
    if not args.skip_guide:
        g_rec = run_step(key, graph, 'guide', args.profile, live=args.live, persist=args.persist)

    w_extra = {}
    if args.question:
        w_extra['question'] = args.question
    elif args.live and g_rec and g_rec.get('result', {}).get('status') == 'complete':
        bf = pick_feature(g_rec['result'], args.target)
        if bf:
            print('  picked business feature:', bf['feature_key'], bf['name'], bf['entry_files'], bf.get('anchor'), flush=True)
            w_extra = dict(guide_profile=args.profile, business_feature_id=bf['feature_key'])
        else:
            w_extra['question'] = '为什么加上 --help 选项就提前退出？' if args.target != 'subcast' else '英语字幕怎么变成中文的？'
    else:
        w_extra['question'] = '为什么加上 --help 选项就提前退出？' if args.target != 'subcast' else '英语字幕怎么变成中文的？'

    w_rec = run_step(key, graph, 'walkthrough', args.profile, live=args.live, persist=args.persist, extra=w_extra)
    impl = collect_implementation_info()
    doc = dict(
        commit=impl['git_head'],
        implementation=impl,
        target=args.target, report_key=key, snapshot_id=graph['snapshot_id'],
        guide=g_rec, walkthrough=w_rec,
    )
    out = args.out or Path(f'reports/d3a-{args.target}-{args.profile}.json')
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2), 'utf8')
    print('saved:', out, flush=True)


if __name__ == '__main__':
    main()
