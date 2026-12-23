# CodeAtlas · V0.5 A 阶段

粘贴公开 GitHub 仓库根链接，保存当前提交的源码与函数地图。在已配置的隔离环境中，系统会为符合条件的项目自动选择一个现有 Python 测试。无需模型密钥。

[A 阶段验收单与实测记录](docs/PHASE_A.md) · [V0.5 需求与系统设计](docs/CodeAtlas-Design.md)

[V0.5 实施计划与分阶段验收](docs/IMPLEMENTATION_PLAN.md) · 四个阶段的开发任务、用户验收步骤和 12 项验收用例。每阶段经用户确认通过后再继续。

## 快速开始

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

从首版 A 升级时，需按上方命令构建 a2 镜像并重启本地服务。历史网页从原有 JSON 读取源码与事件，自动使用新版界面，已导出的离线 HTML 保持原样。重新导入可用新采集器生成独立记录。

执行器检查项目声明和运行依赖，支持仓库内的 -r 引用、-c 约束和当前项目的 -e . 声明，不会运行 pip 指令。requirements-dev.txt 不作为执行门槛。requirements-test.txt 中常见检查、格式化和覆盖率工具可缺省。若实际测试依赖未安装的模块，隔离导入或收集仍可能失败。

## 远程分析与测试

~~~powershell
.venv\Scripts\python atlas.py https://github.com/benjaminp/six --out reports/six
.venv\Scripts\python atlas.py demo --trace-trusted main.py
$env:CODEATLAS_INTEGRATION='1'
.venv\Scripts\python -m unittest -v
.venv\Scripts\python verify_a.py
~~~

远程导入从 GitHub ZIP 校验实际提交，--revision 可固定 40 位 SHA，--static 可关闭执行。本地目录以纳入快照的文件路径与内容计算版本。命令行会覆盖同一输出目录中的 atlas.html 和 atlas.json，请为不同版本指定不同目录。报告内含源码，应按项目权限保管。verify_a.py 重新生成固定验收样例，会更新同名样例及 reports/evidence.json，不更改网页导入的独立报告。

本地演示中 checkout 对 price 有两处调用。第二次命中缓存，实际只进入 price 一次。

## 如何读结果

- languages 按扩展名统计纳入快照的 Python、JavaScript、TypeScript、Java、C、C++ 文件，.h 按 C 处理。跳过常见依赖和构建目录，超过 2 MB 或无法按 UTF-8 解码的源码会在 warnings 和 skipped 中给出提示。
- nodes 由 Tree-sitter 提取，ID 由相对路径、定义行和字节列组成，均从 1 开始。first 包含 Python 装饰器所在行。
- edges 按调用点记录，优先匹配同文件唯一同名函数，否则在同一语法内唯一匹配。重名歧义会跳过。未解析导入别名、类型分派、跨语言调用和模块顶层调用，可能漏报或误报。
- 远程 runs 和 events 记录测试、环境、状态、截断标记和执行位置。只追踪测试函数执行期间主线程的项目代码。点击事件可定位到快照行。测试通过不能证明指定功能已覆盖。
- 本地 --trace-trusted 继续使用 sys.setprofile，caller 为空表示直接上级未绑定。协程暂停和恢复也可能产生事件，return 不保证成功返回。
- warnings 记录解析异常、脚本失败和超时。空轨迹不能证明函数未执行。

**仅在完全信任的本地项目中使用 --trace-trusted。** 脚本以当前用户权限运行，无沙箱，可读写文件和访问网络。入口相对项目根目录，依赖需预先安装。30 秒超时仅针对入口进程。远程 URL 禁止直接追踪。

Windows Python 3.12.4 实测 pallets/click 提交 656c391b60c93f2cb052967f7e9c66a8d678900d 得到 91 个 Python 文件、1933 个函数节点、1514 处推断调用。该统计用于复现，不代表精度评估。

A 阶段已于 2026-12-23 通过用户验收。功能索引、交互回放和模型问答分别留给 B、C、D 阶段。
