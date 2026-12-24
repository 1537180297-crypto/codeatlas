# CodeAtlas D 阶段（第二轮开发）审查与问题清单

- **检查对象**：本地分支 `feature/phase-d-agent`（D 阶段第二轮提交 `6562858`、`d6fe339`、`9779049`）
- **对照基线**：[CodeAtlas-Design.md](./CodeAtlas-Design.md)（第 1、4、7、8 节）、[IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md)（D1–D4 与用例 03、05、11、12），以及第二轮自测记录 [PHASE_D.md](./PHASE_D.md#round2) 与 [phase-d-evidence.json](./phase-d-evidence.json)
- **检查日期**：2026-12-24
- **复现环境**：Windows Python 3.12.4 + Node.js；89 项 Python 单测中 Windows 运行 80 项通过（9 项为需 Docker/gVisor 或 POSIX 权限的集成项跳过），`node --check playback.js viewer.js reader.js` 与 15 项 `node --test test_playback.js test_reader.js` 全部通过；未追加外部付费模型请求，已基于真实报告（`c-greet`、`b-click`、`limit`、`appdirs`、`subcast`）与本地脚本完成全量复现与代码审查

> 说明：第二轮把核心方向从“单文件手选问答”拉回到了“通用快照索引的跨文件只读阅读 Agent + 候选入口对照 + 白名单二次确认补查 + 格式错误限次重试”，且通过 `LabelOnly` / `IndexedStep` 严格防住了偷读受控样例手写答案，整体架构与证据诚信度良好。下文「一、二」记录本轮**已实现范围内**经实测复现的 6 个真实缺陷；「三」记录对照设计文档与实施计划的**需求偏差与未闭环项**；「四」给出建议的修复顺序与 D3/D4 衔接路线。

---

## 一、问题总览

| 编号 | 级别 | 类别 | 标题 | 涉及文件 | 复现状态 |
| --- | --- | --- | --- | --- | --- |
| BUG-01 | 高 | 工具预算崩溃 | 3 条无效补查 + 存在缺口时超出 `MAX_TOOLS=12`，直接 HTTP 400 崩溃并作废已付费首答 | `evidence.py`, `reader.py` | 已在 `c-greet` 复现 |
| BUG-02 | 高 | 补查取证失效 | 补查新源码/定义窗口不映射运行事件；`definition` 混查导致精确 `qualname` 冲突且与提示词格式脱节 | `evidence.py`, `reader.py`, `docs/PHASE_D.md` | 已在 `c-greet` / `appdirs` 与在线实测记录复现 |
| BUG-03 | 高 | 候选对照死锁 | `compare` 触及文件/片段/字符上限时生成 `refs: []` 候选，导致校验必拒并白费一次付费复查 | `evidence.py`, `reader.py` | 已在 `b-click` 复现 |
| BUG-04 | 中-高 | 高频事件截断 | 跨文件 `explain` 模式退回仅取前 100 条事件，丢弃第一轮已修好的首尾取样，裁掉尾部退出/断言事件 | `evidence.py` | 已在 `limit` 与 `b-click` 复现 |
| BUG-05 | 中 | 索引与重试边界 | 选区节点匹配与「取当前行前后两行」冲突；回退节点缺 `node` 键；`selection` 模式不重试结构错误 | `evidence.py`, `reader.py` | 已在 `b-click` / `c-greet` 与最小样例复现 |
| BUG-06 | 中 | 前后端交互与冗余 | 仅 `requests` 首轮误渲空首答；手改行号不勾 `pinSource`；「AI 对照候选」覆写问题且不刷新候选；补查窗口重复发送源码 | `reader.js`, `viewer.html`, `evidence.py` | 已通过代码路径与 `c-greet` / 存档证据复现 |

---

## 二、第二轮真实 Bug 详情

### BUG-01（高）：模型返回 3 条无效补查且存在缺口时，超出 `MAX_TOOLS=12` 触发 HTTP 400 崩溃，整次已付费回答直接丢失

- **位置**：`evidence.py`（L60、L149–L152、L334–L337）、`reader.py`（L379–L390）
- **成因**：
  1. `ReadingPlan.__init__` + `plan()` 首轮本地检索固定消耗 **9 次** `self.lookup(...)`，而全局上限 `MAX_TOOLS = 12`。
  2. 当模型首答同时带有 **3 条 `requests`** 且 `missing` 非空（例如漏引某个运行，或某条结论引用无效）时，`reader.py` L380 调用 `plan.supplement(requests)`，对 `requests[:3]` 每项先执行一次 `self.lookup('受限补查')`，计数正好达到 `12 / 12`。
  3. 若这 3 条请求均未获得新增证据（符号未命中、越界或预算满），`plan.supplement(requests)` 返回 `False`；代码继续落入 L389 调用 `plan.lookup('核对已授权的候选与场景')`（第 13 次），触发 `ValueError('只读查询预算已用完')`，被 `serve.py` 映射为 **HTTP 400**，整次已计费的模型回答被直接抛弃。
- **实测复现**：
  - 在 `reports/web/c-greet/atlas.json` 上以 `mode='explain'`、选择前 2 次运行，模拟模型首答返回 1 条仅含运行 A 的步骤 + 3 条未命中的 `definition` 请求（`click.core.NoSuch1/2/3`）：
  - 实测抛出 `ValueError: 只读查询预算已用完`。
- **修复建议**：
  1. 将 L389 内部校对改为不占用外部 `MAX_TOOLS` 预算（或把 `MAX_TOOLS` 为内部复核预留 1 次，或在 `len(plan.tools) >= MAX_TOOLS` 时不再继续 `lookup` 而直接返回已校验的 `result` 与说明）。
  2. 补充回归测试：覆盖“3 条无效 `requests` + `missing` 非空”路径，确保不崩且保留有效结论。

---

### BUG-02（高）：补查新增源码/定义窗口后不映射运行事件；`definition` 符号匹配存在精确 `qualname` 冲突且提示词格式脱节

- **位置**：`evidence.py`（L334–L357）、`reader.py`（L210）、`docs/phase-d-evidence.json`（L945–L955）
- **成因与实测复现**：
  1. **补查新窗口 0 事件**：
     - `supplement()` 处理 `definition`（L339–L344）和 `source`（L345–L348）时只调用 `self.window(...)` 扩大 `sources`，**从未调用 `self.add_event(...)` 将已选运行 A/B/C 落在该新窗口内的事件映射进去**。
     - 在 `c-greet` 实测：选择运行 A、B 后调用 `plan.supplement([{'kind': 'definition', 'symbol': 'Context.exit'}])`，成功新增 `('src/click/core.py', 815, 823)`，真实运行 B 在该区间内有 **5 条事件**（`B#1486, B#1487, B#1496, B#1500, B#1501`），但补查后 `runs['B']['events']` 新增事件数为 **`0`（`[]`）**。
     - 模型在首次预览中根本看不到未映射事件的 `seq`，不可能凭空猜出 `{"kind": "event", "run": "B", "seq": 1486}`；结果即使用户二次确认并付费重发，模型仍无法验证新源码是否被本次运行实际执行。
  2. **精确 `qualname` 被同名方法误判为歧义**：
     - `evidence.py` L341 在同一过滤条件中混查 `symbol in (n['qualname'], n['id'], n['name'])`，未区分优先级。
     - 实测真实报告：
       - `appdirs`（`3935160d0aea4a208192e88754ccd634`）：查精确 `qualname` `'user_cache_dir'` 或 `'user_data_dir'`（精确 `qualname` 各仅 1 个），因同时撞上 `AppDirs.user_cache_dir` / `AppDirs.user_data_dir` 的 `n['name']`，`len(matches) == 2` 被拒；
       - `c-greet`（Click）：查精确 `qualname` `'echo'`（精确 `qualname` 仅 1 个），因撞上同名方法 `n['name'] == 'echo'`，`len(matches) == 2` 被拒。
  3. **提示词「完整限定名」与快照格式不一致**：
     - `reader.py` L210 提示模型 `{"kind":"definition","symbol":"完整限定名"}`，但快照中的 `qualname` 不带模块前缀（为 `Command.make_context`），而 `sites.*.targets` 给出的是节点 ID（如 `src/click/core.py:1266:5`）。
     - 在本轮 GLM-5.3 真实在线测试中（`docs/phase-d-evidence.json` L947），模型按提示写出 `{"kind": "definition", "symbol": "click.core.Command.make_context"}`，命中 **0 个节点**（而 `Command.make_context` 和 `src/click/core.py:1266:5` 均为唯一命中 1 个）。
- **修复建议**：
  1. `supplement()` 在新增 `definition` 或 `source` 窗口后，按剩余字符与每运行 100 条预算同步映射已选运行落在新窗口内的事件（同样在二次确认预览的 `addedEvidence` 中高亮展示给用户）。
  2. `definition` 按 `id` → `qualname` → `name` 分级匹配：先查精确 `id`，无命中再查精确 `qualname`，最后再查 `name`；每一级仅在命中数为 1 时生效，避免精确限定名被其他类的同名方法遮蔽。
  3. 修改 `AGENT` 提示词，明确写明 `symbol` 可直接复制 `sites.targets` 中的节点编号（如 `src/click/core.py:1266:5`）或不带模块前缀的限定名（如 `Command.make_context`）。

---

### BUG-03（高）：`compare` 模式触及文件/片段上限时生成 `refs: []` 死锁候选，导致校验必拒并白费一次付费复查

- **位置**：`evidence.py`（L258–L291）、`reader.py`（L308–L321）
- **成因与实测复现**：
  1. `compare` 模式允许用户最多选择 5 个候选（`feature_ids`），同时可勾选「包含当前选区」或附带运行，而首轮硬限 `5` 个文件 / `9` 段 / `13500` 字符。
  2. `evidence.py` L263 在窗口分配成功前就把每个候选写进 `self.payload['candidates'][cid]`；当第 5 个候选落入第 6 个文件或超出字符上限时，`self.around()` 返回 `False`，L290 写出 `self.payload['candidates'][cid]['refs'] = []`。
  3. 进入 `reader.py` L309–L310 时，`checked_items()` 强制要求每个候选 `set(keys).intersection(pool[cid]['refs'])` 非空——对 `refs == []` **数学上恒不成立**。
  4. 在 `reports/web/b-click/atlas.json` 实测：选择 5 个跨文件候选并勾选第 6 个文件选区，`F5` 生成 `refs: []`；模拟模型对 F1–F5 全部作答，结果触发 **2 次模型调用**（第二次提示词把 `{"F5": []}` 传给模型要求修正），最终仍丢弃 `F5` 并返回 `unknowns: ['候选与引用未对应', 'F5 缺少对照依据']`。
- **修复建议**：
  1. 在 `plan()` 结束候选装配后，若某候选 `refs` 为空，将其从 `payload['candidates']` 移除并在 `warnings` 中记录“候选 X 因文件或字符预算限制未纳入本次对照”；或为选定 `feature_ids` 优先保证每个候选至少 1 个最小窗口后再分配其他上下文。
  2. 在 `checked_items()` 中对 `not pool[cid]['refs']` 做防御性跳过，绝不因空引用集合触发无效复查。

---

### BUG-04（中-高）：跨文件 `explain` 模式丢弃了第一轮的首尾事件取样，高频循环直接裁掉尾部退出与断言事件

- **位置**：`evidence.py`（L322–L329）
- **成因与实测复现**：
  1. 第一轮修复 BUG-05 时已在 `reader.py` L72–L75 实现首尾各半取样（`rows[:limit//2] + rows[-(limit//2):]`）。
  2. 第二轮 `ReadingPlan.plan()` L324–L329 改回 `for i in range(100): ... self.add_event(p, rows[i], 21500)`，只保留每个运行在选定窗口中的**前 100 条**事件。
  3. 实测真实报告：
     - `reports/web/limit/atlas.json`：`explain` 模式只留 `A#1..A#100`（总计 3000 条），尾部退出事件全丢；
     - `reports/web/b-click/atlas.json`：对补选运行 `test_multiple_default_help`（2704 条事件）在 `explain` 模式勾选 `src/click/_compat.py:488–490` 并询问「为什么加上 `--help` 会提前退出？」，前 100 条在 `A#2058` 耗尽，**关键退出事件 `A#2544`（`decorators.py:564 ctx.exit()`）及尾部断言全部被裁掉**。
- **修复建议**：
  - 对每个运行的窗口内事件列表 `rows` 若超过上限（如 100 条，或因 `21500` 字符预算截断），改为首尾各半取样（并在各场景间交替分配前 50 / 后 50），确保函数返回、异常抛出、提前退出和末尾测试断言不会因中间高频循环被裁光。

---

### BUG-05（中）：选区节点匹配与「取当前行前后两行」冲突；回退节点缺少 `node` 键；`selection` 模式不重试结构错误

- **位置**：`evidence.py`（L103–L108、L250–L252）、`reader.py`（L163–L186、L405–L408）
- **成因与实测复现**：
  1. **选区起始行漏判函数归属**：`evidence.py` L251 仅检查 `n['line'] <= sel['start'] <= n['end']`。而前端 `#useLine`（「取当前行及前后两行」）当光标停在函数定义行（或带装饰器定义）时会生成 `start = line - 2`。在 `b-click` 的 `_make_text_stream`（`src/click/_compat.py` L19–37）实测：传 `start=19, end=21` 能提取其调用点 `get_best_encoding`；传 `start=17, end=21` 时节点完全未命中，`get_best_encoding` 从 `sites` 与 `spans` 消失。
  2. **无入口回退节点缺少 `node` 键**：`evidence.py` L104–L106 当 `overview.entries` 为空回退到 `graph['nodes']` 时直接写 `target=entry`（不含 `node` 字段，与 L91 的 `dict(node, node=node['id'])` 不一致），导致 L264 `self.nodes.get(target.get('node'))` 为 `None`，跳过两跳静态路径检索。
  3. **`selection` 模式未覆盖结构错误重试**：`reader.py` L405–L408 仅在 `complete()` 抛 `FormatError` 时重试，但 `verify_answer()`（L164/L185）遇到非法 JSON 结构（如返回数组 `[1, 2, 3]` 或空对象 `{}`）抛 `RuntimeError`，导致实测 `calls: 1` 直接失败不重试。
- **修复建议**：
  1. `evidence.py` L251 改为区间重叠判断：`(n.get('first') or n['line']) <= sel['end'] and n['end'] >= sel['start']`。
  2. `evidence.py` L106 回退节点补上 `'node': entry.get('node') or entry.get('id')`。
  3. `verify_answer()` 对格式/结构无效改抛 `FormatError`，并在 `respond()` 的 `selection` 分支把 `verify_answer()` 纳入有限 1 次重试。

---

### BUG-06（中）：前端交互与状态四处瑕疵，以及补查源码重叠重复发送

- **位置**：`reader.js`（L211–L240、L281–L329）、`viewer.html`（L117–L125）、`evidence.py`（L168–L183）
- **具体现象**：
  1. **仅返回 `requests` 时误渲染空首答卡片**：当模型首轮只提出补查请求（`{"requests": [...]}`、无 `steps`/`candidates`）时，`agent_response()` 返回 `status: 'needs_confirmation', steps: [], unknowns: ['运行 A 缺少观测引用']`（已在 `c-greet` 复现）；`reader.js` L314 无条件调用 `renderAnswer()`，在页面渲染一张只有“缺少观测引用”的误导性卡片，并提示“已保留首次回答”及显示“不发送新增资料，保留已有回答”按钮。
  2. **手动改起止行号不触发勾选「包含当前选区」**：在 `explain`/`compare` 模式下，`#sourceBox`（起止行输入框）始终可见可编辑，但 `#pinSource` 默认未勾选；拖选代码或点 `#useLine` 会勾上 `#pinSource`，直接在 `#fromLine`/`#toLine` 改数字却不会勾选，导致用户手输的行号被静默忽略。
  3. **「AI 对照候选」覆写已有问题且候选下拉不随输入刷新**：`reader.js` L232 无条件执行 `$('askText').value = $('question').value`，若概览搜索框为空会直接清空 `#askText` 里原本输入的问题；且 `#qaCandidates` 仅在切换模式 `modeChanged()` 时填充一次，在 `compare` 模式下修改 `#askText` 不会重新按新问题排序候选。
  4. **补查源码片段完全包含旧片段时重复发送并签发双键**：已在 GLM-5.3 实测记录中出现（`docs/phase-d-evidence.json` L1061–L1089）：补查 `S7: src/click/decorators.py 551–575` 完全覆盖 `S1: 560–568` 和 `S4: 572–574`，同一段代码发送两遍，挤占字符预算。
- **修复建议**：
  1. 首轮 `needs_confirmation` 若 `steps`/`candidates` 均为空，跳过 `renderAnswer()`（或仅显示“模型请求补充以下证据后再作答”），不渲染空首答卡片、提示文案不称“已保留首次回答”。
  2. 在 `#fromLine`/`#toLine` 的 `input`/`change` 事件中自动勾选 `#pinSource`（或在未勾选 `#pinSource` 时将 `#sourceBox` 折叠/置灰以防误解）。
  3. `#compareEntrances` 仅在 `$('question').value.trim()` 非空时写入 `#askText`；在 `compare` 模式下编辑 `#askText` 时（保留当前已选项前提下）刷新未选候选排序。
  4. 补查源码与已有片段重叠时至少只补新增行（或去重合并后保留旧键映射），减少重复字符消耗。

---

## 三、对照设计文档与实施计划的需求偏差与未闭环项

以下四项不属于局部代码崩溃，但直接关系到 [CodeAtlas-Design.md](./CodeAtlas-Design.md) 与 [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md) 的验收闭环：

1. **用例 11 / D1–D2 勾选状态超前：含运行事件的同输入双模型对照尚未闭环**
   - `IMPLEMENTATION_PLAN.md` L131–L132 已将 `D1`、`D2` 标为 `[x]`，但截至 `9779049`：
     - **第二轮三场景题（`explain`）**：DeepSeek 成功，OpenKodo `glm-5.3` 两次均返回 HTTP 503，**没有第二模型的成功回答**；
     - **第一轮两运行题（`selection`）**：DeepSeek 仅有旧版输入（无 `qualname`/`frame_id`），GLM-5.3 是新版 `revised_input`，两者输入不同；
     - 当前唯一双模型同输入成功的只有**不含运行事件**的静态 `compare` 题。
   - **建议**：至少在 `revised_input` 上补跑一次 DeepSeek，或在三场景题完成二号模型成功实测（若 OpenKodo `glm-5.3` 对 ~12 KB 输入持续 503，需评估缩减上下文验证或更换更稳定的第二模型配置），再将 D1/D2 与用例 11 标记为自测闭环。

2. **非 `--help` / 陌生项目的跨文件检索与自然语言定位存在明显盲区（R2 / 用例 03 泛化）**
   - **英文库中文提问落空**：在 `appdirs` 报告上以 `explain` 模式提问「用户缓存目录是怎么计算的？」（附带 76 条事件的运行），因触发词 0 命中回退到高频测试字面量 `MyApp`/`MyCompany`，初始预览只含 `test/test_api.py` 和 `README.rst`，**`appdirs.py` 主实现一行未进预览**（而模型若补查 `user_cache_dir` 又会被 BUG-02 拦下）。
   - **多触发词自然语言在 `explain` 模式被同词挤掉**：在 `subcast` 报告上以 `explain` 模式提问「字幕怎么送去翻译？」，`evidence.py` L253 截断 `pool = pool[:2]`；因 2 字词「字幕」和「翻译」得分相同，前 2 项全是「字幕」，直接裁掉了「翻译」候选（`SelectionTools.tsx`）。建议 `pool` 截取前按 `trigger` 做一次多样性优先。
   - **默认模式下两跳静态路径被计算后丢弃**：`evidence.py` L274–L281 消耗 1 次查询找出两跳静态调用边，但在默认 `follow_external=False` 时 L302 把跨文件调用点全部跳过且不展开目标定义（这也是 `compare` 题里 `C2: self.make_context` 未带目标定义、迫使 GLM 发起补查的原因）。建议在预算允许时至少为前 1–2 个高相关已解析跨文件目标补入定义摘要，或避免无效计数。

3. **自动化测试边界缺口：缺少 Agent 模式的 `serve.py` HTTP 集成测试**
   - `test_agent.py` 全部直接调用 `reader.respond()` / `agent_plan()`，未覆盖经由 `serve.py` 的 `POST /report/<key>/preview` → `POST /report/<key>/ask`（返回 `needs_confirmation`）→ 二次 `POST /report/<key>/ask` 确认 → 旧票据重放返回 400 的端到端 HTTP 链路，以及 `preview` 不阻塞 `ASKING` 锁在 Agent 模式下的并发行为。

4. **后续轮次待完成项（计划内，提醒留足时间）**
   - **D3（R7「收起讲解 → 重找代码 → 先预测再揭晓」，用例 12）** 与 **D4（同学同模型对照试用）** 尚未开工——这是设计文档第 1 节定义的“怎样算读懂”以及三分钟答辩演示的核心收官环节，修完本轮缺陷后应立即切入，避免继续在预览器细节上消耗过多时间。
   - 收口前同步更新 `atlas.py`（L57）、`import.html`（L21）、`README.md`（L1）中仍写“C 阶段”的标题文案，并清理根目录遗留的旧版 `atlas.html` / `atlas.json`。

---

## 四、建议修复与推进顺序

1. **先修 4 个高优先级核心缺陷（保证第二轮 Agent 闭环可靠）**：
   - 修 BUG-01（防止 3 条无效补查 + 缺口触发 `MAX_TOOLS` 400 崩溃）；
   - 修 BUG-02（补查新窗口同步映射运行事件、`definition` 按 `id → qualname → name` 分级匹配、更新 `AGENT` 符号格式示例）；
   - 修 BUG-03（`compare` 剔除无 `refs` 候选，消除死锁与浪费调用）；
   - 修 BUG-04（`explain` 恢复首尾事件取样，防止循环裁掉尾部退出与断言事件）。
2. **顺手修 2 个体验/边界缺陷并补 HTTP 回归**：
   - 修 BUG-05（选区区间重叠、回退节点补 `node` 键、`selection` 模式结构错误重试）；
   - 修 BUG-06（空首答不误渲卡片、改行号自动勾 `pinSource`、「AI 对照候选」不清空已有问题且刷新候选、补查重叠片段去重）；
   - 在 `test_agent.py` 补充 `serve.py` Agent 二次确认 HTTP 集成测试，在 `test_reader.js` 补充上述前端状态回归，并改善多触发词去重与无命中时优先从已选运行热点函数拉取源码。
3. **补齐含运行事件的同输入双模型对照后，立即进入 D3 与 D4**：
   - 完成一份带运行事件的同输入双模型成功对照（更新 `docs/PHASE_D.md` 与 `docs/phase-d-evidence.json`）；
   - 随即开展 **D3（「进入自测 / 收起讲解 / 重找代码 / 先预测再揭晓」，建议独立 `practice.js` 模块）** 与 **D4（同学对照试用 + V0.5 用例 01–12 总表收口）**。
