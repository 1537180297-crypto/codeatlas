# D3-A 自测与实证记录（AI 项目导览、业务功能发现与逐步源码/术语讲解）

- **日期**：2026-12-25
- **分支**：`feature/phase-d-agent`（最终自测与验收基线 `cfe9536`）
- **当前版本**：`d3a-v3` / `guide-v3` / `walkthrough-v3`
- **状态**：**2026-12-25 用户已亲自验收通过并正式封箱**；即日起冻结 `guide.py`、`reader.py`、`serve.py` 核心逻辑，不再修改 D3-A 边缘问题或重跑付费模型。

---

## 一、第三轮复审闭环摘要（`d3a-v3`）

在保留 `03142fd` 核心底座的基础上，针对第二轮复审报告提出的 **4 高 / 8 中 / 3 低共 15 项问题** 逐一完成修复：

1. **全量外发脱敏与行号不变式（R3-H01）**：
   - [guide.py](../guide.py) 扩展键值脱敏覆盖带前缀字段（如 `OPENAI_API_KEY`、`DEEPSEEK_API_KEY`）、短凭证（`>=4` 位，如 `api_key="short12"`）及 `.env` 未加引号单行赋值；
   - 跨行 `Bearer` 脱敏与多行 PEM 私钥脱敏均严格保留原始换行数量（`len(source_lines(redact=False)) == len(source_lines(redact=True))`），杜绝后续源码行号漂移；
   - `resolved_runs.test_id` 同步使用脱敏后的测试名，首次请求与格式重试请求均受同一份脱敏载荷约束。
2. **D3-B 地图主调用点归属与 AST 条件识别（R3-H02）**：
   - [guide.py](../guide.py) 移除 `_site_matches_primary()` 中同义反复的 `_enclosing_node_id(...) == node_id` 回退逻辑：当调用点存在显式 `caller_id`/`defining` 时，严格要求 `node_id` 属于明确归属集合；无法可靠确认（如 Click `CliRunner` 装饰器 `testing.py:485` `caller_id=399:5 != node_id=486:9`）时保持 `primary_site_id=None`，调用点安全归入 `related_site_ids`；
   - 新增 `is_condition_line()`：Python 文件使用标准库 `ast` 精确提取 `If`/`While`/`Match`/`match_case` 行号，杜绝把 `match = flag` 等普通赋值误写入 `condition_refs`；非 Python 语言使用严格语法规则排除普通赋值。
3. **保存令牌防覆盖、并发消费、IO 重试与损坏报告保护（R3-H03、R3-H04、R3-M03、R3-L02）**：
   - [serve.py](../serve.py) 托管未落盘回答时记录目标缓存槽位基线摘要（`expected_prev_digest`），每次落盘写入唯一 `saved_revision`，旧令牌在 `BUSY` 锁内校验槽位已更新时返回 **409 冲突**，绝不覆盖较新的已付费回答；
   - 新增 `claim_unsaved_result()` / `release_unsaved_result()` 原子领取机制，并发提交同一令牌至多 1 次写入成功（其余 409/400）；
   - `persist_ai_cache_detailed()` 返回显式结果状态码（`ok`/`html_failed`/`busy`/`io_error`/`conflict`/`stale`），临时磁盘 I/O 错误返回 500 并保留令牌至正常过期以便重试；
   - 新增 `validate_report_graph()` 与 `export_derived_files()`：`/export` 在内存中完成结构校验、HTML 渲染与摘要构建后才原子替换派生文件，绝不重写权威 `atlas.json`，磁盘 JSON 损坏（`[]` 或缺字段对象）返回 400 且原离线 HTML 逐字节保持不变；`/export` 与 `/save` 均拒绝显式 `"snapshot_id": null`。
4. **提示词彻底消除具体短编号与绝对化措辞（R3-M01、R3-M08）**：
   - [guide.py](../guide.py) 将 `GUIDE_SYSTEM` 与 `WALKTHROUGH_SYSTEM` 中所有具体短编号示例（含此前残留的 `S1:L401`、`S1:L409`）替换为抽象占位符（`<短编号>`、`S<n>:L<行号>`、`A#<序号>`），并新增正则回归禁止任何具体短编号出现在系统提示词中；
   - 强化规则限制“保证”“永不”“必然”“一定”等绝对化表述，明确要求多场景对照区分“进入后提前返回（`call`/`return`）”与“未调用该函数”；版本升至 `d3a-v3` / `guide-v3` / `walkthrough-v3`。
