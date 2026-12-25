# CodeAtlas · V0.5 D 阶段

粘贴公开 GitHub 仓库根链接，保存当前提交的源码与函数地图。输入使用时看到的现象、命令参数或报错，查看带文件和行号的实现候选。在隔离环境可用时自动选择已有 Python 测试，核对实际运行是否抵达目标。无需模型密钥。

[C 阶段验收单](docs/PHASE_C.md) · [Click 三种输入回放](http://127.0.0.1:8765/report/c-greet/atlas.html) · [真实测试回放](http://127.0.0.1:8765/report/appdirs/atlas.html)

[B 阶段验收单与实测记录](docs/PHASE_B.md) · [固定版 Click](http://127.0.0.1:8765/report/b-click/atlas.html) · [亲自体验补选](http://127.0.0.1:8765/report/b-first/atlas.html)

[A 阶段验收单与实测记录](docs/PHASE_A.md) · [V0.5 需求与系统设计](docs/CodeAtlas-Design.md)

[V0.5 实施计划与分阶段验收](docs/IMPLEMENTATION_PLAN.md) · 四个阶段的开发任务、用户验收步骤和 12 项验收用例。每阶段经用户确认通过后再继续。

## 快速开始

先打开上方的三种输入回放。选择 greet、greet --help 或关闭自动帮助的场景，对比命令输出、退出码和业务函数进入次数。可播放、暂停、前后步进、拖动进度条、跳到关键行，或从结果倒查。点击「返回上次位置」恢复原场景。新机器按下方步骤配置执行器并运行 `verify_c.py`。

在上方固定版 Click 中输入“为什么加上帮助选项就提前退出”，点第一个帮助候选。左侧按阅读顺序列出测试输入、参数解析、回调登记和关键判断。展开中间引用可查测试断言，展开实际调用链可查父调用。点击结果可定位源码，点击下方测试记录可核对对应事件。新机器需先生成样例。

本机已准备好环境时双击 start.cmd，或打开[本地导入页](http://127.0.0.1:8765/)。试用 https://github.com/benjaminp/six 和 https://github.com/ActiveState/appdirs 。导入完成后点击事件查看对应源码。历史报告保存在 reports/web 的独立目录，atlas.html 可离线打开。

首次部署使用 Python 3.12，在项目根目录的 PowerShell 运行以下命令。

~~~powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python serve.py --open
~~~

## 准备隔离执行器

需要 Linux Docker Engine 已注册 runsc，执行节点能读取临时快照目录。以下命令在使用本地 Docker 的终端运行。下载的是执行器自身依赖，目标仓库不参与构建。镜像构建时断网。

~~~powershell
.venv\Scripts\python -m pip download --dest sandbox/wheels --only-binary :all: pytest==8.4.2 packaging==26.4 pluggy==1.7.0 iniconfig==2.3.1 pygments==2.21.1
docker info --format '{{.Runtimes.runsc.Path}}'
docker build --network=none -t codeatlas-runner:a2 sandbox
~~~

Windows 可用 CODEATLAS_WSL 环境变量指定 WSL 发行版，也可以把名称写在不提交的 sandbox/wsl.local。本次在 AlgoLab 发行版内运行 Docker，详见[部署记录](docs/PHASE_A.md#部署与复现)。隔离不可用时保留静态报告，绝不转为在主机运行外部代码。

从 A 升级到 B 可沿用 a2 镜像。重启服务后，新导入将生成行为索引。A 历史报告保留原有快照和事件，重导入可生成有行为索引的新报告。每份在线报告在首批测试后最多补选一例，选择功能时会按快照、测试、镜像及隔离策略检查已有记录。需要补选时会重新下载原提交并核对文件。若标为 `not_run`，页面会提示未执行原因，保留补选机会，临时故障排除后可重试。静态、本地和离线报告不会自动补选。

从首版 A 升级时，需按上方命令构建 a2 镜像并重启本地服务。历史网页从原有 JSON 读取源码与事件，自动使用新版界面，已导出的离线 HTML 保持原样。重新导入可用新采集器生成独立记录。

执行器检查项目声明和运行依赖，支持仓库内的 -r 引用、-c 约束和当前项目的 -e . 声明，不会运行 pip 指令。requirements-dev.txt 不作为执行门槛。requirements-test.txt 中常见检查、格式化和覆盖率工具可缺省。若实际测试依赖未安装的模块，隔离导入或收集仍可能失败。

## 远程分析与测试

~~~powershell
.venv\Scripts\python atlas.py https://github.com/benjaminp/six --out reports/six
.venv\Scripts\python atlas.py demo --trace-trusted main.py
$env:CODEATLAS_INTEGRATION='1'
.venv\Scripts\python -m unittest -v
.venv\Scripts\python verify_a.py
.venv\Scripts\python verify_b.py
.venv\Scripts\python verify_b.py --fresh
.\.venv\Scripts\python verify_c.py
node --test test_playback.js test_reader.js test_guide.js
~~~

远程导入从 GitHub ZIP 校验实际提交，--revision 可固定 40 位 SHA，--static 可关闭执行。本地目录以纳入快照的文件路径与内容计算版本。命令行会覆盖同一输出目录中的 atlas.html 和 atlas.json，请为不同版本指定不同目录。报告内含源码，应按项目权限保管。verify_a.py 重新生成固定验收样例，会更新同名样例及 reports/evidence.json，不更改网页导入的独立报告。

本地演示中 checkout 对 price 有两处调用。第二次命中缓存，实际只进入 price 一次。verify_b.py 生成固定 Click 和三个本地样例，加 --fresh 会额外准备一份只含首批运行的独立 Click 报告。重建会替换同名样例，详见[复现步骤](docs/PHASE_B.md#环境与复现)。

verify_c.py 在固定版 Click 的临时副本中加入三个受控测试，独立生成 reports/web/c-greet 和 reports/phase-c-evidence.json。三种输入的报告可单独导出 atlas.html 离线阅读。Node 仅用于回放逻辑的开发测试。

## 如何读结果

- languages 按扩展名统计纳入快照的 Python、JavaScript、TypeScript、Java、C、C++ 文件，.h 按 C 处理。跳过常见依赖和构建目录，超过 2 MB 或无法按 UTF-8 解码的源码会在 warnings 和 skipped 中给出提示。
- nodes 由 Tree-sitter 提取，ID 由相对路径、定义行和字节列组成，均从 1 开始。first 包含 Python 装饰器所在行。
- sites 保存调用表达式、起止字节列、求值阶段与候选。edges 只收录有作用域或导入依据、能唯一匹配的函数体静态调用。模块顶层和 Python 默认值单列。Python 识别常见显式导入、别名和同类方法，JS/TS 识别常见相对路径直接导入。仅同名、对象类型未知、动态派发和跨语言调用可能只有候选或未知。
- overview 展示 README、目录、组件和入口。features 保存触发词、出处、阅读步骤、目标和相关测试编号。行为检索依靠关键词和少量同义词，存在漏查及误判。源码检索可直接查路径、定义和原文。
- 远程 runs 和 events 记录测试、环境、状态、截断标记和执行位置。只追踪测试函数执行期间主线程的项目代码。点击事件可定位到快照行。测试通过不能证明指定功能已覆盖。
- 本地 --trace-trusted 继续使用 sys.setprofile，caller 为空表示直接上级未绑定。协程暂停和恢复也可能产生事件，return 不保证成功返回。
- warnings 记录解析异常、脚本失败和超时。空轨迹不能证明函数未执行。

**仅在完全信任的本地项目中使用 --trace-trusted。** 脚本以当前用户权限运行，无沙箱，可读写文件和访问网络。入口相对项目根目录，依赖需预先安装。30 秒超时仅针对入口进程。远程 URL 禁止直接追踪。

Windows Python 3.12.4 实测 pallets/click 提交 b2e30a175449cfda909ee4fbf4a29a6a071cad53 得到 63 个 Python 文件、1670 个函数节点、6132 个调用点、536 处静态匹配的函数体调用。该统计仅用于复现。

A 阶段于 2026-12-23 通过用户验收，B、C 阶段于 2026-12-24 通过用户复验。D 阶段第二个配置使用 OpenKodo 的 `glm-5.3`，超时为 120 秒。Click 样例已在线验证问答、跨运行跳转和返回。[问答自测记录](docs/PHASE_D.md)

### AI 项目导览、逐步讲解与自由追问

在启动服务的进程环境中设置至少一个密钥。DeepSeek 使用 `DEEPSEEK_API_KEY`，OpenKodo（`https://api.openkodo.ai/v1`）使用 `OPENKODO_API_KEY`。程序不自动读取 `.env`。修改环境后重启服务，不要将密钥写进仓库。

1. **AI 项目导览与业务功能卡片（D3-A）**：打开报告顶部「AI 项目导览与业务功能」，选定模型后点击「AI 生成项目导览与业务功能」。界面会弹出一行简洁确认条（标明模型、文件数、字符量与最多 2 次请求，可展开核对发送明细），确认后生成项目用途、主要模块与 3–8 个业务功能卡片，并自动缓存进 `atlas.json` 与离线 `atlas.html`。
2. **选功能逐步讲解与术语卡片（D3-A）**：点击任意业务功能卡片，或在「项目概览与行为查找」输入自然语言现象后点「AI 逐步讲解此现象」，经一行确认后生成 3–7 步关键源码讲解（含做了什么、为什么走到这里、陌生框架/术语人话解说与同版证据跳转）并缓存复用。
3. **自由追问、选区提问与候选对照（D1–D2）**：展开下方「AI 自由追问与模型对照 · 完整预览确认」，可继续使用「跨文件解释」「对照候选入口」「仅问源码选区」完整两步 JSON 预览流程（每题最多三次模型请求，含一次格式重试与一次二次确认补查）。
4. 点击源码编号（如 `S1:L562`）、调用点（如 `C1`）或运行事件（如 `C#374`），再点「返回上次位置」。切换模型后重新确认生成，无需重建索引。

离线 HTML 不调用模型，已缓存的导览与逐步讲解离线仍可直接阅读与跳转。在线服务异常时仍可读源码和回放。模型引用只检查位置是否存在，结论需对照原文核实。

第二轮实测中，DeepSeek（`deepseek-v4-flash`）与 OpenKodo（`glm-5.3`，接入 `reasoning_effort: low` 与有界 SSE 流式读取）均完成了候选题与三场景运行题的同输入双模型对照，并保留早期两次 503 失败与降级记录供对照。详见[双模型复验记录](docs/PHASE_D.md#round2-dual-rerun)。

### D 阶段只读查询

本机已有 C 阶段受控样例 `c-greet` 时，在项目根目录用 PowerShell 对照默认运行和帮助运行。

```powershell
$report = 'reports/web/c-greet/atlas.json'
$runs = (Get-Content -Raw -Encoding utf8 $report | ConvertFrom-Json).runs
$defaultRun = ($runs | Where-Object test_id -Like '*::test_default').run_id
$helpRun = ($runs | Where-Object test_id -Like '*::test_help').run_id
python evidence.py $report src/click/decorators.py 562 564 --run $defaultRun --run $helpRun
```

省略所有 `--run` 时只读取源码。一次可选 1–80 行，查询不会重跑测试或向外发送数据。事件列表为空仅表示选区内没有匹配记录。程序可核对引用位置，结论是否符合原文仍需人工检查。
