"""同一份数据同时可供离线 HTML 和机器校验使用。"""
import json
from pathlib import Path
from uuid import uuid4


def render(data):
    template = Path(__file__).with_name('viewer.html').read_text('utf8')
    script = '\n'.join(Path(__file__).with_name(name).read_text('utf8')
                       for name in ('playback.js', 'viewer.js', 'reader.js', 'guide.js', 'map.js'))
    # 每个报告都携带独立源码。序列化为字符串，避免特殊文件名变成 JS 原型属性。
    safe = json.dumps(data, ensure_ascii=False).replace('<', r'\u003c')
    return template.replace('__VIEWER__', script).replace('__DATA__', safe)


def export(graph, out):
    out.mkdir(parents=True, exist_ok=True)
    data = json.dumps(graph, ensure_ascii=False)
    for name, text in [('atlas.json', data), ('atlas.html', render(data))]:
        temp = out / (uuid4().hex + '.tmp')
        temp.write_text(text, 'utf8')
        temp.replace(out / name)
    return out / 'atlas.html'