5. **离线/在线统一缓存校验、每回答独立保存状态与细节修复（R3-M02、R3-M04、R3-M05、R3-M06、R3-M07、R3-L01、R3-L03）**：
   - **R3-M02**：[serve.py](../serve.py) 导出/持久化时写入 `report_key`，[guide.js](../guide.js) 离线与在线统一通过 `isValidGuideDoc()` / `isValidWalkthroughDoc()` 严格校验 `status==='complete'`、`snapshot_id`、`schema_version`、`prompt_version`、`report_key`、`profile`、`model`、`fingerprint` 与 `cache_key` 一致性；服务端 `lookup_business_feature()` 同步校验导览版本与报告归属。
   - **R3-M04**：[guide.js](../guide.js) 废除全局单一 `pendingSave`，将保存/重导出按钮状态严格绑定当前展示回答（`currentPersistenceTarget()` + `syncPersistenceButtons()`），在途未落盘回答切走后带「未落盘」标记留在胶囊栏、切回即可保存，切到已保存讲解自动隐藏按钮，保存期间禁用防重复提交。
   - **R3-M05**：[guide.py](../guide.py) 事件正则改用 ASCII 边界（修复 `实测B#1485抛出异常` 中文紧邻漏报），区间检查直接扫描已授权事件集合（支持任意跨度长区间及前/后置事件类型），变量检查纳入标题与数字取值（`实际观测 count=3`），并排除“若 flag 为真”类静态条件说明误降级。
   - **R3-M06**：[reader.py](../reader.py) `parse_sse()` 一旦收到 `length`/`content_filter` 等异常 `finish_reason` 立即抛出 `FormatError`，杜绝被后续 `stop` 覆盖。
   - **R3-M07**：[guide.py](../guide.py) 扩充通用中文同义词表（汉语、汉化、英译中、译成、翻成、整集、单集、节目等），全部 14 种 SubCast 自然问法 14/14 稳定命中 `translateEpisode`、引擎分支与 Rust 桥接。
   - **R3-L01 / R3-L03**：[verify_d3a.py](../verify_d3a.py) 新增 `--stats` 统一确定性统计脚本；[test_guide.py](../test_guide.py)、[test_phase_d.py](../test_phase_d.py)、[test_guide.js](../test_guide.js) 补齐 R3-L03 全部 12 类新增回归用例。

---

## 二、干净版 `d3a-v3` 双主角 × 双模型实测矩阵（12/12 单次通过）

完整原始输入摘要、提示词版本、实现指纹、耗时、确定性统计表与校验输出保存在 [phase-d3a-evidence.json](./phase-d3a-evidence.json)（首轮存在 Click 提示词泄题局限的旧档保留于 [phase-d3a-evidence-v1-legacy.json](./phase-d3a-evidence-v1-legacy.json)）。下表全部引用与去重数字直接由 `.\.venv\Scripts\python verify_d3a.py --stats docs/phase-d3a-evidence.json` 生成。

### 2.1 端到端业务卡片工作流（8 组：导览 → 选卡 → 逐步讲解）

| 报告与快照 | 模式 | 模型 | 耗时 | 输入 `sha256` / 规模 | 步数 | 引用出现 / 唯一短编号（源码 / 事件 / 调用点） | 术语 / 桥接 | 位置合法 / 事件偏差 / 人工语义核验 |
| --- | --- | --- | ---: | --- | ---: | --- | --- | --- |
| `subcast` (`44f214b9`) | `guide` | `deepseek-v4-flash` | 11.05s | `e5d06cf97358`（77 文件 / 13,976 字） | — | 6 模块、7 张业务卡片 | — | 100% 合法，无噪声卡片 |
| `subcast` (`44f214b9`) | `guide` | `glm-5.3` | 42.62s | `e5d06cf97358`（同输入） | — | 6 模块、8 张业务卡片 | — | 100% 合法，无噪声卡片 |
| `subcast` (`44f214b9`) | `walkthrough` | `deepseek-v4-flash` | 14.70s | `4802809db65c`（7 文件 / 13,963 字） | 6 | 28 / 28（25 源码 / 0 事件 / 3 调用点） | 8 / 4 | 100% / 0 偏差 / 0 绝对化 `fact` |
| `subcast` (`44f214b9`) | `walkthrough` | `glm-5.3` | 48.02s | `6405ac752343`（7 文件 / 14,007 字） | 7 | 47 / 46（42 源码 / 0 事件 / 4 调用点） | 10 / 4 | 100% / 0 偏差 / 0 绝对化 `fact` |
| `c-greet`（受控样例） | `guide` | `deepseek-v4-flash` | 9.91s | `dd0f139d5853`（29 文件 = 19 摘要 + 10 依赖 / 6,502 字） | — | 8 模块、7 张业务卡片 | — | 100% 合法，覆盖 `--help` |
| `c-greet`（受控样例） | `guide` | `glm-5.3` | 30.08s | `dd0f139d5853`（同输入） | — | 8 模块、8 张业务卡片 | — | 100% 合法，覆盖 `--help` |
| `c-greet`（受控样例） | `walkthrough` | `deepseek-v4-flash` | 13.64s | `4315abdd01d5`（5 文件，3 运行 / 20,605 字） | 7 | 54 / 50（26 源码 / 21 事件 / 3 调用点） | 9 / 0 | 100% / 0 偏差 / 0 绝对化 `fact` |
| `c-greet`（受控样例） | `walkthrough` | `glm-5.3` | 68.49s | `8b973d72a857`（4 文件，3 运行 / 13,805 字） | 7 | 89 / 79（32 源码 / 42 事件 / 5 调用点） | 14 / 0 | 100% / 0 偏差 / 0 绝对化 `fact` |

