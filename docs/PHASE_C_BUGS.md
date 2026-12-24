# CodeAtlas C 阶段审查与问题清单

- **检查对象**：本地分支 `feature/phase-c-replay`（代码提交 `f5eb4bf`，文档提交 `f141f5a`）
- **对照基线**：[CodeAtlas-Design.md](./CodeAtlas-Design.md)、[IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md)（C1–C4 与用例 05、06、07、08、10 及 04 回归），以及 [PHASE_C.md](./PHASE_C.md)
- **检查日期**：2026-12-24
- **复现环境**：Windows Python 3.12.4 + Node.js；59 项 Python 单测中 Windows 运行 50 项通过（9 项为 POSIX 权限 / 需 `CODEATLAS_INTEGRATION=1` 的集成项跳过），4 项 Node 回放单测及 `node --check` 语法检查全部通过；已起本地 `serve.py` 并在浏览器实机联测首页、`c-greet`、`b-click`、`b-cache`、`appdirs`（含新导入的 `3935160d...`）及 `caught`/`failure`/`timeout`/`limit`/`missing`/`coroutine`（全程无控制台或 HTTP 错误），同时核对 `docs/phase-c-evidence.json` 与 `reports/web/c-greet/atlas.json` 完全一致

> 说明：C 阶段核心能力与安全边界整体表现扎实——Click 8.4.2 三种输入（`greet`、`greet --help`、关闭自动帮助后传 `--help`）的关键行、事件序号、业务函数进入次数和退出码均与真实源码和运行流严格对应；`report.py` 先替换 `__VIEWER__` 再替换 `__DATA__` 并转义 `<`，离线单文件自包含且无 `</script>` 注入风险；`playback.js` 严格按 `snapshot_id`/`run_id`/`scenario_id` 隔离事件；A/B 阶段历史报告与异常/截断/未执行状态展示均正常。以下仅记录经代码审查、自动化脚本与浏览器实测复现的真实问题。

---

## 一、问题总览

| 编号 | 级别 | 类别 | 标题 | 涉及文件 | 复现状态 |
| --- | --- | --- | --- | --- | --- |
| BUG-01 | 高 | 回放与核对 | 选中调用实例（`#instance`）后，运行核对、调用链与补选联动失真甚至同屏自相矛盾 | `viewer.js` | 已在浏览器实测 `appdirs`（`3935160d...`）与 `b-click` 复现 |
| BUG-02 | 中 | 异步状态 | 导入中途失败或服务中断后，`pending` 报告永久卡死；`waitForRun()` 版本变化提示与校验有缺口 | `serve.py`, `viewer.js` | 已通过 Python 模拟测试复现 |
| BUG-03 | 中 | 本地回放 | 本地 `--trace-trusted` 事件无 `file` 字段，`hit()` 直接比对 `e.file === ref.file` 恒为假 | `viewer.js` | 代码审查确认（对照 `trace_local.py`） |
| BUG-04 | 低-中 | 路线折叠 | `routeSteps()` 对不含「关键判断」的长路线会把 `undefined` 塞进 `Set`，只保留 6 步而非 7 步 | `playback.js` | 已通过 Node 最小样例复现 |
| BUG-05 | 低-中 | 前端交互 | 切场景强行切回「功能路线」标签、`b-cache` 静态列表丢高亮、键盘拖滑块不入栈、关键行下拉项过长 | `viewer.js` | 已在浏览器实测 `c-greet` / `b-cache` / `b-click` 复现 |
| BUG-06 | 低 | 验收样例 | 供验收「自行体验补选」的 `reports/web/b-first` 实际已含 2 次运行，补选预算已用完 | `docs/PHASE_C.md`, `README.md` | 已核对磁盘 `reports/web/b-first/atlas.json` 确认 |

---

## 二、真实 Bug 详情

### BUG-01（高）：按调用实例筛选时，`forRun()` 返回切片导致整次运行核对与调用链失真

