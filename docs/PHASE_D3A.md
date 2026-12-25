# D3-A 自测与实证记录（AI 项目导览、业务功能发现与逐步源码/术语讲解）

- **日期**：2026-12-25
- **分支**：`feature/phase-d-agent`（基于需求对齐提交 `4810c21`）
- **当前版本**：`d3a-v2` / `guide-v2` / `walkthrough-v2`（核心实现指纹 `df4b9c183575a702258748525e42467c05f5d021b50e09f15ff89eeab2569339`）
- **状态**：已完成第二轮代码审查全部 18 项问题（7 高 / 8 中 / 3 低）修复、全量回归与干净 v2 双模型实测，待复审与用户页面验收（尚未勾除 D3-A 最终验收项）

---

## 一、实现与审查闭环摘要（`d3a-v2`）

本轮针对代码审查报告提出的 **H-01～H-07、M-01～M-08、L-01～L-03** 共 18 项问题逐一闭环修复：

1. **防泄题与全量外发脱敏（H-01、H-02）**：
   - 将 `WALKTHROUGH_SYSTEM` 示例彻底替换为与验收仓库无关的虚构文件与编号（`sample_router.py:48` / `A#12` / `A#13` / `enabled`），并升级至 `guide-v2` / `walkthrough-v2` / `d3a-v2`；新增覆盖最终传给 `complete()` 提示词（含格式重试）的防泄题单测。
   - 保留首轮旧存档于 [phase-d3a-evidence-v1-legacy.json](./phase-d3a-evidence-v1-legacy.json) 并明确标注其 Click 提示词泄题与旧版地图契约局限。
   - 在分行开窗前对完整文本执行保留行号的多行私钥块脱敏，修复 JSON 带引号键（`"api_key": "..."`）与紧邻中文的 `sk-...` 匹配，并递归脱敏 `GuidePlan` / `WalkthroughPlan` 所有外发文本字段（含自由问题、卡片摘要、运行标签与元数据），保证预览、指纹与实际发送内容完全同一份。
2. **异步授权竞态与缓存指纹一致（H-03、H-04）**：
   - [guide.js](../guide.js) 分离预览序号与视图序号，统一 `invalidateGuidePreview()` / `invalidateWalkPreview()`：在途预览期间只要修改问题、切换模型、点击缓存胶囊、关闭面板或 `/check` 新增运行记录，旧预览立即作废；确认发送前再次核对当前模型、快照、目标、问题与运行集合；慢响应仅写缓存不覆盖新视图。
   - `make_walkthrough_cache_key()` 直接由 `canonical_fingerprint()` 派生，包含报告归属、快照、模型、模式、版本、原始检索目标（含 `guide_profile` / `guide_id` / `feature_ids` / `runs`）、运行集合与最终脱敏载荷；自由问题保留原始大小写（区分 `-h` 与 `-H`）；缓存读取严格校验版本、模型、报告归属与指纹。
3. **符号授权边界与 D3-B 地图数据契约（H-05、H-06）**：
   - `verify_guide()` 精确符号锚点严格限制在当前 `plan.refs` 实际签发的 AST 节点与非 AST 符号集合内；未展示符号（如已授权文件内未展示的 `pass_context`）一律退回 `anchor_level='file'` 并清除 `entry_symbol`。
   - `verify_walkthrough()` 分离 `primary_site_id`（`site_id` 兼容别名）与 `related_site_ids`，仅当调用点在文件、行号与所属节点三者均匹配主引用时才写入主调用点；`condition_refs` 仅保留真实匹配条件语法的非测试源码行，无法核验时保持空数组由 D3-B 地图显式展示缺口。
4. **SubCast 多措辞主链路与跨行桥接（H-07）**：
   - 统计含嵌套闭包在内的真实出度与上层调用关系，允许强相关跨文件核心编排函数进入第二主窗口；实测“英语字幕怎么变成中文的？”“字幕翻译”“整期字幕翻译”“整期字幕怎么翻译？”“一整期播客的字幕是怎么翻译的？”“批量翻译”全部稳定命中 `translateEpisode`、引擎分支与 Rust 跨语言桥接。
   - `_find_member_def()` 计算成员方法完整定义行范围（支持跨行箭头函数与块体），修复 `api.ts:253 shareTranslation` → L254 `invoke("share_translation")` 跨行桥接，同时严格按文件隔离 `focus_set` 杜绝邻近无关命令误匹配。
