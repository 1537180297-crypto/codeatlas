"""选择功能时仅补查一次，保留原运行和每个场景的边界。"""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import runner
from events import BLOCKED
from selection import candidates
from snapshot import download, github


def symbol_target(graph, target):
    # 没有明确结果行、只能定位到定义时，才允许以函数进入事件核对。
    return bool(target and target['role'] == '核对位置' and any(
        n['id'] == target['node'] and n['file'] == target['file'] and n['line'] == target['line']
        for n in graph['nodes']))


def observations(graph, run, target):
    if not target or run['snapshot_id'] != graph['snapshot_id']:
        return []
    symbol = symbol_target(graph, target)
    return [e['seq'] for e in graph['events']
            if e.get('run_id') == run['run_id'] and e.get('scenario_id') == run['scenario_id']
            and e.get('node') and e['node'] == target['node'] and e['file'] == target['file']
            and (e['event'] == 'call' if symbol else e['line'] == target['line'] and e['event'] == 'line')]


def compatible(graph, run, tests, image):
    test = tests.get(run.get('test_id'))
    return (test and run['snapshot_id'] == graph['snapshot_id']
            and all(run.get(k) == v for k, v in test.items())
            and run.get('environment_id') == image and run.get('policy') == runner.POLICY
            and run.get('seconds') == runner.TIMEOUT)


def check_feature(graph, feature_id):
    feature = next((f for f in graph.get('features', []) if f['feature_id'] == feature_id), None)
    if not feature or feature['snapshot_id'] != graph['snapshot_id']:
        raise ValueError('未找到当前快照的功能')
    if not feature['target']:
        return '缺少可唯一核对的目标行，未补选。'
    if not graph.get('execution_enabled') or not graph['runs']:
        return '本报告未开启隔离测试，保留静态证据。'
    if not graph['source'].startswith('https://github.com/'):
        return '本地报告仅核对已有记录。'
    if graph['snapshot_id'] != github(graph['source']) + '@' + graph['revision']:
        raise ValueError('快照版本不一致')
    goal = '目标函数进入事件' if symbol_target(graph, feature['target']) else '目标行'
    tests = {t['test_id']: t for _, t in candidates(graph)}
    try:
        image = runner.image_id()
    except (ValueError, OSError, subprocess.SubprocessError):
        return '无法核实当前隔离镜像，未复用或补选。'
    used, blocked = set(), {}
    for run in graph['runs']:
        if compatible(graph, run, tests, image):
            if run['status'] == 'not_run':
                reason = run.get('reason') or ''
                if reason.startswith(tuple(BLOCKED.values())):
                    blocked[run['project']] = reason
                continue
            used.add(run['test_id'])
            if observations(graph, run, feature['target']):
                return f'复用同版、同环境和策略的记录，已观测到{goal}。'
    if any(r.get('feature_id') and r['status'] != 'not_run' for r in graph['runs']):
        return f'本报告的一次补选预算已用完，当前环境下未观测到{goal}。'
    related = [tests[tid] for tid in feature['test_ids'] if tid in tests and tid not in used]
    test = next((t for t in related if t['project'] not in blocked), None)
    if not test:
        if related:
            return '同环境下项目预检查未通过，未补选。' + blocked[related[0]['project']]
        return f'未观测到{goal}，没有其他可定位的相关同步测试。'
    # 重新取固定提交，避免把网页传入的路径或不完整的文本快照作为挂载目录。
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / 'repo'
        download(graph['source'], graph['revision'], root)
        runner.run_test(root, graph, test, feature=feature)
    # 只保留最后一次无事件的未执行补选，避免临时故障重试时不断累积空记录。
    previous = graph['runs'][-2]
    if (previous.get('feature_id') and previous['status'] == 'not_run'
            and not any(e.get('run_id') == previous['run_id'] for e in graph['events'])):
        del graph['runs'][-2]
    latest = graph['runs'][-1]
    if latest['status'] == 'not_run':
        reason = latest.get('reason') or '未收到隔离执行器的启动结果'
        return f'补选未执行，未消耗预算。{reason}'
    return '按触发词与测试输入或名称的关联补选 1 例，已用完本报告的补选预算。'