- **位置**：`viewer.js`（L208–L210、L395–L407、L449–L500、L530–L561）
- **成因**：
  1. `forRun(r)`（L208–L210）定义为 `return r === run ? events : runEvents(g, r);`。当用户在 `#instance` 下拉框选择某个重复调用实例时，`events` 会被切片为该单次调用范围内的子数组（L323），但所有运行级核对逻辑（`hit(run, f.target)`、`#summary`、`#results`、`ambiguous`、`choose()` 里的 `existing`）都通过 `forRun(r)` 读取。
  2. `observedChain()`（L395–L407）同样只从切片后的 `events` 构造 `frames` 映射，切片外的上游父调用帧全部丢失。
  3. `#results` 卡片点击回调（L496）写成 `selectRun(i, r === run ? $('instance').value : '')`，选中当前运行的卡片时不会清除切片。
  4. `choose()` 在 `/check` 返回后（L555）以 `const keep = (position !== original || activeRange) && same >= 0;` 决定是否保留原切片，导致 `activeRange` 非空时强制滞留在旧实例切片内。
- **实际现象（均已在浏览器复现）**：
  1. **同屏自相矛盾（真实 `appdirs` 报告 `3935160d0aea4a208192e88754ccd634`）**：
     - 搜索并选择功能 `log`（目标 `appdirs.py:408`，整段运行已观测 `#71`），此时 `#summary` 与 `#results` 均显示「已观测 `#71`」，`#observed` 显示完整调用链，`#checkNote` 为「复用同版、同环境和策略的记录，已观测到目标行。」。
     - 切换 `#instance` 到 `user_cache_dir · 调用 #33 → #41` 后：`#summary` 与 `#results` 立刻翻转为 **「本次未观测 / 本次未观测到目标行」**；`#observed`（本次实际调用链）消失；`#steps` 徽章全部退化为 `推测 · 未观测`。
     - 保持该切片再次点击 `log` 触发 `POST /check`：后端返回并显示 `#checkNote` = **「复用同版、同环境和策略的记录，已观测到目标行。」**，而同一屏幕上方的 `#summary` 和 `#results` 仍显示 **「本次未观测到目标行」**。
     - 点击 `#results` 中的运行卡片尝试跳去核对时，页面死锁在 `#33`（`user_cache_dir`）无法跳到 `#71`。
  2. **未唯一定位提示丢失（真实 `b-click` 报告）**：
     - 在 `b-click` 选 run 0（共 249 条事件，含 4 条未唯一定位事件），选定 `#instance` 为 `command · 调用 #14 → #22` 后，`#results` 中该运行的 **「含未唯一定位的事件」** 提示消失。
- **修复建议**：
  1. 严格区分「整段运行事件 `fullEvents(r) = runEvents(g, r)`」与「当前播放器窗口事件 `events`」。
  2. 运行级核对（`hit()` 用于 `#summary`、`#results`、`choose()` 查 `existing`、`routeButton()` 的观测徽章）、`ambiguous` 判断和 `observedChain()` 均应基于整段运行事件，不被 `#instance` 切片篡改。
  3. 点击 `#results` 运行卡片、`#chain` 调用链节点，或点击当前切片外的路线步骤时，若目标事件不在当前 `events` 切片中，自动切回整段场景（`range = ''`）后再 `seek()` 到该事件。
  4. `choose()` 切换功能时，如当前处于某调用实例切片但新功能目标位于整段其他位置，应自动退出旧切片而非被 `activeRange` 锁死。

---

### BUG-02（中）：导入中途失败后 `pending` 永久卡死，`waitForRun()` 校验存在缺口

- **位置**：`serve.py`（L91–L100）、`viewer.js`（L660–L683）
- **成因**：
  1. `serve.py` L92–L97 在 `analyze(source, on_snapshot=ready)` 中通过 `ready(g)` 先把 `pending=True` 写入 `atlas.json` 和 `summary.json`。若随后的 `replay()` 或最终 `publish()` 抛出 `ValueError`/`OSError`（或服务进程中途被关闭重启），`except` 分支仅返回 HTTP 400，既不清除磁盘上的 `pending` 标记也不回写终态。
  2. `viewer.js` `waitForRun()` L668–L671 在发现 `graph.snapshot_id !== g.snapshot_id` 后仅改了 `#notice`，没有更新 `#progress`（右上角徽章永久停在「等待测试」）；L677 直接调用 `selectRun(0)`，未像 `choose()`（L549）那样校验 `graph.runs` 内每一项的 `snapshot_id` 是否与当前快照一致。
- **最小复现**：
  - 在测试中 mock `serve.analyze`：先调用 `on_snapshot(g)`，随后抛出 `OSError('simulated crash during replay')`。