5. **持久化恢复、结构/语义/SSE 校验与边界修复（M-01～M-08、L-01～L-03）**：
   - **M-01 / L-02**：[serve.py](../serve.py) 区分「`BUSY` 超时仅存内存（`cached=false` + 服务端托管 `save_token`）」与「JSON 已落盘但 HTML 失败（`cached=true, offline_exported=false`）」；新增零模型调用的 `POST /report/<key>/save` 落盘恢复接口，前端仅在对应状态显示「保存当前回答到本地」或「重新导出离线页面」；`POST /report/<key>/export` 严格校验 JSON 正文、字段白名单与 `snapshot_id`，并脱敏底层文件系统错误。
   - **M-02 / M-03**：持久化 `request_target`（含原始 `guide_profile`、`business_feature_id` 或原始 `question`），跨模型重新讲解准确恢复原始参数；离线/在线切换无缓存卡片立即清空旧讲解标题、元信息与步骤。
   - **M-04 / M-05 / M-06 / M-07**：强制讲解步骤 3–7 步（少于 3 步标 `incomplete` 且不污染持久缓存，超过 7 步截断）、导览至少 1 个有效模块、所有非预期字段类型统一转 `FormatError`；扩展变量取值降级规则（区分源码字面量与运行取值）并支持事件区间感知的显式事件类型偏差检出；加固 `read_sse()` / `parse_sse()` 拒绝非法 `choices`/`delta.content`/异常 `finish_reason`/非法 UTF-8；运行元数据预留预算并复核 22,000 字符硬上限，文件数准确区分源码摘要文件与依赖元数据路径。
   - **M-08 / L-01 / L-03**：[verify_d3a.py](../verify_d3a.py) `--live` 不带 `--persist` 时始终同步内存图、保留失败步骤诊断并输出含核心源码 SHA-256 的实现唯一指纹；[viewer.js](../viewer.js) / [guide.js](../guide.js) 对空文件展示「文件级定位 · 空文件」，不再出现虚构 `L1`。

---

## 二、干净版 `d3a-v2` 双主角 × 双模型实测矩阵（12/12 单次通过）

完整原始输入摘要、提示词版本、实现指纹、耗时、校验输出与缓存状态均保存在 [phase-d3a-evidence.json](./phase-d3a-evidence.json)（首轮存在提示词泄题局限的旧档保留于 [phase-d3a-evidence-v1-legacy.json](./phase-d3a-evidence-v1-legacy.json)）。

### 2.1 端到端业务卡片工作流（8 组：导览 → 选卡 → 逐步讲解）

| 报告与快照 | 模式 | 模型 | 请求/耗时 | 核心核对结果 |
| --- | --- | --- | --- | --- |
| `joeseesun/subcast` (`44f214b9`) | `guide` | `deepseek-v4-flash` | 1 次，10.83s | `sha=12a516dc24c3`（77 文件 / 13,983 字），6 模块、7 张业务卡片，已缓存并导出离线 HTML |
| `joeseesun/subcast` (`44f214b9`) | `guide` | `glm-5.3` | 1 次，28.16s | 同输入 `sha=12a516dc24c3`，5 模块、8 张业务卡片，已缓存并导出离线 HTML |
| `joeseesun/subcast` (`44f214b9`) | `walkthrough` | `deepseek-v4-flash` | 1 次，16.14s | 6 步、38/38 有效引用、8 张术语卡、4 条跨语言静态候选桥接，0 事件偏差 |
| `joeseesun/subcast` (`44f214b9`) | `walkthrough` | `glm-5.3` | 1 次，65.42s | 7 步、55/54 有效引用、13 张术语卡、4 条跨语言静态候选桥接（含 `translate_texts` 与 `share_translation`），0 事件偏差 |
| `c-greet`（受控样例） | `guide` | `deepseek-v4-flash` | 1 次，9.00s | `sha=dd0f139d5853`（29 文件 = 19 摘要 + 10 依赖路径 / 6,502 字），8 模块、6 张卡片，锚定 `decorators.py:551` |
| `c-greet`（受控样例） | `guide` | `glm-5.3` | 1 次，23.94s | 同输入 `sha=dd0f139d5853`，8 模块、8 张卡片，锚定 `decorators.py:551` |
| `c-greet`（受控样例） | `walkthrough` | `deepseek-v4-flash` | 1 次，14.77s | 6 步、49/48 有效引用、12 张术语卡、关联全部 3 次运行，独立得出分支差异，0 事件偏差 |
| `c-greet`（受控样例） | `walkthrough` | `glm-5.3` | 1 次，55.66s | 7 步、73/66 有效引用、12 张术语卡、关联全部 3 次运行，独立得出分支差异，0 事件偏差 |

