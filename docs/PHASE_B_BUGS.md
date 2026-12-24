# CodeAtlas B 阶段审查与问题清单

- **检查对象**：本地分支 `feature/phase-b-behavior`（代码提交 `103caca`，文档提交 `00f9924`）
- **对照基线**：[CodeAtlas-Design.md](./CodeAtlas-Design.md)、[IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md)（B1–B4 与用例 01、02、03、04、08），以及 [PHASE_B.md](./PHASE_B.md)
- **检查日期**：2026-12-24
- **复现环境**：Windows Python 3.12.4；42 项单测中 Windows 运行 41 项通过（1 项 POSIX 权限测试跳过），`node --check viewer.js` 通过；本机 `reports/web/*` 与 `docs/phase-b-evidence.json` 数据核对一致

> 说明：B 阶段主流程与安全边界整体表现良好（`serve.py` 校验 `Host`/`Origin`/`Content-Type` 与互斥锁、`coverage_check.py` / `runner.py` 固定提交重下并二次核验全部文件与 `test_id`、前端无 `innerHTML` 注入风险）。以下仅记录经代码审查与实测复现的真实缺陷。

---

## 一、问题总览

| 编号 | 级别 | 类别 | 标题 | 涉及文件 | 复现状态 |
| --- | --- | --- | --- | --- | --- |
| BUG-01 | 高 | 静态绑定 | 类作用域缺失：Python 类属性污染模块 `shadow`（Click 已触发）；JS/TS/Java 类方法泄漏并误连边 | `graph.py`, `bindings.py` | 已在真实 Click 与最小样例复现 |
| BUG-02 | 中-高 | 静态绑定 | 同包多行点分导入被误降级为 `candidate`，真实 Click 丢失 8 条确定边 | `bindings.py` | 已在真实 Click (`b-click`) 复现 |
| BUG-03 | 中 | 静态绑定 | `for`/`with`/`except`/解包赋值与 JS 单参箭头函数/解构未加入 `shadow`，误连外部导入函数 | `graph.py` | 已通过最小样例复现 |
| BUG-04 | 中 | 静态绑定 | 相对导入指向仓库根 `__init__.py` / `index.ts` 时拼出 `./` 前缀导致解析失败 | `bindings.py` | 已通过最小样例复现 |
| BUG-05 | 中 | 行为索引 | Java 注释漏过滤、行内块注释吞代码、`OUTPUT`/`FAIL` 误伤回调与结果定位、`test*.py` 分类不一致、步骤重复/倒序 | `graph.py`, `features.py` | 已在真实 Click 与最小样例复现 |
| BUG-06 | 中 | 补选预算 | 补选未实际执行（`status='not_run'`）时仍误报成功并永久消耗唯一补选预算 | `coverage_check.py`, `runner.py`, `serve.py` | 已通过单测 mock 复现 |
| BUG-07 | 低-中 | 前端展示 | 定义行步骤不标 `#seq`、`b-cache` 打开被切离 `trace`、调用链未绑定帧丢候选详情、英文短词子串噪声 | `viewer.js` | 已结合 `six` / `b-cache` / `b-click` 实测确认 |

---

## 二、真实 Bug 详情

### BUG-01（高）：类作用域缺失，Python 破坏真实导入、JS/TS/Java 产生误连边

- **位置**：`graph.py`（L87–L111）、`bindings.py`（L116–L117）
- **成因**：
  1. `graph.py` 遍历 AST 时仅为函数定义更新 `owner`，不处理类定义（`class_definition` / `class_declaration`），类体内的 `owner` 仍是 `None`（模块作用域）。
  2. 因此 Python 类体内的属性赋值、属性类型注解（Tree-sitter 节点类型为 `assignment`）和类内 `import` 都会直接写入模块级 `(rel, None, name)`。
  3. 同时，`bindings.py` L117 仅对 Python 做了 `local = [n for n in local if owner or n['qualname'] == name]` 过滤；JS/TS/Java 的类方法 `parent` 同样为 `None` 且未做类作用域隔离。
