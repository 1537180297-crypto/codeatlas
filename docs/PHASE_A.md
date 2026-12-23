# A 阶段验收记录

## 2026-12-23 修复后复验

| 记录项 | 第二次交付 |
| --- | --- |
| 阶段与版本 | A · [修复提交 85a0b2a](https://github.com/1537180297-crypto/codeatlas/commit/85a0b2abf2b4c8ccc0eaca1a99ae31ad4c8c1df4) · [打开导入页](http://127.0.0.1:8765/) |
| 复现条件 | 同下方环境，执行器更新至 codeatlas-runner:a2，镜像 ID 为 sha256:35b194247075590954a59b9d3fd4990d9d1ac199633218bc68cca81779d738ca。按“部署与复现”构建并开启集成测试 |
| 操作与结果 | 用例 01、06、09、10 相关回归见下表。26 项中 Windows 运行 25 项通过，唯一要求 POSIX 权限的测试在 Linux 容器单独通过。可信本地演示输出 72，4 条事件。结束后无 CodeAtlas 容器残留 |
| 未解决问题 | 历史报告保留原始事件，缺失或误采的事件需要重新导入才能更正。原离线 HTML 继续使用导出时的界面。只检查常见依赖清单，动态安装及任意 pip 选项不在支持范围内。独立物理节点、压力测试仍未验证 |
| 用户结论 | **2026-12-23 验收通过**。用户确认“A阶段确认验收通过”。对应代码 `85a0b2a`，交付版本为 [5c50fe1](https://github.com/1537180297-crypto/codeatlas/commit/5c50fe18160b0dadd4ffd2e6ed7988758fb9edf5)。 |

| 问题 | 修复前 | 复验操作及结果 |
| --- | --- | --- |
| BUG-01 | 未耗尽生成器会把 tearDown 录入轨迹 | 正常返回、局部生成器、异常退出三种沙箱用例均在根测试结束时停止，未误报截断。真实超时和 3000 条上限仍有不完整标记 |
| BUG-02 | tests/requirements.txt 遮住上级项目 | 带 src 的样例正常导入。将上级 requires-python 改为 >=3.14 后拒绝执行 |
| BUG-03 | unittest 匿名模块无法相对导入 | 嵌套包用例从上级 helper 相对导入成功，原单文件用例通过 |
| BUG-04 | 开发工具和 pip 指令阻止零依赖测试 | 含开发清单、本地可编辑安装、索引选项、引用和约束的受控测试通过。真实缺包和越界引用仍被拒绝 |
| BUG-05 | 误选辅助文件和带构造函数的 pytest 类 | testing.py、testutils.py 和自定义构造类不再作为 pytest 入口，沙箱实际运行 test_z.py::test_ok |
| BUG-06 | 原始序号、父调用、候选和过滤空态缺失 | Playwright 在历史 appdirs 报告中核对父调用 #1 及第 76 行。另用受控报告核对序号 37、两处候选、点击第二项跳至 b.py 第 1 行和过滤后 0 条事件提示 |
| BUG-07 | 非 UTF-8 源码计入语言数量且缺少警告 | 一个正常文件、一个非 UTF-8 文件和一个超限文件只统计一个，另两条跳过原因和警告一致 |
| BUG-08 | umask 0077 下中间目录权限为 0700 | 在 Linux 临时文件系统上隔离测试解压逻辑，根目录和两级子目录均为 0755，文件为 0644。未使用解析器 |

通过新版服务重新导入以下三个公开仓库，均退出 0、轨迹未截断。链接指向本机复验记录。

| 复验报告 | 提交 | 运行编号 | 事件数 |
| --- | --- | --- | --- |
| [six](http://127.0.0.1:8765/report/825b1df81c11493494d4b402c3173e81/atlas.html) | c8e394065cd541a16c040515dc0afb85cf22a7c3 | 107ec44f9cdc40549b4167272fa967f0 | 8 |
| [appdirs](http://127.0.0.1:8765/report/4bdeda83c4a049ef82f4f7e060ed724a/atlas.html) | 8734277956c1df3b85385e6b308e954910533884 | 94785fed1650478597314552de02157c | 76 |
| [click](http://127.0.0.1:8765/report/de67fa2119c34cbe83499228e2550053/atlas.html) | 656c391b60c93f2cb052967f7e9c66a8d678900d | f1a3ea7e4c374ce2b5c0afc72bdf443a | 254 |

## 运行前预期

| 用例 | 仓库与固定提交 | 预期位置 |
| --- | --- | --- |
| 01、06 | [benjaminp/six](https://github.com/benjaminp/six/tree/c8e394065cd541a16c040515dc0afb85cf22a7c3) · c8e394065cd541a16c040515dc0afb85cf22a7c3 | pytest 的 test_six.py 第 32 行 test_add_doc 进入 six.py 第 80 行 _add_doc，执行第 82 行赋值 |
| 01、06 | [ActiveState/appdirs](https://github.com/ActiveState/appdirs/tree/8734277956c1df3b85385e6b308e954910533884) · 8734277956c1df3b85385e6b308e954910533884 | unittest 的 test/test_api.py 第 16 行 Test_AppDir.test_helpers 进入 appdirs.py 第 44 行 user_data_dir，执行第 76 行系统判断 |
| 10 | [six 1.16.0](https://github.com/benjaminp/six/tree/65486e4383f9f411da95937451205d3c7b61b9e1) · 65486e4383f9f411da95937451205d3c7b61b9e1 | 切换时源码来自各自提交，不沿用上一个版本的运行编号和事件 |

## 本次交给用户的验收单

| 记录项 | 2026-12-23 首次交付 |
| --- | --- |
| 阶段与版本 | A · [代码提交 f7e9643](https://github.com/1537180297-crypto/codeatlas/commit/f7e9643a0be8ce8291082a2f8b5bc3f532de3188) · [打开导入页](http://127.0.0.1:8765/)或双击 start.cmd。可换链接、打开历史报告、点事件核对源码 |
| 复现条件 | 上表三个固定提交，Windows Python 3.12.4 主程序，WSL 2 Linux 执行节点，Docker 29.1.3、runsc 20261207.4、Python 3.12.16、pytest 8.4.2。无模型 |
| 操作与结果 | 见下表及[运行摘要与前 12 条事件](phase-a-evidence.json)。完整事件与源码在本机 reports/web 下，目录名与摘要中的 key 一致 |
| 未解决问题 | 本机 WSL 与分析端共享物理电脑，未验证独立物理服务器。未测恶意项目对采集器的干扰、资源耗尽压力和重启后服务自启。固定环境无法覆盖任意项目依赖，复杂项目可能无法执行 |
| 用户反馈 | 首次交付后用户提出 BUG-01 至 BUG-08，要求修复。修复前后对照及最终验收结论见上方复验记录。 |

## 操作与结果

表内链接使用本机服务。报告中展开“运行环境、快照与采集范围”可查完整编号，或打开同目录 atlas.json。

| 编号 | 用户操作 | 预期 | 实际与自测结论 |
| --- | --- | --- | --- |
| 01、06 | 在首页粘贴 https://github.com/benjaminp/six ，导入后点第 5 条事件 | 自动锁定提交，选中 pytest 用例，显示环境和退出码，定位文档赋值 | [six 报告](http://127.0.0.1:8765/report/six/atlas.html) · c6fcd1b6。test_six.py::test_add_doc 通过，退出码 0，8 条事件，定位到 six.py 第 82 行。A 自测通过 |
| 01、06 | 再粘贴 https://github.com/ActiveState/appdirs ，点第 5 条事件 | 选中 unittest 用例，定位系统判断 | [appdirs 报告](http://127.0.0.1:8765/report/appdirs/atlas.html) · dd588de6。test/test_api.py::Test_AppDir::test_helpers 通过，退出码 0，76 条事件，定位到 appdirs.py 第 76 行。A 自测通过 |
| 01、10 | 输入 https://github.com/benjaminp/six/tree/main ，再打开[旧版](http://127.0.0.1:8765/report/six-old/atlas.html)，返回首页切换[新版](http://127.0.0.1:8765/report/six/atlas.html) | 提示根链接格式，旧报告不变，同一文件的版本和运行分开 | 页面给出有效格式。旧版 8cd80994 的 six.py 为 1.16.0，新版 c6fcd1b6 为 1.17.0。逐条核对快照、运行、场景、序号和源码行，自测通过 |
| 09 | 查看[停用隔离](http://127.0.0.1:8765/report/blocked/atlas.html)和[缺依赖](http://127.0.0.1:8765/report/missing/atlas.html)，点静态函数 | 明示阻塞原因，不在主机运行，源码可读 | 8f81af4f 未启动，0 条事件，已点击 _add_doc 定位第 80–82 行。与成功报告的源码、187 个函数、108 处推断调用相同。aa5d13cb 在预检查发现 missing-atlas-package 后停止，执行器退出码 3，测试未运行。自测通过 |
| 10 | 查看[超时](http://127.0.0.1:8765/report/timeout/atlas.html)和[截断](http://127.0.0.1:8765/report/limit/atlas.html) | 保留部分轨迹，完整性与测试状态分开 | 41c995f8 将等待 60 秒的用例限制在 5 秒，保留 2 条事件，超时无正常退出码。14b8f44b 通过，退出码 0，3000 条事件后标记不完整。自测通过 |
| 10 | 对比[断言失败](http://127.0.0.1:8765/report/failure/atlas.html)、[外层捕获](http://127.0.0.1:8765/report/caught/atlas.html)和[协程](http://127.0.0.1:8765/report/coroutine/atlas.html) | 区分异常退出、正常返回和恢复 | 48fac920 失败，退出码 1，4 条事件。345c2184 内层异常退出、外层处理并正常返回，12 条事件。443f716e 共 9 条，task 的进入、暂停、恢复和唯一一次正常返回均使用调用 #3。自测通过 |

Playwright 通过网页实填两个根链接，核对无效输入、事件跳转、版本、停用、缺依赖和超时状态。网页导入会生成新的运行编号。表格编号来自代码提交后用 verify_a.py 生成的固定样例。超时、缺依赖、截断、异常和协程为自建受控样例，均在真实隔离容器执行或预检查。用例 01 的功能索引待 B，06、10 的交互回放待 C。

## 隔离及清理实测

- 初次非特权运行在读取 /root/.ssh 元数据时遇到 PermissionError，两仓均未执行。改为检查凭据路径的读取权限后重建镜像，复测两仓和受控用例通过。凭据检查同时核对环境变量白名单与 Docker 套接字访问。仅挂载临时快照到 /repo。
- 在导入目标模块前检查内核 4.19.0-gvisor、仅回环网卡及外连失败、UID/GID 65534、有效权限位清零、禁止新增权限、根目录和源码只读、/tmp 实写实读后清除。每次结果保存在运行摘要的 checks 字段。
- 另一次受控超时探针 f6a9903b5b06491c8c9514f599e08246，容器 291c4dc56e2b。节点侧 docker inspect 返回 runsc、none、只读根目录、65534:65534。该容器的 Linux cgroup v2 读数为 cpu.max = 100000 100000、memory.max = 1073741824、pids.max = 64，即 1 核、1 GiB 和 64 个任务。沙箱内部虚拟文件的 pids.max 显示 max，以节点侧读数为准。节点提示不支持额外的交换空间限额。
- 常规限制为 30 秒、64 MiB 临时区、3000 条事件、1 MiB 协议输出。禁用容器日志，丢弃测试标准输出和错误输出。所有已创建容器的 removed 均为 true。完成后复查 docker ps -a --filter name=codeatlas-，结果为空。
- 采用 Python 3.12 sys.monitoring。PY_RETURN 与 PY_UNWIND 区分正常和异常退出，PY_YIELD、PY_RESUME 和 PY_THROW 保留帧身份，避免把暂停误计为结束。只采集测试函数执行期间的项目主线程。缺少直接父帧依据时留空。按路径、限定名、定义行及装饰器范围绑定，歧义留候选和原因。记录由同进程产生，结构与位置校验不提供防伪保证。

## 部署与复现

本机用 AlgoLab 发行版中已有的 runsc，在独立 Linux 容器内运行外部代码。WSL 内 Docker Engine 停止时，可在独立终端启动并保持打开。

~~~powershell
wsl.exe -d AlgoLab --exec dockerd --iptables=false --ip6tables=false --bridge=none
~~~

首次配置按 [README](../README.md) 下载固定环境所需的 wheel。本次沿用本地已缓存的 DaoCloud Python 基础镜像，摘要 sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14。使用 WSL 中的传统构建器，运行镜像 ID 见证据文件。

~~~powershell
Set-Content -LiteralPath sandbox/wsl.local -Value 'AlgoLab' -Encoding ascii
wsl.exe -d AlgoLab --exec env DOCKER_BUILDKIT=0 docker build --network=none --build-arg BASE=docker.m.daocloud.io/library/python:3.12-slim -t codeatlas-runner:a2 sandbox
$env:CODEATLAS_INTEGRATION='1'
.venv\Scripts\python -m unittest -v
.venv\Scripts\python atlas.py demo --trace-trusted main.py
.venv\Scripts\python verify_a.py
.venv\Scripts\python serve.py --open
~~~

共 17 项测试通过，包括原有 5 项和 3 项真实沙箱集成测试方法，覆盖 src 子项目、装饰器、Python 版本不兼容及六种受控场景。未设置 CODEATLAS_INTEGRATION 时跳过上述 3 项。可信本地演示输出 72，4 条事件，静态两次调用 price，实际只进入一次。

## 范围与限制

公开 ZIP 限 32 MiB、解压 64 MiB、12000 项。报告保存成功读取的文本、路径、语言、文件摘要、依赖清单和跳过原因。跳过链接、构建目录、二进制、常见敏感文件、非 UTF-8 及超过 2 MB 的单文件。本地默认只保留支持语言、README 和依赖清单，版本由所收录文件的路径和内容决定。命令行重复使用输出目录会覆盖旧文件，网页每次生成独立目录。

每次择优运行一个同步测试，跳过装饰器标记的测试，支持常规 pytest 函数、测试类及 unittest.TestCase 方法。预检查覆盖常见 pyproject.toml、setup.cfg 和 requirements 声明。动态安装脚本、所有系统依赖及外部服务需求无法靠静态规则完全识别。未声明的缺包可能在隔离导入或收集时表现为准备失败。未安装仓库要求的任意依赖。
