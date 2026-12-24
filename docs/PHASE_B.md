# CodeAtlas V0.5 · B 阶段验收单

**2026-12-24 用户复验通过。** [修复提交 e642f6d](https://github.com/1537180297-crypto/codeatlas/commit/e642f6d8bb7b59cba554b1500b3c09374012e893) · [实施计划](IMPLEMENTATION_PLAN.md#stage-b) · [运行与调用点摘要](phase-b-evidence.json)

## 审查问题复验

对照[首次交付记录](https://github.com/1537180297-crypto/codeatlas/blob/00f99248fb1df060e35323559eb6507818a83e97/docs/PHASE_B.md)的代码 `103caca`，本次新增 14 项自动测试。固定版 Click 仍有 6132 个调用点。恢复 9 处静态匹配，去掉 1 处误连，函数体调用关系从 528 处变为 536 处。可在证据文件的 `click.static_checks` 核对恢复的位置和断言步骤。

| 编号 | 修复与复验结果 |
| --- | --- |
| BUG-01 | 隔离类作用域。Click 的 `Option.prompt` 注解不再遮蔽模块导入，core.py 第 3372 行恢复指向 termui.py 第 129 行。Python 类内导入和 JS、TS、Java、C++ 跨类误连均有回归样例。 |
| BUG-02 | 同一包的重复导入按目标去重，保留两行来源。tests/test_utils.py 第 811–860 行的 8 处调用全部指向 utils.py。不同来源的同名目标仍保留歧义。 |
| BUG-03 | 补查循环、上下文管理、异常、解包、解构和箭头函数参数等局部名称。Click 的 imagepipe.py 第 35 行调用循环变量 `processor`，已去掉指向同名函数的误连。 |
| BUG-04 | 统一相对路径。仓库根目录的 Python `__init__.py` 和 TypeScript `index.ts` 均能通过相对导入定位。 |
| BUG-05 | 按注释区间保留同行代码。回调登记、条件块结果、根目录 testapi.py 分类均通过测试。检查 Click 的 2957 个候选后，重复步骤从 11 个降到 0 个。输入 `--debug-logger-name` 第 507 行现在关联第 510 行断言，原先误指第 457 行。 |
| BUG-06 | 模拟执行器启动失败和快照变化，确认 `not_run` 提示原因且保留预算。通过本地 HTTP 接口模拟失败后重试，核对落盘结果和再次复用。同环境下已知项目预检查失败时不再重复下载。下方 Click 首批和补选均用真实隔离环境执行。 |
| BUG-07 | 浏览器实测 six 的测试名和入口分别标出 #1、#4，b-cache 默认展示运行事件，Click 搜 `how to print help` 不再误命中 INT、pr 等子串。真实 Click 未绑定帧没有多个候选，另用受控样例验证原因展示及第二个候选的源码跳转。 |

## 如何试用

在这台电脑上打开[本地导入页](http://127.0.0.1:8765/)。服务关闭时，在 B 分支双击项目根目录的 `start.cmd`。下表中的报告链接依赖本机已生成的报告，其他电脑可用下方命令重建。

| 用例 | 操作 | 应看到的结果及自测记录 |
| --- | --- | --- |
| 01 | 只粘贴 `https://github.com/benjaminp/six`，也可打开[本次 six 报告](http://127.0.0.1:8765/report/00c4ce790ee941f79dd8f03b8e3a5d3f/atlas.html)，点 `add doc` | 已从 README.rst 第 13 行展示用途，显示 187 个函数和 98 处推断调用。首批测试通过，8 条事件。第 4 条进入 six.py 第 80 行定义的函数，第 5 条执行第 82 行。再次选择复用原记录。无效根链接拒绝逻辑通过自动测试 |
| 02 | 打开[六语言报告](http://127.0.0.1:8765/report/b-mixed/atlas.html)，从文件选择器依次选 main.py、app.js、app.ts、Task.java、task.c、task.cpp、broken.py。用源码检索搜索 `return 123` | 浏览器逐项核对了文件支持范围。前六种语言均有定义和静态关系，最后一个文件提示解析不完整，保留可识别的 kept。全文命中 api.ts 第 1 行 |
| 03 | 打开[固定版 Click 报告](http://127.0.0.1:8765/report/b-click/atlas.html)，输入“为什么加上帮助选项就提前退出” | 已显示两个 `--help` 候选。首项命中下表预标位置，默认突出条件。点击退出位置跳到第 564 行。可展开中间引用、测试断言和本次实际调用链。第二项是默认选项名称的设置位置 |
| 04 | 在[调用样例](http://127.0.0.1:8765/report/b-bindings/atlas.html)点 main 和 f。再开[缓存样例](http://127.0.0.1:8765/report/b-cache/atlas.html)点两个 price(3) | 已核对跨文件、别名、默认值、对象和间接调用。两次 price 调用分别高亮 main.py 第 10 行第 12、23 字节列。切到运行事件，只有一次进入 price |
| 08 | 打开[仅有首批记录的 Click 报告](http://127.0.0.1:8765/report/b-first/atlas.html)，首次选择 `--help` 的 decorators.py 候选。完成后再次选择。直接查看[已补选的报告](http://127.0.0.1:8765/report/b-click/atlas.html)可免等待 | 本机给用户预留的首批运行是 `398d16156c504bb09a381223c141be7d`。每份报告最多实际补选 1 次，首次补选需要联网取固定提交并使用隔离环境。首次交付时用浏览器实测首批通过但未命中，补选通过且命中，重复选择未再创建运行。本次用脚本复测上述流程，可点结果跳到对应事件 |

### Click 预先标注与核验

样本为 [pallets/click 8.4.2](https://github.com/pallets/click/tree/b2e30a175449cfda909ee4fbf4a29a6a071cad53)，提交 `b2e30a175449cfda909ee4fbf4a29a6a071cad53`。预期依据设计文档和固定源码，在实现检索前标出。行号只适用于此版本。下表按阅读顺序列出，事件序号来自同一次补选。

| 预期位置 | 本次观察 |
| --- | --- |
| [core.py 1489–1490](https://github.com/pallets/click/blob/b2e30a175449cfda909ee4fbf4a29a6a071cad53/src/click/core.py#L1489-L1490) | 第 476 条记录到创建上下文的第 1489 行，该行写在调用业务函数之前 |
| [core.py 1300](https://github.com/pallets/click/blob/b2e30a175449cfda909ee4fbf4a29a6a071cad53/src/click/core.py#L1300) | 第 546 条记录到参数解析。展开可查 get_params、get_help_option 和相对导入后的 help_option 引用 |
| [decorators.py 567、573](https://github.com/pallets/click/blob/b2e30a175449cfda909ee4fbf4a29a6a071cad53/src/click/decorators.py#L566-L575) | 第 567 行给出默认名称，实际传入名称时可以跳过这一行。第 592 条记录到第 573 行登记 show_help 回调 |
| [decorators.py 562–564](https://github.com/pallets/click/blob/b2e30a175449cfda909ee4fbf4a29a6a071cad53/src/click/decorators.py#L560-L564) | 第 1123、1124、2544 条依次记录判断、输出、退出。三行属于同一调用 #1122，其父调用是 #1089 Parameter.process_value |

本次补选用例在 [tests/test_options.py 第 579–582 行](https://github.com/pallets/click/blob/b2e30a175449cfda909ee4fbf4a29a6a071cad53/tests/test_options.py#L579-L582) 传入帮助选项并检查输出。断言说明预期，目标行是否实际执行由同快照、同运行、同场景、同文件且唯一匹配定义的行事件核对。函数只有定义位置可用时单独检查进入事件。未按事件先后补画调用边。

| 运行 | pytest 用例 | 结果 | 总事件 / 未唯一绑定 | 第 564 行 |
| --- | --- | --- | --- | --- |
| 首批 `b0a376cd67244d5099b2d9665f4cfab0` | tests/test_arguments.py::test_when_argument_decorator_is_used_multiple_times_cls_is_preserved | 通过，退出 0，未标记截断 | 249 / 4 | 本次未观测 |
| 补选 `1d3d1a4c8bb44a10ae6f85c0e4d629f8` | tests/test_options.py::test_multiple_default_help | 通过，退出 0，未标记截断 | 2704 / 100 | 第 2544 条执行 |

six 固定记录对应 [c8e394065cd541a16c040515dc0afb85cf22a7c3](https://github.com/benjaminp/six/tree/c8e394065cd541a16c040515dc0afb85cf22a7c3)，运行 `2158554424b9449389dd0ac3996e1b78`。上述运行只采集测试期间的项目主线程。未覆盖线程、子进程、收集阶段和无法唯一绑定的事件，不能从未观测推出未执行。

### 调用关系复测

| 样例 | 实测结果 |
| --- | --- |
| calls.py 中的 other.save()、persist() | 分别沿模块别名和导入别名指向 helpers.py 第 1 行，未误连本文件或 unrelated.py 的 save |
| obj.save()、callback()、missing() | 前两项未知。最后一项保留两个同名候选，未生成确定边 |
| def f(x=default()) | 调用点标为定义时求值，未计入 f 函数体 |
| JS、TS 直接导入 | 命名别名、命名空间及默认导入通过测试。修复了同名 .js 文件遮蔽 TS 源码的问题 |
| 说明和测试出现同一个词 | 修复了把注释当成实现、把同一测试中其他调用当作该输入处理函数的问题。Click 的 --debug-logger-name 不再误指向帮助退出行 |

## 环境与复现

分析端为 Windows Python 3.12.4。隔离端使用本机 WSL 2 AlgoLab、Docker、runsc，镜像 `codeatlas-runner:a2`，Python 3.12.16、pytest 8.4.2。镜像 ID、策略、测试名和事件摘要保存在[证据文件](phase-b-evidence.json)。未接模型。按 [README](../README.md) 安装依赖并配置 A 阶段执行器后，在项目根目录运行。

~~~powershell
$env:CODEATLAS_INTEGRATION='1'
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe atlas.py demo --trace-trusted main.py --out reports/work-b/demo
.\.venv\Scripts\python.exe verify_b.py
.\.venv\Scripts\python.exe verify_b.py --fresh
.\.venv\Scripts\python.exe serve.py --open
~~~

`verify_b.py` 更新 b-click、b-mixed、b-bindings、b-cache 和 reports/phase-b-evidence.json。`--fresh` 另生成 b-first 并更新三个本地样例。若要通过页面重做上面的补选实测，用 `--initial` 生成 b-click 首批报告，网页选择帮助功能后用 `--evidence` 核对两次运行并导出摘要。重新生成会替换同名样例并分配新运行编号，不影响导入页中独立编号的其他报告。

- 最终 56 项测试中，Windows 运行 55 项通过。仅适用 POSIX 权限的解压测试在 Linux Python 3.12 容器中单独通过。已开启真实隔离集成测试，结束后无 CodeAtlas 测试容器残留。可信 demo 输出 72，共 4 条事件。Node 语法检查通过。
- 首次交付时用 Playwright 实测 six 根链接导入、Click 中文检索、补选与复用、目标事件跳转、六语言、异常解析、重名样例、同一行两个调用点，及旧 appdirs 报告第 5 条事件跳至 appdirs.py 第 76 行。浏览器工具限制直接访问 file 协议，另用本地静态服务器加载原始导出 HTML，断开浏览器网络后搜索“显示帮助”仍可定位第 562 行和已有事件。未验证双击文件打开。
- 目前依靠关键词、少量同义词、语法树和局部引用。每个触发词最多比较 6 个实现位置，每个位置最多保留 4 个登记候选，原文出处最多列 30 条。多行语句、动态绑定、框架派发、复杂重导出或同名覆盖可能漏查或误判。无法推断的连接保留提示，仍可用全文检索。测试通过不保证全部路径命中。
- 测试复用限当前报告，按快照、测试信息、镜像、隔离策略和超时核对。每份报告最多实际补选一次，测试执行后即使失败也会消耗预算。标为 `not_run` 时显示原因并保留预算，临时故障排除后可重试。离线报告、停用隔离和本地项目不会自动补选。

**用户结论**　2026-12-24 用户确认 B 阶段验收通过，对应交付版本 [176196d](https://github.com/1537180297-crypto/codeatlas/commit/176196da9f9806e76f1d168e1aab898286b62409)。
