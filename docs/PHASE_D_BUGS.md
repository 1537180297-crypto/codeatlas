# CodeAtlas D 阶段（第一轮开发）审查与问题清单

- **检查对象**：本地分支 `feature/phase-d-agent`（D 阶段第一轮提交 `c5b52cf`、`9084b87`，及当前工作区未提交的 OpenKodo 切换改动：`.env.example`、`README.md`、`reader.py`、`test_phase_d.py`）
- **对照基线**：[CodeAtlas-Design.md](./CodeAtlas-Design.md)（第 4、7、8 节）、[IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md)（D1–D4 与用例 03、05、11、12），以及第一轮自测说明 [PHASE_D.md](./PHASE_D.md) 与 [phase-d-evidence.json](./phase-d-evidence.json)
- **检查日期**：2026-12-24
- **复现环境**：Windows Python 3.12.4 + Node.js；68 项 Python 单测中 Windows 运行 59 项通过（9 项为 POSIX 权限 / 需 `CODEATLAS_INTEGRATION=1` 的集成项跳过），`node --check playback.js viewer.js reader.js` 与 7 项 `node --test test_playback.js` 全部通过；未追加外部付费模型请求，已基于真实报告（`c-greet`、`b-click`、`limit`、`subcast`）与 `.playwright-cli` 实测快照做本地脚本复现与代码审查

> 说明：本清单面向 **D 阶段第一轮开发**（单文件 1–80 行选区预览、双运行对照问答、引用校验与回放跳转）。第一轮的核心安全边界整体扎实——密钥仅留服务端且不进提示词、`stamp` 绑定预览内容防篡改、模型输出全程走 `textContent` 防 XSS、离线 HTML 自动停用在线问答。下文「一、二」仅记录本轮**已实现范围内**经代码审查与实测复现的真实缺陷；本轮明确尚未开工的 D 阶段后续功能单列在「三、第一轮边界与后续轮次待办（非本轮 Bug）」。

---

## 一、问题总览

| 编号 | 级别 | 类别 | 标题 | 涉及文件 | 复现状态 |
| --- | --- | --- | --- | --- | --- |
| BUG-01 | 高 | 证据上下文 | 证据抽取丢弃 `qualname`、`frame_id` 及失败原因，已导致 DeepSeek 实测误读 `#331` | `evidence.py`, `reader.py`, `docs/PHASE_D.md` | 已核对 `c-greet` / `subcast` 与 `phase-d-evidence.json` 复现 |
| BUG-02 | 高 | 模型接入 | 第二套模型尚未在线跑通；`service_error()` 吞掉常见错误码；非法密钥被误报为 JSON 或连接错误 | `reader.py`, `docs/PHASE_D.md` | 已通过 Python 模拟复现；在线状态核对一致 |
| BUG-03 | 中-高 | 源码选区 | 源码拖选与行号边界五处缺陷：尾行空行越界、三击多选一行、区外松开失效、首开丢运行同步、空文件产出 `1–0` | `reader.js`, `viewer.js`, `evidence.py` | 已通过真实报告与代码路径确认 |
| BUG-04 | 中 | 回答校验 | `verify_answer()` 将对象/空串形式的 `unknowns` 误改写为「缺引用已隐藏」，且 `null`/超 12 条直接作废整次回答 | `reader.py` | 已通过 Python 最小样例复现 |
| BUG-05 | 中 | 事件上限 | 单次运行选区 >100 条事件硬拒，高频循环行即使只选 1 行也陷入死路 | `reader.py` | 已在真实报告 `limit` 与 `b-click` 复现 |
| BUG-06 | 中 | 前后端交互 | 点击 `L` 源码引用丢函数上下文、发送失败残留预览且禁用确认、非 JSON 报错露出 `SyntaxError`、运行下拉无状态标识 | `reader.js`, `serve.py` | 已结合 `.playwright-cli` 快照与本地服务复现 |
| BUG-07 | 低 | 测试与边界 | 缺少 `/models`、`/preview`、`/ask` 的 HTTP 集成测试与 `reader.js` 单测；两处小边界未防御 | `test_phase_d.py`, `evidence.py`, `reader.py` | 已通过 Python 复现与用例清点确认 |