- **实际现象（均已复现）**：
  1. **真实 `pallets/click` 已受影响**：`src/click/core.py` L41 显式导入了 `from .termui import prompt`，但 L2865 `class Option` 内有类型注解 `prompt: str | None`，向 `shadow` 写入了 `('src/click/core.py', None, 'prompt')`。结果 L3372 真正调用导入函数 `return prompt(...)` 时被误判为 `status='unknown'`（`"形参或局部赋值，运行时目标未知"`），丢失真实调用边。
  2. **JS/TS/Java 产生错误确定边（违背用例 04）**：
     ```javascript
     // app.js
     class A { save() {} }
     function main() { save(); }
     ```
     ```java
     // App.java
     class A { void run() { helper(); } }
     class B { void helper() {} }
     ```
     上述 `main()` 中的自由调用 `save()` 与 `A.run()` 中的 `helper()` 均被**误判为 `status='resolved'`** 并分别连向 `A.save` 和跨类方法 `B.helper()`。
  3. **Python 类内导入泄漏**：`class C:\n    from helpers import save` 会使模块函数 `def main(): save()` 错误解析为显式导入 `helpers.save`。
- **修复建议**：
  1. 在 `graph.py` 遍历栈中跟踪当前所处类（如 `in_class` / 类标识）。处于类体（非方法体内）时，不将赋值/注解写入模块级 `shadow`，也不将导入写入模块级 `refs`。
  2. 为 JS/TS/Java/C++ 的类方法记录所属类（例如补齐 `qualname = Class.method` 或单独保存 `class_id`），`bindings.py` 解析模块/函数内裸函数调用时，禁止命中其他类或非当前类的实例方法。

---

### BUG-02（中-高）：同包多行点分导入被误降级为 `candidate`，Click 丢失 8 条确定边

- **位置**：`bindings.py`（L36–L45、L115–L124）
- **成因**：
  - `imports()` 对 `import click._termui_impl`（L17）与 `import click.utils`（L18）均产出 `('click', 'click', '')`，使 `self.imports[(file, None, 'click')]` 含 2 条记录。
  - `resolve()` L123 用 `len(refs) == 1 and not local` 决定 `direct`，即使多条导入指向相同的 `(module, symbol)` 且解析结果唯一，也被强制降级为 `candidate` 并跳过生成 `edge`。
- **真实复现（`reports/web/b-click/atlas.json`）**：
  - `tests/test_utils.py` L811–L860 的 **8 处**调用（`click.utils._detect_program_name`、`click.utils._expand_args`、`click.utils.make_default_short_help`）均唯一命中 1 个候选，却全部卡在 `status='candidate'`（`evidence: "显式导入 click (L17)、click (L18)"`），未进入 `edges`。
- **修复建议**：
  - 判断是否无歧义时按 `(r[0], r[1])`（即 `(module, symbol)`）去重：`len({(r[0], r[1]) for r in refs}) == 1 and not local`。这样既可修复同包多行点分导入，也能继续对 `if/else` 从不同模块导入同名符号保留歧义。

---

### BUG-03（中）：多种局部绑定未进入 `shadow`，误连到被遮蔽的外部导入函数

- **位置**：`graph.py`（L69–L77、L107–L110）
- **成因**：
  1. `graph.py` L107 仅检查 `item.type in ('assignment', 'assignment_expression', 'variable_declarator')` 且 `lhs.type == 'identifier'`，漏掉了：
     - Python：`for run in items:`、`with ctx() as run:`、`except E as run:`、解包赋值 `a, run = pair()`；
     - JS/TS：对象/数组解构声明 `const { cb } = obj`、`for (const cb of items)`、`catch (cb)`。
  2. `parameters()`（L70）只读取 `field(item, 'parameters')`，漏掉了 JS/TS 单参数无括号箭头函数 `const run = cb => cb()`（Tree-sitter 字段名为 `parameter`），以及解构形参 `function run({ cb })`。
- **最小复现**：
  ```python
  from helpers import run
  def f1(items):
      for run in items:
          run()
  def f2():
      with ctx() as run:
          run()
  def f3():
      a, run = pair()
      run()
  ```
  ```javascript
  import { cb } from "./lib.js";
  const run1 = cb => cb();
  function run2({ cb }) { cb(); }
  function run3(obj) { const { cb } = obj; cb(); }
  function run4(items) { for (const cb of items) { cb(); } }
  ```
