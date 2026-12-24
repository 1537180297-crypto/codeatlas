# CodeAtlas A 阶段审查与问题清单

- **检查对象**：本地分支 `feature/phase-a-snapshots`（代码提交 `f7e9643`，文档提交 `3c6e53f`）
- **对照基线**：GitHub `main` (`f65fbc9`) 中的 [CodeAtlas-Design.md](./CodeAtlas-Design.md) 与 [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md)，以及 [PHASE_A.md](./PHASE_A.md)
- **检查日期**：2026-12-23
- **复现环境**：Windows Python 3.12.4 + WSL 2 (`AlgoLab`) Docker 29.1.3 + gVisor (`runsc`)，17 项既有单测/集成测试全部通过

---

## 一、问题总览

| 编号 | 级别 | 类别 | 标题 | 涉及文件 | 复现状态 |
| --- | --- | --- | --- | --- | --- |
| BUG-01 | 高 | 运行采集 | 未耗尽生成器导致测试结束后泄漏捕获 `tearDown`，并可能误标 `truncated=True` | `sandbox/worker.py`, `events.py` | 已在真实沙箱复现 |
| BUG-02 | 中 | 选例与布局 | `tests/requirements.txt` 被误判为项目根目录，导致导入业务代码失败 | `selection.py` | 已在真实沙箱复现 |
| BUG-03 | 中 | 测试执行 | `run_unittest` 用独立模块名加载，破坏包内相对导入 | `sandbox/worker.py` | 已在真实沙箱复现 |
| BUG-04 | 中 | 依赖检查 | `requirements-dev.txt` 含 `-e .` 或开发工具时误拦截零依赖仓库 | `sandbox/worker.py` | 已在真实沙箱复现 |
| BUG-05 | 中 | 测试选例 | 未过滤带 `__init__` 的 `Test*` 类，且文件名规则过宽（误纳 `testing.py`） | `selection.py` | 已在真实沙箱复现 |
| BUG-06 | 低-中 | 界面展示 | `viewer.html` 未展示 `candidates` 与 `parent_frame_id`，且过滤后无空态提示 | `viewer.html` | 代码审查 + `pallets/click` 实测确认 |
| BUG-07 | 低 | 静态解析 | 非 UTF-8 源码仍计入 `languages` 但不写入 `warnings`，与说明不一致 | `graph.py`, `snapshot.py` | 已通过本地脚本复现 |
| BUG-08 | 低 | 部署兼容 | `unpack()` 未对中间子目录显式 `chmod(0o755)`，严格 `umask` 的 Linux 节点会无权读取 | `snapshot.py` | 代码审查确认 |

---

## 二、真实 Bug 详情

### BUG-01（高）：未耗尽生成器导致泄漏捕获后续代码，且可能误报轨迹截断

- **位置**：`sandbox/worker.py`（L86–L126）、`events.py`（L33–L75）
- **成因**：
  - `Recorder.callback` 使用 `if not self.frames` 判断目标测试函数是否已开始/已结束，且用普通 `dict` 强引用帧对象。
  - 当测试中调用了生成器（如 `next(gen())`）但未遍历完时，生成器帧会残留在 `self.frames` 中。
  - 测试函数本身 `return` 后，`self.frames` 仍然非空，导致 `Recorder` 继续记录测试结束后的 `tearDown()` / 清理代码（违背 `scope` 中“仅测试函数执行期间”的声明）。
  - 如果该生成器没有 `try/finally`，CPython 3.12 回收时不触发 `PY_UNWIND`，最终 `recorder.stop()` 与 `events.py` 见到 `frames` 非空，会误将完整运行标为 `truncated=True`。
- **最小复现**：
  ```python
  import unittest

  def gen():
      yield 1
      yield 2

  class TestG(unittest.TestCase):
      def tearDown(self):
          self.cleaned = True

      def test_first(self):
          self.g = gen()
          self.assertEqual(next(self.g), 1)
  ```
- **实际结果**：`TestG.test_first` 返回后，事件流继续录入了 `TestG.tearDown` 的 `call`/`line`/`return` 事件；在局部生成器无 `finally` 场景下，`truncated` 被误标为 `True`。
- **修复建议**：
  1. 在 `Recorder` 中显式记录目标测试的根帧 `self.root_frame`（以及 `self.active` 状态），根帧收到 `return`/`unwind` 时立即停止追踪，不再以 `not self.frames` 作为开关。
  2. 区分“根测试未正常结束 / 达 3000 条上限”与“测试结束时仍存在已挂起（`suspended`）的生成器帧”，避免把正常提前停止迭代误报为轨迹截断。

---

### BUG-02（中）：`tests/requirements.txt` 阴影化根目录配置，导致子项目路径误判