---

## 二、第一轮真实 Bug 详情

### BUG-01（高）：证据抽取丢弃 `qualname`、`frame_id` 及运行失败原因，已导致 DeepSeek 实测误读事件

- **位置**：`evidence.py`（L29–L36）、`reader.py`（L50–L64）、`docs/phase-d-evidence.json`（L29–L76）、`docs/PHASE_D.md`（L13）
- **成因**：
  1. `evidence.py` L30–L34 仅从运行事件提取 `dict(seq=e['seq'], line=e['line'], event=e['event'])`，`reader.py` L61 仅格式化为 `f"{e['event']} L{e['line']}"`，**完全丢弃了 `qualname`、`frame_id` 与 `parent_frame_id`**（而 [CodeAtlas-Design.md](./CodeAtlas-Design.md) 第 7 节要求运行证据保留调用实例与父实例）。
  2. `reader.py` L51、L62–L63 仅将 `label`、`status`、`truncated`、`events` 放进 `payload['runs'][prefix]`，丢弃了 `reason` 和 `exit_code`。
- **实际现象（均已核对真实报告复现）**：
  1. **DeepSeek 已在留存证据中发生实际误读**：核对 `reports/web/c-greet/atlas.json` 可知：
     - `A#331` / `B#331`（`line L560`）发生在 **`help_option`（`frame=330, parent=319`）**，是在**定义嵌套函数 `def show_help(...)`**，根本不是进入帮助回调；
     - 442 个事件之后的 `A#773` / `B#733`（`call L560`）才是 **`help_option.<locals>.show_help`（`frame=773 / 733`）** 被真正调用。
     - 由于发给模型的资料只剩 `"A#331": "line L560", "A#773": "call L560"`，[phase-d-evidence.json](./phase-d-evidence.json) 中 DeepSeek 把 `#331` 误读为“进入帮助回调：先 line L560、call L560”，而 [PHASE_D.md](./PHASE_D.md) 仍记录为“引用与记录相符”。在循环、递归或多次调用同一函数时，缺少 `frame_id` 还会让模型把不同调用实例的事件混为一谈。
  2. **未执行/失败运行丢失关键原因**：对新导入的 `joeseesun/subcast`（`reports/web/3ce5be1e79ca4f9d8ceef3b92462cc81/atlas.json`）预览，发给模型的运行字段退化为 `{"label": "", "status": "not_run", "truncated": false, "events": {}}`，`reason`（`未发现可定位的同步测试`）与 `exit_code` 全部丢失。
- **修复建议**：
  1. `evidence.py` 保留 `qualname`、`frame_id`、`parent_frame_id`（以及运行级的 `reason`、`exit_code`）；`reader.py` 在事件摘要中展示函数名与调用帧号（例如 `line L560 · help_option #330` vs `call L560 · show_help #773`）。
  2. 同步修正 [PHASE_D.md](./PHASE_D.md) 对 DeepSeek 人工抽查结论的描述（如实注明本轮早期版本因缺帧号导致 `#331` 被误归入回调进入）。

---

### BUG-02（高）：第二套模型配置尚未在线验证，`service_error()` 丢错且非法密钥报错误导