- **实际结果**：以上调用全部被**误判为 `status='resolved'`** 并连向 `helpers.run` / `lib.js:cb`。
- **修复建议**：
  1. 编写辅助函数递归提取绑定模式（`pattern_list`、`tuple_pattern`、`list_pattern`、`object_pattern`、`array_pattern`、`shorthand_property_identifier_pattern`、`pair_pattern`、`as_pattern_target` 等）中的所有绑定标识符写入 `shadow`，覆盖 `for`/`with`/`except`/`catch` 与赋值左值。
  2. `parameters()` 同时检查 `field(item, 'parameter')`，并对参数模式递归提取解构标识符。

---

### BUG-04（中）：相对导入指向仓库根目录时拼出 `./` 前缀导致无法命中

- **位置**：`bindings.py`（L16–L18、L22–L31）
- **成因**：
  - Python：`pkg/mod.py` 中写 `from .. import root_fn` 时，`posixpath.normpath(posixpath.join('pkg', '..'))` 返回 `'.'`，后续 `base + '/__init__.py'` 拼成 `'./__init__.py'`。
  - JS/TS：`sub/app.ts` 中写 `import { idx } from ".."` 时，`base` 同样为 `'.'`，后续拼成 `'./index.ts'`。
  - 而 `files` 中路径键名均由 `relative_to(root).as_posix()` 生成，不带 `./` 前缀（`'__init__.py'`、`'index.ts'`），交集为空。
- **实际结果**：两类根目录相对导入均报 `status='unknown'`（`"仓库内未定位导出定义"`）。
- **修复建议**：将拼接后的候选路径再过一次 `posixpath.normpath`（或对 `base == '.'` 直接拼接 `'__init__.py'` / `'index.' + ext`）。

---

### BUG-05（中）：行为索引的注释过滤、正则优先级与步骤生成缺陷

- **位置**：`graph.py`（L82–L85）、`features.py`（L22–L48、L131–L138、L173–L179、L220–L233、L276）
- **具体子问题（均已复现）**：
  1. **Java 注释被当成实现代码**：`tree-sitter-java` 的注释节点为 `line_comment` 和 `block_comment`，而 `graph.py` L82 仅判断 `item.type == 'comment'`。Java 源码中的 `// --danger` 与 `/* --secret */` 均会以 `role='参数'` 进入 `features`。
  2. **行内块注释误删同行代码**：`notes[row+1]` 只记录单个起始列。当 JS/TS/C/C++/Java 出现 `/* check flag */ if (args.includes("--fast")) { return 1; }` 时，`column=0` 导致 `features.py` L133–L138 将整行代码视作注释丢弃，反而漏掉真实实现。
  3. **`OUTPUT`/`FAIL` 宽泛正则破坏 `--option` 回调与结果行定位**：`usage()`（L40–L47）在归类 `'参数'` 前先检测 `FAIL`/`OUTPUT`（包含 `show`/`message`/`text`/`log`/`prompt`/`fail`/`error` 等高频词）：
     - 复现 1：`register("--help", help="Show this message", callback=show_help)` 因含 `Show`/`message` 被归为 `'文案'` 而非 `'参数'`，导致 L276 `anchor['role'] == '参数'` 为假，**跳过回调登记**，整条回调与判断路线丢失。
     - 复现 2：`if "--debug" in args and log:\n    return 42` 因条件行含 `log` 被归为 `'文案'`，L220 直接以第 2 行为 `target`，不再向下扫描 `return 42`。
  4. **根目录 `unittest` 测试文件被错归为实现**：`selection.py` L34 允许无下划线的 `testapi.py` 作为 `unittest` 测试文件，但 `features.py` L25 `category()` 只认 `test_*.py`，导致 `testapi.py` 既不会关联进 `test_ids`（B4 无法补选），又会作为假实现出现在候选列表中。
  5. **无锚点断言重复/倒序与条件行扫描边界**：
     - `route()` L177 在 `not anchor` 时直接 `steps.append(test_refs[tid][0])`，既未去重（当 `trigger_ref` 本身已是该断言时产生重复步骤——当前 `b-click` 已有 **11 个重复断言步骤**），也未校验 `r['line'] >= trigger_ref['line']`（当前 `b-click` 中 `--debug-logger-name` L507 输入配了同函数更早的 L457 断言）。
     - `route()` L223 从 `begin = cond` 本行开始匹配 `RESULT`，当条件行含 `exit`/`log` 等词（如 `if "--stop" in args and exit:`）时会把条件行自身再次追加为 `'结果候选'`。
     - C/C++/Java/JS 使用 Allman 风格大括号（`if (...)\n{\n    return 42;\n}`）时，L225 因 `{` 与 `if` 同缩进而提前 `break`，丢失结果行。