- **实际结果**：
  - `POST /import` 返回 `400 {"error": "simulated crash during replay"}`；
  - `GET /history` 永久返回该条 `status: 'pending'`（页面显示「测试准备或运行中 · 可先阅读」），磁盘 `atlas.json` 保留 `"pending": true`，之后每次打开该报告都会持续空轮询 120 秒。
- **修复建议**：
  1. `serve.py` 记录 `ready()` 是否已写出快照；若后续捕获异常，将快照以非 `pending` 的静态状态重新 `publish`（可在 `warnings` 中记录测试准备中断原因）。同时在 `/history` 或服务启动时，若 `not BUSY.locked()` 且磁盘上仍有残留 `pending` 记录，不再将其继续当作运行中。
  2. `waitForRun()` 在检测到 `graph.snapshot_id !== g.snapshot_id` 或 `graph.runs.some(r => r.snapshot_id !== g.snapshot_id)` 时，同步更新 `#progress`（加 `.warn`）并阻止加载；正常加载后改用 `selectRun(g.runs.findIndex(r => r.snapshot_id === g.snapshot_id))`。

---

### BUG-03（中）：本地 `--trace-trusted` 报告上 `hit()` 无法匹配任何事件

- **位置**：`viewer.js`（L216–L220），对照 `trace_local.py`（L20–L22）
- **成因**：
  - `trace_local.py` 采集的本地事件格式为 `{"event": ..., "node": ..., "caller": ..., "line": ...}`，不含 `file` 字段（`e.file === undefined`）。
  - `viewer.js` 的 `seek()`（L249）、`keyLines()`（L273）、`selectRun()`（L355）均通过 `e.file || index.get(e.node).file` 兼容了本地事件，但 `hit()`（L218）直接判断 `e.file === ref.file`，对所有本地追踪事件恒为 `false`。
- **实际影响**：当用户使用 `atlas.py <local_dir> --trace-trusted <entry.py>` 分析带有 README/命令行参数/功能索引的本地 Python 项目时，功能路线中的入口步骤无法匹配到本地追踪产生的 `call` 事件。
- **修复建议**：将 `hit()` L218 中的 `e.file === ref.file` 改为 `(e.file || index.get(e.node)?.file) === ref.file`。

---

### BUG-04（低-中）：`routeSteps()` 对不含「关键判断」的长路线只保留 6 步而非 7 步

- **位置**：`playback.js`（L33–L44）
- **成因**：
  ```javascript
  if(main.length>7){
    const keep = new Set([main[0],main.at(-1),main.find(s=>s.role==='关键判断')]);
    for(const s of main) if(keep.size<7) keep.add(s);
    main=main.filter(s=>keep.has(s));
  }
  ```
  当 `main.length > 7` 且列表中不存在 `role === '关键判断'` 时，`main.find(...)` 返回 `undefined` 并被加入 `keep`，白占 1 个 `Set` 名额，导致后续循环少收集 1 步，过滤后 `visible.length` 只有 6。
- **最小复现**：传入 9 个无 `关键判断` 的非次要步骤调用 `routeSteps(steps, false, false)`，返回 `visible.length === 6`（索引 `[0, 1, 2, 3, 4, 8]`），预期为 7。
- **修复建议**：改为 `new Set([main[0], main.at(-1), main.find(s => s.role === '关键判断')].filter(Boolean))`，并在 `test_playback.js` 中增加对应单测。

---

### BUG-05（低-中）：`viewer.js` 四处交互与展示细节瑕疵

- **位置**：`viewer.js`（L138、L260–L279、L382–L388）
- **具体问题（均已在浏览器复现）**：
  1. **受控样例切换场景会强行切回「功能路线」标签**（L382–L388）：在 `c-greet` 切到「运行事件」或「源码检索」标签后，用 `#runChoice` 切换输入对照事件流时，`switchRun()` 见到 `g.runs[i]?.example` 即无条件执行 `tab('route')`，强行覆盖用户当前标签页。
  2. **`b-cache` 点 `#2` 后 `#links` 丢失已固定调用点的选中高亮**（L138）：在 `b-cache` 先点 `main.py:10:23` 再点 `#2 进入 · price`，`#context` 正确保留了 `静态调用点 main.py:10:23 · price(3)`，但 `relationships()` 中 `el.classList.toggle('active', s.site_id === site?.site_id)` 未检查 `pin?.site_id`，导致 `#links` 里对应的 `上游 · price(3) main.py:10:23` 按钮失去 `.active` 态。
  3. **键盘拖动 `#scrub` 滑块不记录返回轨迹**（L260–L261）：仅在 `onpointerdown` 上挂了 `remember`，用方向键操作进度条不会入栈，而鼠标原地点击滑块又会多压一条重复位置。
  4. **「跳到关键行」下拉选项过长、噪声高**（L265–L279）：`keyLines()` 把全部 `call` 事件无条件加入 `#keyLine`，导致 `c-greet`（`greet --help`）产生 **261 项**、`b-click` 补选运行产生 **395 项**，真正的 7 个路线关键行被埋在大量内部函数调用中，人工筛选不便。