- **位置**：`reader.py`（L10–L15、L69–L103）、`docs/PHASE_D.md`（L15）、`docs/IMPLEMENTATION_PLAN.md`（L14）
- **成因与现象**：
  1. **第二模型未完成在线验证，且工作区切换与文档不一致**：
     - 提交 `9084b87` 中，百炼 `qwen-plus` 真实在线调用返回 HTTP 400 且未保留具体错误原因，仅靠本地 mock 通过，未完成用例 11 的双模型在线核验。
     - 当前工作区未提交改动已将第二配置从百炼 `qwen-plus` 切换为 OpenKodo `hy4-flash`（`.env.example`、`README.md`、`reader.py`、`test_phase_d.py`），但新配置尚未在线实测，且 [PHASE_D.md](./PHASE_D.md) 与 [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md) 仍写百炼。
     - 新配置的 `options` 为 `{}`，而 `complete()` 仍无条件发送 `response_format={'type': 'json_object'}` 且无思考关闭参数；若上游不支持 `json_object`、返回 Markdown 代码块包裹的 JSON（```` ```json ... ``` ````）或思考 token 耗尽 `max_tokens=1400`，会直接报「模型未返回有效 JSON」且无清理或降级。
  2. **`service_error()` 静默吞掉多类常见错误码（已复现）**：
     - L72–L75 仅读取 `body.get('error', {}).get('code')` 且正则 `[A-Za-z0-9_.]{1,64}` 排除连字符 `-`。
     - 实测以下三种常见上游返回体均被吞掉错误码，只输出笼统的 `模型服务返回 HTTP 400，请核对模型参数与服务区域`：
       - `{"error":{"code":"bad-request","message":"..."}}`（含 `-`）
       - `{"error":{"code":null,"type":"invalid_request_error","message":"..."}}`（仅 `type` 有值）
       - `{"code":"InvalidParameter","message":"..."}`（顶层 `code`）
     - 同时服务端未输出脱敏诊断日志（HTTP 状态、`code`/`type`、`request_id`），且提示“请核对服务区域”但 `MODELS` 写死主机名、无区域/端点配置项。
  3. **密钥格式异常时报错严重误导（已复现）**：
     - `complete()` 未对 `os.getenv(variable)` 做 `.strip()`，且将 `conn.request(...)` 与 `json.loads(...)` 置于同一 `try` 块中：
       - 密钥含换行（如 `'sk-test\n'`）→ `http.client` 抛 `InvalidHeader`（`ValueError` 子类），被 L101 误报为 **`模型未返回有效 JSON`**；
       - 密钥含中文/非 Latin-1 字符（如 `'sk-测试'`）→ 抛 `UnicodeEncodeError`，被 L99 误报为 **`模型服务连接失败或超时`**；
       - 密钥仅为空格（`'   '`）→ `profiles()` 仍返回 `configured=True`。
- **修复建议**：
  1. 读取密钥统一 `.strip()`，校验仅含可见 ASCII 字符且非空；将 HTTP 发送与响应 JSON 解析拆开捕获，并兼容剥离首尾 Markdown JSON 代码块。
  2. `service_error()` 按 `error.code` → `error.type` → 顶层 `code` 回退提取，正则放宽为 `[A-Za-z0-9_.-]{1,64}`，并在服务端 stdout 打印脱敏状态码/错误码/`request_id` 便于排查。
  3. 完成第二套模型配置（OpenKodo `hy4-flash` 或修好后的百炼）的一次真实在线同题验证，再同步提交代码与 `docs/PHASE_D.md` / `docs/IMPLEMENTATION_PLAN.md`。

---

### BUG-03（中-高）：源码拖选与行号边界存在五处缺陷

- **位置**：`reader.js`（L67–L112）、`viewer.js`（L76–L83）、`evidence.py`（L13–L17）
- **成因与现象**：
  1. **拖到文件末尾必报行号越界（已复现）**：`viewer.js` L76 按 `/\r\n?|\n/` 切行但未去掉文件末尾 `\n` 产生的尾随空串，导致 `#code` 比有效源码多渲染 1 个空行（实测 `src/click/decorators.py` DOM 为 576 行，`evidence.py` 有效行数为 575 行）。`reader.js` `useCurrent()` 扣除了该空行，但 `mouseup` 拖选未做上限裁剪，拖到底部会填出 `toLine = 576`，提交预览立刻报 `请选择文件内连续的 1–80 行`。
  2. **三击单行或拖到下一行行首会多选 1 行**：浏览器三击某行（或拖至下一行开头）时，`range.endContainer` 落在下一行 `<div>` 且 `range.endOffset === 0`。`reader.js` L107–L108 未判断 `endOffset === 0`，导致三击第 562 行变成 `562–563`，三击文件末行（575）变成 `575–576` 并触发后端越界报错。
  3. **鼠标在 `#code` 外松开不生效**：`mouseup` 监听仅绑定在 `code` 元素上，在代码区起拖、边缘外松开（常见操作）完全无响应。
  4. **切换运行后首次靠拖选展开 `#qa`，`#runA` 停在旧运行**：`initReader()` 启动时将 `#runA` 设为初始运行（Run 0）。若用户先在播放器切到 Run 1/Run 2 再拖选源码，`mouseup` 同步写入 `state.textContent = '已选中源码...'`，随后异步触发的 `ontoggle` 见到 `state.textContent` 非空便跳过 `if (run?.scenario_id) $('runA').value = run.run_id`，并将 `firstOpen` 置 `false`，导致 `#runA` 滞留在旧运行。
  5. **空文件点「取当前行及前后两行」产出非法范围 `1–0`**：在 `c-greet` 切换到空文件 `examples/complex/complex/__init__.py` 后点击 `#useLine`，`count = 0` 会执行 `selectLines(1, 0)`，将 `#toLine` 设为 `0`（违反 `<input min="1">`）。
