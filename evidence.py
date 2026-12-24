"""D 阶段只读查询。源码和运行均来自同一份已保存的报告。"""
import argparse
import json
from pathlib import Path


def read_evidence(graph, file, start, end, run_ids=()):
    snapshot = graph.get('snapshot_id')
    if not snapshot:
        raise ValueError('报告缺少快照编号')
    if file not in graph['sources']:
        raise ValueError('快照中没有该文件')
    lines = graph['sources'][file].replace('\r\n', '\n').replace('\r', '\n').split('\n')
    if lines[-1] == '':
        lines.pop()
    if (type(start) is not int or type(end) is not int
            or not 1 <= start <= end <= len(lines) or end - start >= 80):
        raise ValueError('请选择文件内连续的 1–80 行')

    source = [dict(line=i, text=lines[i-1].removesuffix('\r')) for i in range(start, end+1)]
    runs = []
    for run_id in dict.fromkeys(run_ids):
        records = [r for r in graph['runs'] if r.get('run_id') == run_id]
        if len(records) != 1 or not run_id:
            raise ValueError('运行不存在或编号重复')
        record = records[0]
        scenario = record.get('scenario_id')
        if record.get('snapshot_id') != snapshot or not scenario:
            raise ValueError('运行不属于当前快照或缺少场景编号')
        # C 阶段事件继承所属运行的快照。若事件另有标识，也必须一致。
        fields = ('seq', 'line', 'event', 'qualname', 'frame_id', 'parent_frame_id')
        events = [{k: e[k] for k in fields if k in e}
                  for e in graph['events']
                  if e.get('run_id') == run_id and e.get('scenario_id') == scenario
                  and e.get('snapshot_id', snapshot) == snapshot
                  and e.get('file') == file and start <= e['line'] <= end]
        runs.append(dict(run_id=run_id, scenario_id=scenario, status=record['status'],
                         reason=record.get('reason'), exit_code=record.get('exit_code'),
                         truncated=record.get('truncated'), events=events))
    return dict(snapshot_id=snapshot, file=file, source=source, runs=runs)


def valid_reference(context, ref):
    """仅认可本次查询返回的位置。引用存在与结论成立需分别核对。"""
    if not isinstance(ref, dict) or type(ref.get('line')) is not int:
        return False
    location = dict(snapshot_id=context['snapshot_id'], file=context['file'], line=ref['line'])
    if not any(row['line'] == ref['line'] for row in context['source']):
        return False
    if ref == location:
        return True
    if type(ref.get('seq')) is not int:
        return False
    return any(ref == dict(location, run_id=r['run_id'], scenario_id=r['scenario_id'], seq=e['seq'])
               for r in context['runs'] for e in r['events'] if e['line'] == ref['line'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('file')
    parser.add_argument('start', type=int)
    parser.add_argument('end', type=int)
    parser.add_argument('--run', action='append', default=[], help='运行编号，可重复指定')
    args = parser.parse_args()
    try:
        graph = json.loads(args.report.read_bytes())
        evidence = read_evidence(graph, args.file, args.start, args.end, args.run)
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
    print(json.dumps(evidence, ensure_ascii=False, indent=2))