- **位置**：`selection.py`（L14–L20）
- **成因**：
  ```python
  for folder in file.parents:
      if any((folder / name).as_posix() in graph['files']
             for name in ('pyproject.toml', 'setup.cfg', 'setup.py', 'requirements.txt')):
          project = folder
          break
  ```
  当仓库根目录存在 `pyproject.toml` 和业务模块，同时 `tests/` 下有 `tests/requirements.txt` 时，循环先命中 `tests` 目录，把 `project` 错误定为 `tests`。
- **实际结果**：沙箱工作目录切到 `/repo/tests`，`/repo` 不在 `sys.path`，导入业务模块失败并返回 `prepare_failed`（退出码 3）；同时漏检根目录 `pyproject.toml` 中的 `requires-python` 与依赖。
- **修复建议**：先沿 `file.parents` 查找包项目标识（`pyproject.toml`、`setup.cfg`、`setup.py`）；只有在所有祖先目录都不存在包项目标识时，才考虑回退到 `requirements.txt`。

---

### BUG-03（中）：`run_unittest` 破坏包内相对导入

- **位置**：`sandbox/worker.py`（L129–L134）
- **成因**：
  ```python
  spec = importlib.util.spec_from_file_location('_atlas_case', path)
  ```
  以顶层匿名模块 `_atlas_case` 加载测试文件，导致 `__package__` 为空字符串。
- **实际结果**：若 `unittest` 用例位于含 `__init__.py` 的测试包中（如 `tests/test_u.py` 内写 `from .helper import EXPECTED`），执行直接报 `ImportError` 并归为 `prepare_failed`。
- **修复建议**：当测试文件所在目录（及上层目录）包含 `__init__.py` 时，按相对 `Path.cwd()` 的点分模块名通过 `importlib.import_module`（或 `unittest.defaultTestLoader.loadTestsFromName`）加载，保留包上下文。

---

### BUG-04（中）：`requirements-dev.txt` / `requirements-test.txt` 误拦截零依赖仓库

- **位置**：`sandbox/worker.py`（L46–L73）
- **成因**：`requirements()` 会无条件读取 `requirements-test.txt` 与 `requirements-dev.txt`，并对每行直接调用 `packaging.requirements.Requirement(spec)`：
  - 含 `-e .`、`-r requirements.txt`、`-c ...`、`--index-url ...` 等 pip 选项时会抛 `InvalidRequirement`，触发 `reason='manifest'`（“依赖声明无法在固定环境核验”）。
  - 含 `flake8`、`black`、`ruff`、`mypy`、`pytest-cov` 等非运行必需的开发工具时会触发 `reason='dependency'`，直接阻止执行。
- **实际结果**：即使业务代码与测试本身零外部依赖，也会被误判为 `not_run`（退出码 3）。
- **修复建议**：
  1. 区分运行依赖（`pyproject.toml` / `setup.cfg` / `requirements.txt`）与开发工具清单（`requirements-dev.txt`），至少不要因 `requirements-dev.txt` 中的 linter / `-e .` 阻断纯标准库项目。
  2. 解析 requirements 文件时显式识别 `-e .`、`-r` 等常见指令，而不是一概当成非法依赖。

---

### BUG-05（中）：选例未排除带 `__init__` 的 `Test*` 类，且文件名匹配过宽

- **位置**：`selection.py`（L10–L44）
- **成因**：
  1. 对 `class Test*:` 没有检查类体是否定义了 `__init__` 方法。pytest 明确拒绝收集带 `__init__` 的类，一旦选中必然在收集阶段报 `Unexpected collection` -> `prepare_failed`。
  2. 文件名条件 `file.stem.startswith('test') or file.stem.endswith('_test')` 会匹配 `testing.py`、`testutils.py` 等非测试辅助文件，而非 pytest 约定的 `test_*.py` / `*_test.py`。
- **修复建议**：
  1. 跳过类体中包含 `def __init__` 的 `pytest` 测试类。
  2. 将文件名规则收紧为 `file.stem.startswith('test_') or file.stem.endswith('_test')`（或对 `test*.py` 降低优先级）。

---

### BUG-06（低-中）：`viewer.html` 未展示歧义候选与父调用，且过滤后缺少空态提示

- **位置**：`viewer.html`（L103–L125）
- **对照需求**：实施计划 A4 要求“给每次调用分配 `frame_id`，有依据时记录父调用”“无法唯一匹配时保留原位置、候选与原因”。
- **具体问题**：
  1. `events.py` 已正确输出 `parent_frame_id` 和 `candidates` 到 `atlas.json`，但前端仅显示 `frame_id` 与 `reason`，界面上看不到父调用编号，也无法查看/点击 `candidates`（在 `pallets/click` 实测中已出现 `node=null` 的局部类体事件）。
  2. L125 判断空列表用了 `if(!g.events.length)` 而不是 `!$('events').childElementCount`，当事件因版本/运行号不匹配被 L118 全部过滤时，事件区会静默留白。
  3. L120 事件序号显示了数组下标 `i + 1`，建议优先显示 `e.seq`。