### 2.2 严格同输入双模型逐步讲解对照（4 组：完全相同 `input_sha256`）

| 报告与提问 | 共同 `input_sha256` / 字符量 | 模型 | 请求/耗时 | 核心核对结果 |
| --- | --- | --- | --- | --- |
| `c-greet`：「为什么加上 `--help` 选项就提前退出？」 | `12335253fb75` / 18,680 字（5 文件，3 运行） | `deepseek-v4-flash` | 1 次，17.70s | 7 步、57/51 有效引用、8 张术语卡，覆盖 `core.py` → `decorators.py:560/564` → `parser.py:366`，0 偏差 |
| `c-greet`：「为什么加上 `--help` 选项就提前退出？」 | `12335253fb75` / 18,680 字（5 文件，3 运行） | `glm-5.3` | 1 次，52.48s | 6 步、60/59 有效引用、8 张术语卡，清晰区分三场景与进程/命令退出码，0 偏差 |
| `subcast`：「整期字幕怎么翻译？」（H-07 验证） | `abbce11698a2` / 13,699 字（8 文件，静态） | `deepseek-v4-flash` | 1 次，12.59s | 7 步、41/41 有效引用、7 张术语卡、3 条跨语言桥接，覆盖 `jobs.ts:409/419/435/508/602` 与 `ai.ts:270/307` |
| `subcast`：「整期字幕怎么翻译？」（H-07 验证） | `abbce11698a2` / 13,699 字（8 文件，静态） | `glm-5.3` | 1 次，47.70s | 6 步、68/68 有效引用、11 张术语卡、3 条跨语言桥接，覆盖 `jobs.ts:401/419/508/602`、`ai.ts:267` 与 `ops.rs:2940` |

全 8 份逐步讲解共 **441 条引用（去重 425 条）**，程序化审计确认：**100% 合法引用位置、100% `primary_site_id` 文件/行号/所属节点一致、100% `condition_refs` 为非测试源码条件行、0 处事件类型偏差、0 处提示词泄题**，且与磁盘 `atlas.json` / 物理离线 `atlas.html` 100% 一致。

---

## 三、自动化与真实 Chromium 复验结果

- **Python 全量单测**：`.\.venv\Scripts\python -m unittest -v` 共 **117 项**（**108 通过**，**9 跳过**，0 失败；跳过项为 8 项 Docker/gVisor 沙箱集成测试与 1 项 POSIX 权限测试），覆盖 H-01～H-07、M-01～M-08、L-02～L-03 全部新增回归及 `test_replay_online_evidence`。
- **Node 前端测试**：`node --check playback.js viewer.js reader.js guide.js` 与 `node --test test_playback.js test_reader.js test_guide.js` 共 **25/25 项全部通过**。
- **可信本地演示与历史报告全量扫描**：`atlas.py demo --trace-trusted main.py` 输出 `72`（4 事件、0 warnings）；本机 **29/29** 份历史报告全部成功构建导览与讲解且严格满足字符预算上限；`git diff --check` 通过。
- **真实 Chromium 浏览器复验（CDP 无头实测）**：
  1. **物理离线 `file://` 打开 `c-greet/atlas.html` 与 `subcast/atlas.html`**：0 次外部网络请求、0 页面异常、0 重复 HTML ID、在线控件全部隐藏；缓存卡片展开、引用跳转与「返回上次位置」栈恢复全部通过；**切点无缓存卡片后旧标题、元信息与步骤 100% 清空（M-03）**；打开 Click 空文件 `examples/complex/complex/__init__.py` 显示 `文件级定位 · 基础解析与显式导入 · 空文件`，**无虚构 `L1`（L-01）**。
  2. **在线延迟响应竞态复验（H-03 / M-01 / M-02）**：DeepSeek 发起 Q1 预览并挂起 → 修改为 Q2 并切换 GLM → 放行旧响应 → 确认条保持隐藏、0 次 `/ask`；`/check` 在预览在途期间新增运行 → 放行旧响应 → 确认条保持隐藏、0 次 `/ask`；跨模型点击 GLM 已保存讲解并重讲准确携带 `guide_profile='openkodo'` + `business_feature_id`；模拟 `cached=false` 内存态仅显示「保存当前回答到本地」并隐藏重导出按钮，点击后调用 `/save` 零重复模型请求完成落盘。