- **修复建议**：
  1. 在 `mouseup` 中：当 `range.endOffset === 0 && last !== first` 时回退到 `last.previousElementSibling`；同时将 `end` 裁剪到该文件有效行数 `count`。
  2. 记录在 `#code` 内 `mousedown` 标志并在 `window`/`document` 监听 `mouseup`，避免区外松开失效。
  3. 在首次展开 `#qa`（含拖选自动展开）时独立同步 `#runA` 到当前 `run`（不依赖 `state.textContent` 是否为空）。
  4. `useCurrent()` 遇到 `count === 0` 时清空或提示「当前文件为空，无可选源码行」。

---

### BUG-04（中）：`verify_answer()` 容错失当，误改写 `unknowns` 且易整次作废有效回答

- **位置**：`reader.py`（L106–L131）
- **成因与实测现象（均已复现）**：
  1. **`unknowns` 含对象或空串时被错误替换为「缺少有效引用」**：
     - 模型受 `facts`/`hypotheses` 结构影响，常输出 `unknowns: [{"text": "缺少变量值", "refs": ["L562"]}]` 或空串 `[""]`。
     - L115 仅放行非空 `str`，其余落入 L119 `if (group == 'unknowns' or ...):`，向 `result['unknowns']` 写入 `'一条结论缺少有效引用，已隐藏。可调整选区后重新提问。'`——未知项本就不要求引用，既丢掉了模型指出的未知条件，又给出了错误文案。
  2. **字段为 `null` 或单类超过 12 条直接作废整次付费调用**：
     - 实测 `{"facts": [...], "hypotheses": null, "unknowns": []}` 或某组 13 条时，直接抛 `RuntimeError('模型回答格式无效')`，整次有效回答被直接丢弃。
  3. **正文内联编号与提示词约束脱节**：
     - `SYSTEM` 要求“正文不写编号”，但 `docs/phase-d-evidence.json` 中 DeepSeek 每条正文都写了 `L560`/`A#331`；当前只校验 `refs` 数组，不对正文里可能出现的伪造行号/事件号做提示或约束。
- **修复建议**：
  1. `unknowns` 对 dict 提取其非空 `text` 字段，忽略纯空白项，不走「缺引用」分支。
  2. `answer.get(group)` 为 `None` 时按 `[]` 处理；列表超过 12 条时截断到前 12 条并附一条提示，而非整次报错作废。

---

### BUG-05（中）：选区 >100 条事件硬拒，高频循环行即使选 1 行也无法提问

- **位置**：`reader.py`（L54–L55）
- **实测现象**：
  - 在 `reports/web/limit/atlas.json` 中，`test_case.py` 第 2 行单行有 1500 条事件——即使只选 **1 行**（`start=2, end=2`），仍报 `选区事件超过 100 条，请缩小行号范围`，已无法再缩小。
  - 在真实 Click 报告 `reports/web/b-click/atlas.json` 中，`src/click/_compat.py` 第 489 行单行有 90 条事件，选 `488–490` 仅 3 行（或使用默认的「取当前行及前后两行」5 行）即触发 >100 条报错。
- **修复建议**：超过 100 条时改为保留前 100 条（或首尾各半）并在预览 payload 中显式标注 `events_truncated: true` 与 `total_events`，引用校验仅认可实际保留的这批事件，避免高频循环行彻底不可问答。

---

### BUG-06（中）：证据跳转、发送失败态、非 JSON 响应与运行下拉四处交互瑕疵

