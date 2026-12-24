"""D2 同条件对照。默认只写本地预览，显式指定已核对的摘要才调用对应模型。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from time import monotonic
from unittest.mock import patch

import reader

QUESTIONS = {
    'explain': '为什么默认运行会进入业务函数，传入 --help 会提前退出，而关闭自动帮助后再传 --help 又会报错？请分别引用三次运行事件、关键条件与测试断言。',
    'compare': '为什么输入帮助参数时打印说明就退出？请比较各候选入口，推荐先读哪处，指出关键判断和依据。',
}


def run_case(graph, mode, profile, consent=None):
    ids = [r['run_id'] for r in graph['runs']] if mode == 'explain' else []
    data = dict(snapshot_id=graph['snapshot_id'], profile=profile, mode=mode,
                runs=ids, question=QUESTIONS[mode])
    preview = reader.respond(graph, data, True)
    content = preview['content']
    digest = sha256(content.encode()).hexdigest()
    print(mode, profile, digest, flush=True)
    if not consent:
        Path(f'reports/d2-{mode}.json').write_text(content, 'utf8')
        return
    if consent != digest:
        raise ValueError('与授权输入不同，已停止')
    calls = []
    complete = reader.complete

    def record(provider, message, instruction):
        if message != content or len(calls) >= 3:
            raise ValueError('超过预览或次数范围')
        row = dict(instruction_sha256=sha256(instruction.encode()).hexdigest())
        calls.append(row)
        start = monotonic()
        try:
            row['output'] = complete(provider, message, instruction)
            return row['output']
        except RuntimeError as exc:
            row['error'] = str(exc)
            raise
        finally:
            row['seconds'] = round(monotonic()-start, 2)

    with patch.object(reader, 'complete', record):
        try:
            result = reader.respond(graph, dict(data, stamp=preview['stamp']), False)
            # 未授权的扩展预览不自动发送，也不持久化临时票据。
            result.pop('stamp', None)
            result.pop('content', None)
        except (RuntimeError, ValueError) as exc:
            result = dict(status='failed', error=str(exc))
    doc = dict(commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
               snapshot_id=graph['snapshot_id'], mode=mode, model=reader.MODELS[profile][0],
               runs=[dict(run_id=r['run_id'], scenario_id=r['scenario_id']) for r in graph['runs']
                     if r['run_id'] in ids], input_sha256=digest, input=json.loads(content),
               calls=calls, result=result)
    path = Path(f'reports/d2-{mode}-{profile}.json')
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), 'utf8')
    print(result['status'], len(calls), result.get('error', ''), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=QUESTIONS)
    parser.add_argument('profile', choices=reader.MODELS)
    parser.add_argument('--confirm-sha256')
    args = parser.parse_args()
    graph = json.loads(Path('reports/web/c-greet/atlas.json').read_bytes())
    run_case(graph, args.mode, args.profile, args.confirm_sha256)