- **修复建议**：
  1. `switchRun()` 仅在 `!current` 或原 `current.feature_id !== g.runs[i].example.feature_id` 时切换功能，不强行改写用户当前选中的标签页。
  2. `relationships()` L138 改为 `el.classList.toggle('active', s.site_id === (site || pin)?.site_id)`。
  3. `#scrub` 改为在首次交互（或值真正变化前）记录一次轨迹，同时兼容键盘事件。
  4. `keyLines()` 优先展示路线步骤命中的关键行（或使用 `<optgroup>` 将「路线关键行」与「全部函数进入/异常」分组）。

---

### BUG-06（低）：本机验收样例 `b-first` 实际已耗尽补选预算

- **位置**：`docs/PHASE_C.md`（L34）、`README.md`（L7）、`reports/web/b-first/atlas.json`
- **现象**：验收单和首页都将 `http://127.0.0.1:8765/report/b-first/atlas.html` 标为「只含首批的报告 / 亲自体验补选」，但当前本机磁盘上的 `reports/web/b-first/atlas.json` 已经包含 2 次运行（首批 + 补选），用户打开无法再亲自触发补选。
- **修复建议**：交用户验收前重新运行 `.\.venv\Scripts\python.exe verify_b.py --fresh` 将 `b-first` 恢复为只含首批运行的状态。

---

## 三、与设计方案的阶段性边界（非 Bug，可留待后续迭代）

1. **含生成器或跨标准库帧时的调用实例策略**：`c-greet` 与 `b-click` 补选运行经过 Click `CliRunner.isolation`（`@contextmanager` 生成器，且跨标准库 `contextlib` 帧导致 `parent_frame_id` 断开），`playback.js` 的 `instances()` 按设计保守返回 `[]` 并保留整段场景，未猜测边界；纯同步连续调用（如 `appdirs`、`b-click` run 0）可正常按实例切分。该边界已在 [PHASE_C.md](./PHASE_C.md) 中说明。
2. **技术栈与存储**：继续沿用标准库 `http.server` + JSON 快照 + 原生 JS，尚未迁移至设计文档建议的 FastAPI + SQLite + Vue 3；当前静态与离线单文件导出运行稳定，进入 D 阶段接入模型服务前可统一评估是否拆分服务端框架。

---

## 四、建议修复与复验顺序

1. **优先修复核心逻辑缺陷**：BUG-01（区分整段运行与调用实例切片）→ BUG-02（`serve.py` 失败清理 `pending` + `waitForRun()` 版本校验）→ BUG-03（`hit()` 兼容本地无 `file` 事件）→ BUG-04（`routeSteps()` 过滤 `undefined`）。
2. **补齐交互优化与回归测试**：修复 BUG-05 各项交互细节；在 `test_playback.js` 中补 `routeSteps` 无关键判断的回归用例，在 `test_phase_c.py` 中补 `analyze()` 中途失败不残留 `pending` 的回归用例。
3. **重置样例并复验**：
   - 运行 `.\.venv\Scripts\python.exe verify_b.py --fresh` 重置 `b-first`（解决 BUG-06）；
   - 运行全量单测（含 `$env:CODEATLAS_INTEGRATION='1'`）、`node --check viewer.js`、`node --check playback.js`、`node --test test_playback.js`；
   - 在浏览器重点复测：`appdirs`（`3935160d...`）选 `log` 后切入 `#instance` 与点击 `#results` 卡片、`c-greet` 在「运行事件」页切换 `#runChoice`、`b-cache` 选列后点 `#2`；
   - 更新 [PHASE_C.md](./PHASE_C.md) 复验记录后提交用户验收。