### 2.2 严格同输入双模型逐步讲解对照（4 组：完全相同 `input_sha256`）

| 报告与提问 | 共同 `input_sha256` / 规模 | 模型 | 耗时 | 步数 | 引用出现 / 唯一短编号（源码 / 事件 / 调用点） | 术语 / 桥接 | 位置合法 / 事件偏差 / 人工语义核验 |
| --- | --- | --- | ---: | ---: | --- | --- | --- |
| `c-greet`：「为什么加上 `--help` 选项就提前退出？」 | `dc8bc2604785`（6 文件，3 运行 / 18,001 字） | `deepseek-v4-flash` | 8.56s | 7 | 41 / 40（17 源码 / 21 事件 / 2 调用点） | 8 / 0 | 100% / 0 偏差 / 完整覆盖 `main → get_help_option → show_help → ctx.exit()` |
| `c-greet`：「为什么加上 `--help` 选项就提前退出？」 | `dc8bc2604785`（同输入） | `glm-5.3` | 51.42s | 5 | 41 / 40（15 源码 / 22 事件 / 3 调用点） | 8 / 0 | 100% / 0 偏差 / 准确区分变量推测与 `B#1554-1555` 事件 |
| `subcast`：「整期字幕怎么翻译？」 | `abbce11698a2`（8 文件，静态 / 13,699 字） | `deepseek-v4-flash` | 15.80s | 6 | 27 / 27（27 源码 / 0 事件 / 0 调用点） | 11 / 3 | 100% / 0 偏差 / 覆盖 `jobs.ts`、`ai.ts`、`api.ts` 与 Rust 桥接，无绝对化误述 |
| `subcast`：「整期字幕怎么翻译？」 | `abbce11698a2`（同输入） | `glm-5.3` | 52.83s | 7 | 97 / 97（90 源码 / 0 事件 / 7 调用点） | 14 / 3 | 100% / 0 偏差 / 覆盖双引擎、记忆回填、流式分组、润色与共享库 |

**汇总（`verify_d3a.py --stats` 确定性口径）**：8 份逐步讲解共 **52 步**、**424 次引用出现**、各讲解内部按授权短编号去重合计 **407 个唯一短编号**（含 **274** 源码位置、**106** 事件编号、**27** 调用点编号）、**7 个主调用点**（7/7 严格归属匹配）、**21 个关联调用点**、**49 条 AST/语法核验条件引用**、**82 张术语卡片**、**14 条跨语言静态候选桥接**；**0 处事件类型偏差、0 处 `fact` 绝对化措辞、0 处提示词具体短编号泄露**，且两份物理离线 `atlas.html` 与当前代码重渲染结果逐字节一致。

---

## 三、自动化与真实 Chromium 复验结果

