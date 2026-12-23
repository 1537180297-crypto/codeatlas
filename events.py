"""验证沙箱协议，运行和快照编号一律由分析端分配。"""
from collections import defaultdict
import json
import re

EXIT = {'passed': 0, 'failed': 1, 'error': 2, 'prepare_failed': 3, 'not_run': 3, 'skipped': 4}
BLOCKED = {'manifest': '依赖声明无法在固定环境核验', 'dependency': '预置依赖缺失或不兼容',
           'python': '项目声明不支持 Python 3.12'}
KINDS = {'call', 'line', 'raise', 'handled', 'return', 'unwind', 'resume', 'throw', 'yield'}
CHECKS = {'gvisor', 'python', 'network', 'uid', 'privileges', 'credentials', 'readonly', 'temporary'}


def decode(raw, graph, run):
    rows = raw.splitlines()
    if not rows:
        raise ValueError
    tag, python, pytest, kernel, checks = json.loads(rows[0])
    if (tag != 'ready' or not re.fullmatch(r'3\.12\.\d+', python) or pytest != '8.4.2'
            or not re.fullmatch(r'[\w.-]*gvisor[\w.-]*', kernel)
            or not isinstance(checks, dict) or set(checks) != CHECKS
            or any(value is not True for value in checks.values())):
        raise ValueError
    run.update(python=python, pytest=pytest, kernel=kernel, checks=checks)
    lookup = defaultdict(list)
    for n in graph['nodes']:
        if n['language'] == 'python':
            lookup[n['file'], n['qualname']].append(n)
    frames, lengths = {}, {}
    suspended = set()
    for seq, row in enumerate(rows[1:], 1):
        fields = json.loads(row)
        if not isinstance(fields, list) or not fields:
            raise ValueError
        if fields[0] == 'end':
            _, status, truncated, reason, package = fields
            if (seq != len(rows)-1 or status not in EXIT or EXIT[status] != run['exit_code']
                    or type(truncated) is not bool):
                raise ValueError
            if reason:
                run['reason'] = BLOCKED[reason]
                if package and re.fullmatch(r'[\w.-]{1,120}', package):
                    run['reason'] += ' · ' + package
            elif status == 'prepare_failed':
                run['reason'] = '导入或收集失败，请检查依赖及测试布局'
            elif status == 'passed' and seq == 1:
                truncated = True
                run['reason'] = '没有观测到测试入口，无法确认内部路径'
            # 根测试已结束时，未耗尽的生成器可以仍处于挂起状态。
            incomplete = 1 in frames or bool(frames.keys() - suspended)
            run.update(status=status, truncated=truncated or incomplete)
            return

        kind, file, qualname, first, line, frame, parent = fields
        if (seq > 3000 or (seq > 1 and 1 not in frames)
                or kind not in KINDS or not isinstance(qualname, str)
                or len(qualname) > 512 or file not in graph['sources'] or not file.endswith('.py')
                or not all(type(n) is int for n in (first, line, frame))
                or parent is not None and (type(parent) is not int or parent not in frames
                                           or parent == frame or parent in suspended)):
            raise ValueError
        if file not in lengths:
            lengths[file] = len(graph['sources'][file].splitlines())
        if not 1 <= first <= line <= lengths[file]:
            raise ValueError
        if seq == 1:
            path, *names = run['test_id'].split('::')
            if (kind, file, qualname, first) != ('call', path, '.'.join(names), run['line']):
                raise ValueError
        key = file, qualname, first
        if kind == 'call':
            if frame != seq:
                raise ValueError
            frames[frame] = key
        if frames.get(frame) != key or (kind in ('resume', 'throw')) != (frame in suspended):
            raise ValueError
        if kind in ('return', 'unwind'):
            del frames[frame]
        elif kind == 'yield':
            suspended.add(frame)
        else:
            suspended.discard(frame)
        options = lookup[file, qualname]
        matches = [n for n in options if n['first'] <= first <= n['line'] and line <= n['end']]
        node = matches[0]['id'] if len(matches) == 1 else None
        event = dict(run_id=run['run_id'], scenario_id=run['scenario_id'], seq=seq,
                     frame_id=frame, parent_frame_id=parent, event=kind, file=file,
                     qualname=qualname, first=first, line=line, node=node)
        if not node:
            event.update(candidates=[n['id'] for n in options],
                         reason='匹配到多个定义' if matches else '限定名或定义范围未匹配')
        graph['events'].append(event)
    raise ValueError
