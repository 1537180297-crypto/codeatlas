# CodeAtlas V0.5 · C 阶段验收单

**2026-12-24 用户复验通过。** [修复提交 6fe999c](https://github.com/1537180297-crypto/codeatlas/commit/6fe999c2e660f92832c4edcc347d7fc162ff5de8) · [首次交付](https://github.com/1537180297-crypto/codeatlas/tree/f141f5ac8f438fdbfbc92eaae95fb6ace49c72e4) · [实施计划](IMPLEMENTATION_PLAN.md#stage-c) · [三次运行证据](phase-c-evidence.json)

## 审查问题复验

| 编号 | 操作与结果 |
| --- | --- |
| BUG-01 | 在[带行为索引的 appdirs](http://127.0.0.1:8765/report/3935160d0aea4a208192e88754ccd634/atlas.html) 搜索 log，选调用 #33–41。播放器只显示 9 条，整次运行仍命中 #71，调用链保留。点核对卡片或对应步骤能跳到 appdirs.py 第 408 行并恢复整段。返回可恢复原实例。重新搜索也能复用整次运行。b-click 首批选 #14–22 后仍提示含未唯一定位的事件。 |
| BUG-02 | 用本地 HTTP 测试模拟写好快照后执行中断，历史状态转为静态，可继续读源码。另测启动时恢复遗留等待记录。浏览器加载受控的跨版本响应时拒绝混入事件，同时显示「未加载运行结果」。 |
| BUG-03 | 可信本地脚本的进入事件缺少文件名时，按节点核对。浏览器实测本地 --launch 样例的 main.py 第 1 行入口标出 #1。 |
| BUG-04 | 无关键判断的九步路线默认展示七步，保留末步，另两步可展开。 |
| BUG-05 | c-greet 在运行事件页切换到帮助场景后保持标签页，用方向键从 #734 到 #735 再返回 #734。关键行下拉框优先列出路线命中，帮助场景显示 7 个位置。b-cache 固定第 23 列后点 #2，静态列表和位置提示都保留该调用点。 |
| BUG-06 | 已备份旧报告并运行 `verify_b.py --fresh`。交付时[体验补选](http://127.0.0.1:8765/report/b-first/atlas.html)仅有首批运行 `16b875c57ff346679da4901e79785586`，共 249 条事件。实际补选一次后该报告会保留两次运行。如需再体验，可重跑该命令，会替换同名样例。 |

## 从三种输入开始

在本机打开 [Click 三场景回放](http://127.0.0.1:8765/report/c-greet/atlas.html)。如果服务未启动，在 C 分支双击项目根目录的 `start.cmd`。也可在[本地首页](http://127.0.0.1:8765/)选择「从示例开始」。其他电脑请先按下方步骤生成样例。

1. 默认停在 `greet` 的第 774 条事件。点「下一步」，第 775 条是同一次帮助回调正常返回。点「业务输出」可见 `click.echo("OK")`。本次没有传入帮助开关。
2. 用「源码与回放」右边的下拉框选 `greet --help`。同一行判断现在对应第 734 条事件。点「播放」再「暂停」，或从「跳到关键行」选第 1485 条，核对 `ctx.exit()`。点「返回上次位置」恢复跳转前的源码和场景。
3. 选择「关闭自动帮助」，点「从结果倒查」。从 parser.py 第 367 行的 `NoSuchOption` 沿阅读路线回到 core.py 第 1162、1161 行和测试输入。展开「比较输入、命令输出和退出码」查看三份完整输出。

### 用例 07 实测

固定在 [Click 8.4.2 的 b2e30a1](https://github.com/pallets/click/tree/b2e30a175449cfda909ee4fbf4a29a6a071cad53)。[verify_c.py](../verify_c.py) 在临时目录加入 `test_codeatlas_greet.py`，用内容生成独立快照。三例各在一个 runsc 容器中通过 CliRunner 运行。报告明确标为受控样例，保留上游提交号和独立快照编号。下表的 # 是各自运行内的事件号。

| 输入 | 实际经过的关键行 | 业务函数进入 | 输出摘要、命令退出码 | 唯一定位 / 总事件 | 运行编号前缀 |
| --- | --- | --- | --- | --- | --- |
| `greet` | decorators.py 562 #774，回调正常返回，进入业务输出 #851 | 1 | OK，0 | 1095 / 1107 | dfb72346 |
| `greet --help` | decorators.py 562 #734、563 #735、564 #1485 | 0 | 使用说明与帮助选项，0 | 1576 / 1640 | bc4c2eed |
| 关闭自动帮助后传 `--help` | core.py 1161 #326、1162 #327，parser.py 367 #374 | 0 | No such option '--help'.，2 | 870 / 907 | 08f86276 |

三个 pytest 测试都通过，测试进程退出码都是 0。第三个测试预期命令以 2 退出。每例都断言完整输出、命令退出码和独立业务计数器，再由脚本核对进入事件、分支行、顺序及是否截断。首次编写错误文案断言时遗漏引号与句点，按固定版 exceptions.py 修正后重跑三例通过。普通仓库仍不采集完整输出或变量值。

三条轨迹均未标记截断。分别有 12、64、37 条事件未匹配到同一限定名与定义范围，保留原位置，不用于证明目标命中。采集范围限测试函数执行期间的项目主线程。缺失事件不能单独证明没有执行。

## 其他复验

| 用例 | 操作与本次实际结果 |
| --- | --- |
| 05 | 在帮助场景从 #734 跳到 #1485，再返回，恢复第 562 行、功能和所选场景。切换应用内标签可查定义、调用点和事件。页面内最多保留 50 次位置，刷新后清空。模型回答跳转待 D 验证。 |
| 06 | 打开 A 的真实仓库记录 [six · pytest](http://127.0.0.1:8765/report/six/atlas.html) 和 [appdirs · unittest](http://127.0.0.1:8765/report/appdirs/atlas.html)。两者第 5 条分别跳到 six.py 第 82 行、appdirs.py 第 76 行。appdirs 的 76 条事件中，分别选取 user_cache_dir 调用 #33–41、#60–68，可播放、暂停、前后步进，连续返回能恢复前一个实例及整段。 |
| 06 | 另从根链接新导入 [six](http://127.0.0.1:8765/report/6c3dcd7c961e46d5a3b708cb976d4600/atlas.html) 和 [appdirs](http://127.0.0.1:8765/report/3935160d0aea4a208192e88754ccd634/atlas.html)。在 appdirs 首批测试完成前打开静态报告，完成后自动加载记录，保留 appdirs.py 第 44 行。 |
| 08 | 在 [Click 仓库自带测试](http://127.0.0.1:8765/report/b-click/atlas.html) 输入「为什么加上帮助选项就提前退出」。首批通过但目标未观测，B 补选记录命中第 564 行 #2544。确认选择后复用已有记录，没有另跑第三例。[只含首批的报告](http://127.0.0.1:8765/report/b-first/atlas.html)可用于自行补选。 |
| 10 | [异常被捕获](http://127.0.0.1:8765/report/caught/atlas.html) 显示 #7 内层异常退出和 #9 外层处理。[失败](http://127.0.0.1:8765/report/failure/atlas.html)标出测试失败，[超时](http://127.0.0.1:8765/report/timeout/atlas.html)保留 2 条，[截断](http://127.0.0.1:8765/report/limit/atlas.html)测试通过但只保留 3000 条，[缺依赖](http://127.0.0.1:8765/report/missing/atlas.html)可读静态源码。[旧版 six](http://127.0.0.1:8765/report/six-old/atlas.html)显示独立提交 65486e4383f9。跨版本、运行和场景过滤另有自动测试。 |
| 04 回归 | [缓存样例](http://127.0.0.1:8765/report/b-cache/atlas.html) 的 main.py 第 10 行出现两个 price(3)，起始字节列分别为 12、23。选第 23 列再点 #2，保留静态调用点，运行只记录一次进入 price。运行事件仅定位到行，无法证明是哪一列触发。 |

路线箭头是阅读建议。可展开中间引用、同一调用中判断后的事件及静态上下游。仅在父调用有记录时显示实际调用链。调用实例筛选要求同步调用有完整的首尾和连续的父子关系。遇到挂起、父帧缺失或截断时保留整段。普通仓库的步骤说明由规则生成，复杂动态派发仍可能出现缺口。

## 环境与复现

Windows Python 3.12.4，WSL 2 AlgoLab、Docker、gVisor，沿用 A 的 `codeatlas-runner:a2`，容器内 Python 3.12.16、pytest 8.4.2。按 [README](../README.md) 准备依赖和执行器，在项目根目录运行。

~~~powershell
$env:CODEATLAS_INTEGRATION='1'
.\.venv\Scripts\python.exe -m unittest -v
node --check viewer.js
node --check playback.js
node --test test_playback.js
.\.venv\Scripts\python.exe atlas.py demo --trace-trusted main.py --out reports/work-c/demo
.\.venv\Scripts\python.exe verify_c.py
.\.venv\Scripts\python.exe serve.py --open
~~~

- 修复后 61 项 Python 测试中，Windows 开启隔离集成测试通过 60 项，POSIX 权限项在 Linux 容器中单独通过。7 项 Node 测试和两份脚本语法检查通过。首次交付时可信缓存 demo 输出 72、4 条事件。
- Playwright 实测以上跳转与回放。浏览器工具限制直接打开 file 协议。通过一次性静态服务加载 `reports/web/c-greet/atlas.html` 后，服务关闭并断开浏览器网络，仍可切换输入、跳转到第 564 行和返回第 562 行。未验证双击打开。
- `verify_c.py` 更新 c-greet 报告和 reports/phase-c-evidence.json，每次重新分配运行编号。如需重建 A、B 样例，按 [A 阶段](PHASE_A.md) 和 [B 阶段](PHASE_B.md) 运行对应脚本。独立导入的随机编号只适用于本机。

**用户结论**　2026-12-24 用户确认 C 阶段验收通过，对应交付版本 [46e126b](https://github.com/1537180297-crypto/codeatlas/commit/46e126ba29140de0034236637f65df238fd27d40)。