- **Python 全量单测**：`.\.venv\Scripts\python -m unittest -v` 共 **118 项**（**109 通过**，**9 跳过**，0 失败；跳过项为 8 项 Docker/gVisor 沙箱集成测试与 1 项 POSIX 权限测试），覆盖 R3-L03 全部 12 类新回归（含 `CliRunner` 装饰器主调用点、`match = flag`、带前缀/短密钥与跨行 Bearer 保持行号、旧令牌 409 防覆盖、临时 IO 失败留令牌、并发令牌仅写一次、损坏 JSON 不毁 HTML、SSE 异常结束后紧跟 `stop`、中文紧邻事件与长区间、SubCast 14 种问法、`test_replay_online_evidence`）。
- **Node 前端测试与语法检查**：`node --check playback.js viewer.js reader.js guide.js` 与 `node --test test_playback.js test_reader.js test_guide.js` 共 **25/25 全部通过**（含 R3-M02 离线/在线 9 字段篡改拦截与 R3-M04 未落盘保存按钮双场景）。
- **真实 Chromium 复验（Chromium CDP 无头）**：
  1. **物理离线 `file://` 打开 `c-greet/atlas.html` 与 `subcast/atlas.html`**：`g.report_key` 校验生效、0 次外部网络请求、0 页面异常、0 重复 HTML ID、在线控件全部隐藏；缓存卡片展开/跳转/返回通过；切点无缓存卡片完全清空旧讲解；Click 空 `__init__.py` 显示 `文件级定位 · 基础解析与显式导入 · 空文件`（无 `L1`）。
  2. **在线延迟响应与 R3-M04 双场景复验**：DeepSeek Q1 在途预览改 Q2 切 GLM 0 次 `/ask`；在途 DS 讲解切走后返回 `cached=false` 不覆盖当前 GLM 视图且不泄露保存按钮，点击「未落盘」胶囊后保存按钮准确出现，切回已保存 GLM 胶囊自动隐藏，切回点击保存准确提交 `tok-slow-ds`。

---

## 四、最终收口微修、验收实测与用户结论（基线 `cfe9536`）

1. **最终收口微修（净增 23 行业务代码，零付费调用）**：
   - [guide.py](../guide.py)：脱敏增加 C 级关键词快检与左边界锚定、排除全大写常量误脱敏（SubCast 541 文件脱敏由 `3.039s` 降至 **`0.427s`**，检索构建由 `2.222s` 降至 **`0.503s`**）；模块级无所属节点调用（如 `src/click/_compat.py:13`）不再充当 `primary_site_id`，仅保留在 `related_site_ids`。
   - [serve.py](../serve.py)：`validate_report_graph()` 增补 `sources`/`runs`/`events`/`nodes`/`edges` 内部类型校验；抽象 `_atomic_write_text()` 在 `finally` 清理残留 `.tmp`；落盘 `atlas.json` 前先行校验摘要；`/save` 异常路径释放 `in_flight` 防止令牌卡死。
   - [reader.py](../reader.py)：`parse_sse()` 记录 `prev_finish` 拒绝重复 `stop` 块追加正文。
   - [guide.js](../guide.js)：缓存指纹长度收紧为 64 位，异步保存回调仅在当前视图仍为发起保存的回答时写入状态栏；同步刷新 Click 与 SubCast 两份离线 `atlas.html`。
   - 历史归档：从 `03142fd` 原样导出 [phase-d3a-evidence-v2-legacy.json](./phase-d3a-evidence-v2-legacy.json)（`441 / 431`）。
2. **最终全量验收测试结果（基线 `cfe9536`）**：
   - Python 全量单测 **118 项（109 通过 / 9 跳过 Docker & POSIX / 0 失败，16.32s）**；Node 语法与单测 **26/26 通过**；`atlas.py demo --trace-trusted main.py` 通过（输出 `72`）；
   - **29/29** 历史报告全部构建成功且在预算内；**12/12** 组 v3 实证输入 SHA-256 逐字节重建一致；两份离线 `atlas.html` 与当前代码重渲染逐字节一致；
   - 真实 Chromium 离线与在线实测通过（0 页面异常、离线 0 网络请求、`#returnTo` 精确恢复、在线方案 A 确认条与本地缓存复用均正常）。
3. **已知边界（主动不作过度工程化，记录备查）**：
   - 外发脱敏针对公开仓库常见凭据模式提供尽力兜底，不替代专业语法级密钥扫描器；
   - Python 条件行采用 AST 精确识别，其余语言采用保守行级语法匹配；
   - 程序严格核验结构化短编号引用的存在性与归属，自然语言正文语义与跨语言候选仍须读者对照原文核实。
4. **用户验收结论**：**通过并正式封箱（2026-12-25）**。项目负责人已亲自确认 D3-A 验收通过，冻结后端底座（`guide.py`、`reader.py`、`serve.py`），不再修改 D3-A 边缘问题，正式进入极简可控版 D3-B 开发。