- **修复建议**：
  1. `graph.py` 将注释判断改为 `item.type in ('comment', 'line_comment', 'block_comment')`；按行记录注释区间列表 `[(start_col, end_col), ...]`，剔除注释区间保留同行非注释代码，避免行首块注释吞掉后续代码。
  2. `usage()` 中提取到 `--flag` 且处于实现文件时，优先归类为 `'参数'`（或在 `CONDITION.match(text)`、`CALLBACK.search(text)` 时强制归类为 `'参数'`），避免帮助文案或变量名干扰回调与条件链路。
  3. `category()` 与 `selection.py` 对齐：若文件命中 `candidates(graph)`（即已识别为有效 `unittest`/`pytest` 测试文件），一律归为 `'测试'`。
  4. `route()` L177 复用 L235 的过滤逻辑（`r['line'] >= trigger_ref['line']` 且 `not in steps`）；L223 扫描条件块内结果时，仅在单行 `if`（非 `:` / `{` 结尾）时检查 `cond` 本行，多行分支从 `cond + 1` 开始，且跳过单独的 `{` 行。

---

### BUG-06（中）：补选未实际执行时误报成功，且永久消耗唯一一次补选预算

- **位置**：`coverage_check.py`（L58–L69）、`runner.py`（L120–L146）、`serve.py`（L79–L83）
- **成因**：
  1. `runner.run_test()` 无论容器是否实际启动，都会先将带 `feature_id` 的 `run` 追加进 `graph['runs']`。
  2. 当重新下载后命中 `快照已变化`，或 `execute()` 因 Docker 停机/异常抛出 `OSError` 时，新追加的 `run` 实际为 `status='not_run'`；但 `coverage_check.py` L69 仍固定返回 `"按触发词与测试输入或名称的关联补选 1 例，已用完本报告的补选预算。"`。
  3. `serve.py` L81 仅判断 `len(graph['runs']) > before` 即落盘保存；下一次调用时 L58 `any(r.get('feature_id') for r in graph['runs'])` 为真，唯一一次补选预算被永久耗尽。
- **复现结果**：在单元测试中 mock `runner.execute` 抛 `OSError`：
  - 第 1 次返回 `"按触发词与测试输入或名称的关联补选 1 例，已用完本报告的补选预算。"`，追加记录为 `status='not_run', reason=None`；
  - 第 2 次直接返回 `"本报告的一次补选预算已用完，当前环境下未观测到目标行。"`。
- **修复建议**：
  1. `check_feature()` 在 `runner.run_test()` 后检查最新 `run` 的状态：若 `status == 'not_run'`（未实际运行，例如快照变化或隔离故障），直接返回其具体 `reason`，且不将该未执行记录计入已消耗预算（必要时弹出或单独标记，避免把临时环境故障永久锁死）。
  2. 顺带优化：若首批运行在同镜像、同策略下已因项目级原因（`预置依赖缺失` / `不支持 Python 3.12`）返回 `not_run`，无需再为另一条测试重新下载 ZIP 并启动容器。

---

### BUG-07（低-中）：`viewer.js` 四处展示与交互问题

