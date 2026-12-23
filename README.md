# CodeAtlas v0.1

输入 GitHub 仓库网址，生成可搜索的离线函数地图。可信本地 Python 项目还可以记录实际执行事件。无需模型密钥。

[V0.5 需求与系统设计](docs/CodeAtlas-Design.md) · 从功能定位到源码阅读、测试回放和验收。当前代码为 V0.1。

[V0.5 实施计划与分阶段验收](docs/IMPLEMENTATION_PLAN.md) · 四个阶段的开发任务、用户验收步骤和 12 项验收用例。每阶段经用户确认通过后再继续。

## 快速开始

使用 Python 3.12 和 Git。在项目根目录的 PowerShell 运行以下命令。

~~~powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python atlas.py demo --trace-trusted main.py
~~~

打开 atlas.html，点击 checkout 查看它对 price 的两处调用。轨迹中只有一次进入 price，因为第二次命中了缓存。点击事件查看对应函数的位置。

## 远程分析与测试

~~~powershell
.venv\Scripts\python atlas.py https://github.com/pallets/click --out reports/click
.venv\Scripts\python -m unittest -v
~~~

远程模式浅克隆默认分支到临时目录，记录提交 SHA，不安装目标依赖或启动目标程序。也可将网址换成本地目录。每次运行会覆盖输出目录中的 atlas.html 和 atlas.json。报告包含路径和符号，请按源码权限保管。

## 如何读结果

- languages 按扩展名统计 Python、JavaScript、TypeScript、Java、C、C++ 文件，.h 按 C 处理。跳过常见依赖和构建目录，超过 2 MB 或无法按 UTF-8 解码的文件会给出提示。
- nodes 由 Tree-sitter 提取，ID 由相对路径、定义行和字节列组成，均从 1 开始。first 包含 Python 装饰器所在行。
- edges 按调用点记录，优先匹配同文件唯一同名函数，否则在同一语法内唯一匹配。重名歧义会跳过。未解析导入别名、类型分派、跨语言调用和模块顶层调用，可能漏报或误报。
- events 保存 sys.setprofile 的主线程 call 和 return 事件，按文件、函数名和起始行绑定。caller 为空表示直接上级未绑定。协程暂停和恢复也可能产生事件，return 不保证成功返回。
- warnings 记录解析异常、脚本失败和超时。空轨迹不能证明函数未执行。

**仅在完全信任的本地项目中使用 --trace-trusted。** 脚本以当前用户权限运行，无沙箱，可读写文件和访问网络。入口相对项目根目录，依赖需预先安装。30 秒超时仅针对入口进程。远程 URL 禁止直接追踪。

Windows Python 3.12.4 实测 pallets/click 提交 656c391b60c93f2cb052967f7e9c66a8d678900d 得到 91 个 Python 文件、1933 个函数节点、1514 处推断调用。该统计用于复现，不代表精度评估。

v0.1 聚焦静动态分析验证。多模型问答、自动测试环境与分层地图留待后续版本。
