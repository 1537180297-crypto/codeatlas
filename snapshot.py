"""导入快照，主机只处理文件和语法树。"""
from hashlib import sha256
from io import BytesIO
from pathlib import PureWindowsPath
import re
import stat
from urllib.error import HTTPError
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

from graph import LANG, SKIP, scan
from features import index_features

MAX_SIZE = 64 * 1024**2
MANIFESTS = {'pyproject.toml', 'setup.cfg', 'setup.py', 'Pipfile', 'poetry.lock',
             'uv.lock', 'package.json', 'pom.xml', 'environment.yml'}


def github(url):
    match = re.fullmatch(r'https://github\.com/([\w-]+)/([\w.-]+)/?', url, re.ASCII)
    if not match or not match[2].removesuffix('.git').strip('.'):
        raise ValueError('请输入公开仓库根链接 https://github.com/owner/repo')
    return f'https://github.com/{match[1]}/{match[2].removesuffix(".git")}.git'


def unpack(z, root, expected):
    sha = z.comment.decode('ascii')
    if not re.fullmatch('[0-9a-f]{40}', sha) or (expected and sha != expected):
        raise ValueError('GitHub ZIP 中的提交号不匹配')
    if len(z.infolist()) > 12000 or sum(i.file_size for i in z.infolist()) > MAX_SIZE:
        raise ValueError('解压超过 64 MiB 或 12000 项')
    root.mkdir()
    root.chmod(0o755)
    skipped = {}
    for item in z.infolist():
        if item.is_dir():
            continue
        parts = item.orig_filename.split('/')
        if len(parts) < 2 or any(p in ('', '.', '..') or p.endswith(('.', ' '))
                                 or any(c in p for c in '\\:\0') or PureWindowsPath(p).is_reserved()
                                 for p in parts):
            raise ValueError('快照路径不安全')
        if stat.S_ISLNK(item.external_attr >> 16):
            skipped['/'.join(parts[1:])] = '符号链接'
            continue
        # 逐级创建并显式授权，避免 Linux 的严格 umask 使沙箱用户无法穿过目录。
        parent = root
        for part in parts[1:-1]:
            parent = parent / part
            if not parent.exists():
                parent.mkdir()
                parent.chmod(0o755)
        path = parent / parts[-1]
        with path.open('xb') as stream:
            stream.write(z.read(item))
        path.chmod(0o644)
    return sha, skipped


def download(url, revision, root):
    slug = github(url).removeprefix('https://github.com/').removesuffix('.git')
    if revision is not None and not re.fullmatch('[0-9a-f]{40}', revision):
        raise ValueError('请提供完整的 40 位小写提交 SHA')
    try:
        with urlopen(f'https://codeload.github.com/{slug}/zip/{revision or "HEAD"}',
                     timeout=35) as response:
            raw = response.read(MAX_SIZE//2 + 1)
        if len(raw) > MAX_SIZE//2:
            raise ValueError('下载超过 32 MiB')
        with ZipFile(BytesIO(raw)) as z:
            return unpack(z, root, revision)
    except HTTPError as exc:
        raise ValueError(f'GitHub 下载失败 HTTP {exc.code}，请核对仓库及版本') from exc
    except BadZipFile as exc:
        raise ValueError('无效的 GitHub 快照') from exc


def inventory(root, remote, skipped=None):
    sources, files, deps = {}, {}, []
    skipped = dict(skipped or {})
    size = 0
    for directory, dirs, filenames in root.walk():
        for name in sorted(dirs + filenames):
            path = directory / name
            rel = path.relative_to(root).as_posix()
            if name in dirs:
                if name in SKIP or path.is_junction():
                    skipped[rel] = '依赖、构建或链接目录'
                    dirs.remove(name)
                continue
            lang = LANG.get(path.suffix.lower())
            manifest = name in MANIFESTS or (name.startswith('requirements') and name.endswith('.txt'))
            if manifest:
                deps.append(rel)
            if path.is_symlink() or not path.is_file():
                skipped[rel] = '链接或非常规文件'
                continue
            if (name.startswith('.env') or path.suffix in ('.pem', '.key', '.pfx')
                    or name in ('atlas.html', 'atlas.json')
                    or not remote and not (lang or manifest or name.lower().startswith('readme'))):
                skipped[rel] = '敏感文件、输出或本地非源码'
                continue
            try:
                if path.stat().st_size > 2_000_000:
                    skipped[rel] = '>2MB'
                    continue
                data = path.read_bytes()
                if b'\0' in data:
                    skipped[rel] = '二进制'
                    continue
                text = data.decode('utf8')
            except UnicodeDecodeError:
                skipped[rel] = '无法按 UTF-8 解码'
                continue
            except OSError as exc:
                skipped[rel] = type(exc).__name__
                continue
            size += len(data)
            if size > MAX_SIZE:
                raise ValueError('源码快照超过 64 MiB')
            sources[rel] = text
            files[rel] = dict(language=lang or 'text', sha256=sha256(data).hexdigest(),
                              bytes=len(data))
    return sources, files, sorted(deps), skipped


def snapshot(root, source, revision=None, skipped=None):
    sources, files, deps, skipped = inventory(root, bool(revision), skipped)
    digest = sha256()
    for rel in sorted(files):
        digest.update(rel.encode() + b'\0' + files[rel]['sha256'].encode())
    version = revision or digest.hexdigest()
    notes = {}
    graph = scan(root, sources, skipped, notes=notes)
    graph.update(source=source, revision=version, snapshot_id=(github(source) if revision else 'local')
                 + '@' + version, files=files, sources=sources, dependencies=deps,
                 skipped=skipped, runs=[])
    index_features(graph, notes)
    return graph