- **位置**：`viewer.js`（L106–L109、L165–L171、L217–L220、L324、L375–L378）
- **具体问题**：
  1. **定义行步骤不标 `#seq`，与右侧核对栏自相矛盾**：`symbolTarget()`（L165）只认 `role === '核对位置'`。以验收用例 01 的 `six`（`add doc`）为例，右侧 `#checks` 显示 `目标函数进入事件 six.py:80 已观测 #4`，但左侧 `#steps` 中的 `入口候选 · six.py:80` 与 `测试名称 · test_six.py:32` 因去匹配 `event === 'line'` 而完全没有 `#4` / `#1` 标记。
  2. **`b-cache` 等无功能但有运行事件的报告，打开时被切离“运行事件”页**：L375 先切到 `tab('trace')`，随后 L377 `find()` 在 0 匹配时强制切到 `tab('search')`；L378 补救逻辑写的是 `if(!g.features && events.length) tab('trace');`——在 B 阶段报告中 `g.features` 是空数组 `[]`（`![] === false`），导致打开 `b-cache`（4 条事件、`features: []`）时默认停在“源码检索”而非“运行事件”。
  3. **点击“本次实际调用链”中未唯一绑定的帧时丢失详情**：`observedChain()` L217 点击回调调用 `showRef(e)`。当 `e.node === null` 时（当前 `b-click` 补选运行中有 19 个此类 `call` 帧、影响 44 条事件的调用链），`showRef` 只构造 `{name: r.role || r.file, file: r.file, line: r.line}` 且传 `el = null`，丢失了 `e.qualname`、`e.reason` 和 `e.candidates`。
  4. **英文问句检索被 2–3 字符触发词噪声污染**：`score()` L324 `if(term.length>=2 && q.includes(term)) return 50;` 对 ASCII 词未检查词边界。在 `b-click` 搜 `"how to print help"` 时，会命中文案/字面量 `INT`、`Int`、`int`、`pr` 等与问题无关的子串。
- **修复建议**：
  1. `symbolTarget()` 对所有指向函数定义行（`n?.file === ref.file && n.line === ref.line`）的入口/测试名步骤同样允许匹配 `call` 事件（或区分展示“已进入 `#4`”与“已执行 `#5`”）。
  2. L378 改为 `if(!g.features?.length && events.length) tab('trace');`（或 `find()` 仅在用户主动提交 `submit === true` 时切到 `search`）。
  3. `observedChain()` 点击未绑定事件时保留 `qualname`、`reason`、`candidates` 并在详情区展示候选跳转。
  4. `score()` 对纯 ASCII 单词触发词增加边界匹配（如正则 `\b`），减少短子串误匹配。

---

## 三、与设计方案的阶段性简化（非 Bug，可留待后续迭代）

以下属于当前规则版（未接模型）的已知边界，已在 [PHASE_B.md](./PHASE_B.md) 中披露，不阻塞 B 阶段验收：

1. **静态绑定深度边界**：暂未解析 Python `__init__.py` 跨文件重导出、JS 先声明后默认导出（`const f = ...; export default f;`）、以及子类通过 `self.method()` 调用父类继承方法。
2. **规则路线启发式边界**：例如 Click `--version` 回调中第一个 `if`（`decorators.py` L492）是“未传参时提前 `return`”的守卫分支，规则定位停在 L492–493 而未展开到 L536–538 的输出退出行；多分支语义区分留待 C/D 阶段结合交互回放与模型解释完善。
3. **存储与技术栈**：继续沿用标准库 `http.server` + JSON 文件快照 + 原生 JS，尚未迁移到设计文档建议的 FastAPI + SQLite + Vue 3，当前规模下运行稳定，可在进入 C/D 阶段前统一评估是否重构。

---

## 四、建议修复与复验顺序

1. **先修核心静态绑定与索引缺陷**：BUG-01 → BUG-02 → BUG-03 → BUG-04 → BUG-05，并在 `test_phase_b.py` 中补充对应回归用例（覆盖 Python 类属性注解、JS/TS/Java 同文件多类、多行点分导入、`for`/`with`/解构遮蔽、根目录相对导入、Java 注释、行内块注释、`OUTPUT` 含 `show` 的回调登记、根目录 `testapi.py` 与去重断言）。
2. **再修补选预算与前端细节**：BUG-06 → BUG-07，补齐 `not_run` 不烧预算的回归测试。
3. **统一复验**：运行全量单测（含 `CODEATLAS_INTEGRATION=1`）、`node --check viewer.js` 及 `verify_b.py` / `verify_b.py --fresh`，更新 `docs/PHASE_B.md` 和 `docs/phase-b-evidence.json` 后提交复验。