- **位置**：`reader.js`（L2–L23、L71–L77、L113–L152）、`serve.py`（L107–L115）
- **具体问题**：
  1. **点击纯源码引用（如 `L564`）丢失函数上下文并撑爆 `#links`**：`openEvidence` 对 `ref.seq == null` 直接调 `showRef(ref)`（无 `node`），`viewer.js` 将 `#name` 改为文件路径、`selected` 置空，导致下方「定义与静态调用关系」从当前函数（`show_help` 的 2 个调用点）突变为整文件几十个函数定义（在 `.playwright-cli/page-2026-12-24T08-27-45-400Z.yml` 中可直接观察到节点暴增百余行）。
  2. **发送失败后残留过期预览框且「确认发送」变灰无提示**：`submit(true)` 在请求前清空 `preview = null`，请求 502/409/断网失败后未隐藏 `#payload`，`finally` 又禁用 `#ask`（见 `.playwright-cli/page-2026-12-24T08-27-19-595Z.yml`），用户看到预览仍展开却点不了确认发送，也不知需重新点预览。
  3. **非 JSON 错误响应会向页面吐出原始 `SyntaxError`（已复现）**：`serve.py` L111 严格比对 `Content-Type == 'application/json'`，若带 `; charset=utf-8` 会返回 HTTP 403 **HTML** 错误页；而 `reader.js` L133 在检查 `res.ok` 前直接 `await res.json()`，遇到 403/500 HTML 会把英文 `SyntaxError: Unexpected token '<'` 直接展示在 `#qaState`。
  4. **运行下拉框缺少状态标签**：`reader.js` L74 只显示 `runLabel · test_id/run_id`，对 `not_run`/`failed`/`timeout`/`truncated` 运行不标状态，且在 `subcast`/`blocked` 等未执行报告里仍默认选中该空运行。
- **修复建议**：
  1. `openEvidence` 处理 `ref.seq == null` 时，优先从 `g.nodes` 查找包含 `ref.line` 的最内层函数节点传入 `show(node, ref.line)`。
  2. `submit(true)` 失败后隐藏 `#payload`（或在状态提示中明确说明「请重新预览后再发送」）。
  3. `serve.py` 解析 `Content-Type` 主类型（忽略 `; charset=utf-8` 参数）；`reader.js` 先按文本读取再安全解析 JSON，非 JSON 时提示对应 HTTP 状态。
  4. `updateRuns()` 在下拉项附上 `labels[r.status]`，默认优先选中 `status === 'passed'` 或有事件的运行，若仅含 `not_run` 则默认保持「仅源码」。

---

### BUG-07（低）：测试覆盖缺口与两处防御性小边界

- **位置**：`test_phase_d.py`、`evidence.py`（L16）、`reader.py`（L51）
- **具体问题**：
  1. **缺少 HTTP 路由与前端单测**：`test_phase_d.py` 的 7 个单测仅覆盖 `evidence.py` 和 `reader.py` 纯函数，未覆盖 `serve.py` 新增的 `GET /models`、`POST /report/<key>/preview`、`POST /report/<key>/ask`（含 403 `Origin`/`Host`/`Content-Type` 校验、409 `ASKING` 并发锁、16 KB 请求体上限 400、502 状态映射），也无 `reader.js` 自动化测试。
  2. **两处小边界**：直接调用 `evidence.read_evidence(g, file, True, True)` 时未排除 `bool`（实测按 `1, 1` 放行）；`reader.py` L51 的 `record.get('example', {}).get('label')` 若 `example` 显式为 `None` 会抛未捕获 `AttributeError` 导致 HTTP 500（应改为 `(record.get('example') or {}).get('label')`）。

---

## 三、第一轮边界与后续轮次待办（非本轮 Bug）

本轮仅为 D 阶段第一轮开发（按 [PHASE_D.md](./PHASE_D.md) 范围限定为单文件 1–80 行只读问答与引用跳转）。对照 [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md)（D1–D4）与验收用例 03、05、11、12，以下内容属后续轮次待开发项，不计入第一轮 Bug：