- **修复建议**：
  - 在事件副标题中补充 `parent_frame_id != null ? ' ← #' + e.parent_frame_id : ''`。
  - 当 `e.node == null` 且 `e.candidates?.length` 非空时，在右侧详情区展示候选定义列表并支持点击跳转。
  - 空态提示改用 `!$('events').childElementCount`，序号优先取 `e.seq`。

---

### BUG-07（低）：非 UTF-8 源码计入语言统计却无 `warnings`

- **位置**：`graph.py`（L69–L76）、`snapshot.py`（L99–L103）
- **成因**：`snapshot.inventory()` 已将非 UTF-8 文件放入 `skipped` 并排除出 `sources`；随后 `graph.scan(root, sources)` 先执行 `counts[lang] += 1`，再命中 `if sources is not None and rel not in sources: continue`，跳过了 `warnings` 记录。
- **影响**：与 `>2MB` 文件会写 `warnings` 的逻辑不一致，也与 `README.md` 中“超过 2 MB 或无法按 UTF-8 解码的文件会给出提示”的表述不符。
- **修复建议**：在 `scan()` 遇到 `rel not in sources` 时，要么从 `skipped` 同步补写一条 `warnings`（如 `f'{rel}: {skipped[rel]}'`），要么明确只在 `files` 范围内统计已纳入快照的语言文件，保持口径一致。

---

### BUG-08（低）：`unpack()` 未对中间子目录显式设置读执行权限

- **位置**：`snapshot.py`（L31–L47）
- **成因**：`unpack()` 只对 `root` 调用了 `chmod(0o755)`、对文件调用了 `chmod(0o644)`，而 `path.parent.mkdir(parents=True, exist_ok=True)` 创建的中间子目录依赖宿主机 `umask`。
- **影响**：Windows WSL (`drvfs`) 下不会触发；若后续部署到 `umask 0077` 的独立 Linux 执行节点，容器内非特权用户 `65534:65534` 将无法进入子目录读取源码和测试。
- **修复建议**：解压后遍历 `root` 下所有子目录显式设置 `chmod(0o755)`。

---

## 三、与设计方案 / 实施计划的阶段性简化差距（留待 B/C 阶段演进）

以下不属于破坏 A 阶段主流程的 Bug，但属于与 [CodeAtlas-Design.md](./CodeAtlas-Design.md) 和 [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md) 的差距，需要在进入 B/C 阶段时补齐：

1. **选例数量与优先级（对应计划 A2 / B4）**
   - 计划 A2 建议“优先选能对应 README 用法、公开入口或明确断言的小测试，建议首批最多 3 个，逐个独立运行”。
   - 当前实现只运行 **1 个**测试，且未结合 README 或公开 API 排序（例如 `benjaminp/six` 选中了私有函数 `six._add_doc`；`pallets/click` 按字母序选中了较冷门的 `test_arguments.py::test_when_argument_decorator_is_used_multiple_times_cls_is_preserved`）。
   - 同时 `runner.py`（L106）禁止向已有 `runs` 的 `graph` 追加运行，`viewer.html`（L48）写死 `g.runs[0]`，B4 补选测试和 C 阶段多场景切换时需解除单运行限制。
2. **快照持久化与去重复用（对应设计 §5 / 计划 B4）**
   - 当前 `atlas.py` 解压后的目录在 `analyze()` 结束即销毁，源码仅随报告保存在各自 `reports/web/<key>/atlas.json` 中，尚未建立按 `snapshot_id` 索引的持久化快照存储与 SQLite 元数据库。
   - 重复导入同一仓库会生成多份重复报告；B4 需要基于同一快照复用已有运行并补跑新测试时，需补齐快照目录持久化（或从 `sources` 重建）与运行索引。
3. **独立 Linux 物理节点与压测（已在 `PHASE_A.md` 披露）**
   - 当前 WSL2 沙箱与主程序位于同一台物理电脑，WSL2 不支持 `MemorySwapLimit`；恶意项目对抗采集器与压力测试尚未开展。

---

## 四、建议修复顺序

1. **优先修复（A 阶段收口）**：BUG-01 → BUG-02 → BUG-03 → BUG-04 → BUG-05 → BUG-06 → BUG-07 / BUG-08，并在 `test_phase_a.py` 中为 BUG-01 至 BUG-05 补充回归用例。
2. **B 阶段统筹重构**：引入按 `snapshot_id` 持久化的快照与 SQLite 索引、放开多 `run` 支持、将选例升级为结合 README / 公开入口并支持首批多例与按功能补选。