1. **D1 / D2 后续补齐**：
   - 证据存在缺口时由程序触发「最多自动补查一次」，仍无依据再列未知；
   - 模型返回格式错误时的有限重试（失败后清晰保留原始证据）；
   - 跨文件只读检索（用法、定义、引用、局部路径）与有歧义候选入口的 AI 对照解释（用例 03 模型部分）。
2. **D3 独立练习（用例 12）**：
   - 「收起讲解 → 独立找回入口与判断 → 预测新输入结果 → 再展开源码或已有测试核对」交互模式，支持“还缺某个条件”且证据不足时不给确定答案。
3. **D4 对照试用与收尾**：
   - 邀请未读过目标项目的同学交替使用 CodeAtlas 与同版仓库同模型，留存原始得分、耗时、误引与改进记录；
   - 最终交付前同步更新 `import.html`（L21）与 `README.md`（L1）中仍标注“C 阶段”的标题文案，并补齐 V0.5 验收总表 01–12 复核记录。

---

## 四、建议修复与推进顺序

1. **先修第一轮核心问题（闭环单文件对照问答与双模型基线）**：
   - 修复 BUG-01（事件保留 `qualname` + `frame_id`，运行保留 `reason` + `exit_code`）与 BUG-02（规范密钥校验、放宽 `service_error()` 错误码提取与服务端脱敏日志、兼容代码块 JSON）；
   - 修复 BUG-04（`verify_answer` 兼容对象/空 `unknowns` 与 `null`/超长截断）与 BUG-05（>100 事件截断标明而非死锁）；
   - 修复 BUG-03 与 BUG-06（拖选尾行/`endOffset`/区外松开/首开同步/空文件、`L` 引用保留函数上下文、失败态与非 JSON 错误处理、运行下拉状态标识）。
2. **补齐测试并完成双模型在线复验**：
   - 在 `test_phase_d.py` 补充 `serve.py`（`/models`、`/preview`、`/ask` 的 200/400/403/409/502）集成测试与 BUG-01/02/04/05/07 回归用例；
   - 完成第二套模型配置（OpenKodo `hy4-flash` 或百炼）的一次真实在线同题验证，更新 `docs/PHASE_D.md`、`docs/phase-d-evidence.json` 和 `docs/IMPLEMENTATION_PLAN.md` 并提交。
3. **再进入 D 阶段下一轮**：补齐单次自动补查、格式重试、跨文件歧义入口对照（D1/D2），随后实现 D3「先预测再揭晓」与 D4 对照试用。

---

## 五、修复与复查闭环记录（2026-12-24）

- **第一批修复（提交 `e74a3fa`、`4d4b8a4`）**：已修复 BUG-01 至 BUG-07 的主体问题，第二套模型切换为 OpenKodo `glm-5.3` 并完成 Click 样例在线验证（`glm-5.3` 正确区分 `A#331`/`B#331` 外层定义行与 `A#773`/`B#733` 回调进入）。
- **二次复查补修（工作区改动）**：
  1. `docs/phase-d-evidence.json` 与 `docs/PHASE_D.md` 补录 `revised_input` 及 `glm-5.3` 实测展示结果，并如实注明早期 `deepseek-v4-flash` 尚未在新输入下补跑同条件对照；
  2. `serve.py` 将 `ASKING` 锁缩小为仅保护 `/ask`，纯本地 `/preview` 不再在 `glm-5.3` 48–120 秒请求期间被 409 阻塞；同时在提前拒绝 POST（403/409/超长 400）前限额读出 ≤64 KB 未读请求体（`drain()`），修复 Windows 下偶发 TCP RST（`WinError 10053`）导致客户端丢失错误响应的问题；
  3. `reader.py` 将 `openkodo`（`glm-5.3`）的 `max_tokens` 放宽至 4000（响应读取上限 256 KB），修复 `service_error()` 在 `headers=None` 时的 `AttributeError`，并将超 12 条提示中的分组名改为中文；
  4. `reader.js` 排除 `#code` 滚动条 `mousedown`、行号 `<span>` 后 `endOffset <= 1` 的空选，拖出滚动容器外按当前可见行裁剪，并对 `renderAnswer()` 缺失 run 与非网络 `TypeError` 做隔离兜底；
  5. `test_phase_d.py` 与 `test_reader.js` 补充上述全部回归测试并通过全量验证。
