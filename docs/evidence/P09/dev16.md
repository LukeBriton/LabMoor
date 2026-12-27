# dev16 本机离线候选 · 2026-12-27 UTC

**candidate-released（本机）。** controller/1、local-cpu，SQLite 结构 8008。
本次冻结源码 `a25a1e6b3e58af814cab70627099638d31e1a990`。
`candidate/dev16` 包含 [dev15](dev15.md) 分支的全部提交，保留已验证的送审、拒绝和撤回。
后续 `944643a` 只修正两个测试文件。两次归档的应用摘要一致。公开分支提供源码和验证记录。
未上传安装包，未设置发行标签，未更换研究安装，未把候选标为 accepted。

## 给试用者

Windows 首次试用可直接使用 dev16。已准备好的空根位于 `dist/Try-dev16-a25a1e6`，
双击 `App\Open-LabMoor.cmd` 打开，双击 `App\Manage-LabMoor.cmd` 查看状态或停机。
关闭浏览器后，服务仍可在后台运行。交付前已检查服务为 STOPPED，任务数为 0。
另行安装请按[启动指南](../../27-local-controller.md)在新目录展开已核对的 ZIP。

1. 在「项目登记」建一个项目。打开「新建实验」并保存一份普通草稿。
2. 在「草稿与审批」点「保存为模板」。到「参数模板」调整学习率或轮数，
   核对原参数和变化后另建草稿。可继续保存为 v2，再从 v1 起草。
3. 逐份审阅批准后才能入队。[模板指南](../../35-grid-templates.md)有 PowerShell 示例。
   模板不继承授权、批准、前置任务或检查点。用助手时按[授权说明](../../28-controller-mcp.md)
   选择所需角色。助手不能访问模板，仍可按原项目权限查看新计划的参数。
4. 有旧历史时请先读[停机恢复](../../30-controller-backup.md)和[回退说明](../../26-version-coexistence.md#回退到旧版本)。
   未安装 dev15 时不需要中间升级。两版已产生的数据不会自动相互同步。

## 构建与复核

从仓库根执行
`python -I -B -X utf8 tools/build-candidate.py --commit a25a1e6b3e58af814cab70627099638d31e1a990 --dest dist/candidate-a25a1e6`。
Windows Python 3.13.7，build 1.6.1、setuptools 84.2.1、wheel 0.48.0。wheel 266 项，sdist 494 项。
ZIP 17 项，其中 SHA256SUMS 核对另 16 项。外层清单 18 项也已逐项复核。

| 对象 | SHA-256 |
|---|---|
| LabMoor-0.1.0.dev16-offline.zip | `538affbf170e8a84124a0b2fcb8f7d7614c5c9745a763bb7caa58296cf217097` |
| labmoor-0.1.0.dev16-py3-none-any.whl | `5d62c329a1a9346471815c4837ba08c3616aec93d7d89ac229a3d2aac5e4fcc8` |
| labmoor-0.1.0.dev16.tar.gz | `f3bc2c6d1948d1354035f25d8cedaabf4f818d43db138cb045f8898f173c2b11` |
| 代码与静态资源 | `514bddc40b4c7850b4054959d18e90892a2b4c3ca0d68a4f254daaa389da1bc9` |
| 内置分类器 | `b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929` |

dev15 与 dev16 的 wheel 中，原有 execution 模块和内置训练源码逐文件一致。
没有更换旧版 Runner。另见[research-3.1 缺索引时的只读核算](../P06/audit-reads.md)。
该改进只影响合格的本机离线读事务，未迁移现有研究数据库。

**摘要的适用范围。** 在同一台 Windows 机器、相同工具版本下从 `a25a1e6` 再构建一次。
两次 wheel 逐字节相同。sdist 的 494 个普通文件逐字节一致，成员顺序相同，
但 tar 中的时间和校验字段、gzip 时间不同。因此 sdist 归档摘要变化，
离线 ZIP 中仅 build.json 的 sdist_sha256 与内部 SHA256SUMS 随之变化。
上表归档摘要只适用于本次实际交付的文件。独立打包时应重新核对本地构建清单。
没有替换已通过安装与回退验证的制品。

## 安装版与工作流

Windows 端与非 root WSL 按 `install-local.py --wheel … --sha256 … --app … --home … --local-cpu --initialize`
各安装到含中文、空格和 & 的新目录。浏览器测试使用安装版解释器的绝对路径作为
`LABMOOR_TEST_PYTHON`，Chromium 141.0.7390.37。下列专项与 pytest 口径不同，不能相加。

| 场景 | 实测操作与结果 |
|---|---|
| S1、S7 首装、重启和维护 | Windows 另将已核验 ZIP 解压，在干净目录运行随包 Install-LabMoor.cmd、--check、--no-open、--status、--stop，再查状态和构建。两端安装版 check-controller-desktop.py --require-wheel 通过。Windows 隐藏的 Tk 8.6.15 实测真实控件、模式冲突、实例更换、旧备份决定失效、预演与恢复。WSL 使用 --expect-unavailable，确认无图形界面时 CLI 可读 |
| S2、S3 后台合成实验 | node tools/controller-browser.mjs 实测 4 次配对，16 项任务各 55 轮，12 项结果比较，关闭页面继续、独立续算到 200 轮、保留原报告、暂停和排空、重启与逐项排程 |
| S3 模板 | node tools/check-grid-templates.mjs --require-wheel 核对两个登记 17 个版本、3 次拒绝过时提交、3 项实际 CPU 任务、重启、翻页和 390 px。核对[源码界面测试](../P08/template-ui.md)。实跑指南中的 PowerShell 示例，得到 v2 和 v1，学习率及轮数两项变化，未创建任务 |
| S4 审阅与并行协作 | check-plan-review.mjs --require-wheel --expiry 覆盖 15 份计划、3 项旧决定、真实 300 秒过期、重批和撤回。check-controller-mixed.mjs --require-wheel --expiry 以四个受托客户端和 GUI 核对 4 项任务、344 项进度、291 条原事件、60 秒实际到期和单计划授权 |
| S4 版本和权限 | 双端 check-template-mcp.py --require-wheel --archives 分别用 8 个 stdio 进程，对照 8006、8007 归档和 8008 安装版。模板 2 版，批准消费一次，4 个任务成功。见[归档固定方法](../P08/template-mcp.md)。check-review-mcp.py 各用两个进程，三次送审后分别拒绝、撤回和入队 |
| S4 MCP 与分享 | 双端 check-controller-mcp.py、check-report-mcp.py --require-wheel 各自通过。Windows 额外使用 --codex 初始化，执行、单计划、单报告分别 10、8、4 个工具，旧入口 check-codex.py --legacy 另验 2、22、5 个工具。未发起模型对话。check-report-share.mjs 比较 22 份授权、2 页、2 份报告及独立撤销 |
| S5 指标 | 两端 check-controller-series.py、check-alignment.py --require-wheel 核对 1 MiB 共 22 段的接收和重启、两份资料恢复与导出。Windows measurements-browser.mjs、check-alignment.mjs --require-wheel 检查 6 份资料、跨页 22 个文件、257 个对齐行、两种导出格式与丢失回执 |
| S5 回环 SSH | WSL 非 root 用测试目录独立安装 Paramiko 5.1.0 及依赖，运行 tools/check-local-transfer.py 和 tools/check-routes.py。CPU 准备走管道，限测试夹具适配本机存储类型，OpenSSH 只连接回环地址。验证原通道与备用通道、主机身份不符时拒绝、一次提交。7 次取回，5 次独立审批。断片后续传 65,537 字节，完整对象 33,619,969 字节，来源变化时拒绝发布，断线后身份待核。相邻 4 个文件 52 项通过，48.93 秒。方法见[回环记录](../P08/local-transfer.md) |
| S6 升级和回退 | Windows 和 WSL 从 dev7 至 dev15 的九个安装版分别升级、二次恢复并回退。Windows 浏览器另以各安装的解释器运行 controller-browser.mjs --restore-dev7 至 --restore-dev15。九组均能核对恢复历史和重新批准的边界。详细范围见下表 |
| 旧研究模式 | 两端 check-coexistence.py 以 dev15 为基准、dev16 为候选双向安装，Windows 另核对 dev6。对 research-3.4 的合成夹具，核对同一 Attempt、一次发送围栏、512 KiB 日志、32 MiB 对象、MCP 共享预算、只读范围和撤销。未连接实际研究主机 |

工具均在 `tools/` 下。开发副本的 `npm run build` 核对 26 项本地资源和模块关系。
`npm test` 的原工作台 Chromium 桌面及移动宽度通过。
安装版模板截图位于本机 `dist/preview-a25a1e6`，包括桌面 `local-grid-variant.png`
和窄屏 `local-grid-origin-mobile.png`，仅使用合成资料。安装目录、私有根、截图均不进 Git。
原研究模式的双向测试使用旧控制根格式 1，与下表的 8001 至 8008 相互独立。

## 降级和回退

通过[跨版脚本](../../../tools/check-controller-upgrade.py)按[固定摘要](../../30-controller-backup.md#dev16-候选)安装。
每个来源独占新目录。核对原任务、逐轮指标、检查点和事件前缀，按来源版本检查排程、
共享报告、审批、传输状态和精确字节。预演不创建目标。正式恢复保留旧根，
新根保持停机，启动时暂停，未消费批准重置、旧授权撤销、原排队项阻断。
再保存两版模板，选 v1 并固定当前 v2，重新导出和恢复，核对草稿未获批准。

| 旧版 | 结构 | 直接打开另一版的根 | 旧版读取 8008 备份 | 原应用和原根回退 |
|---|---|---|---|---|
| dev7 | 8001 | 双向拒绝 | 无备份命令 | 已验证 |
| dev8 | 8002 | 双向拒绝 | 拒绝 | 已验证 |
| dev9 | 8003 | 双向拒绝 | 拒绝 | 已验证 |
| dev10 | 8004 | 双向拒绝 | 拒绝 | 已验证 |
| dev11、dev12 | 8005 | 双向拒绝 | 拒绝 | 两版均验证 |
| dev13、dev14 | 8006 | 双向拒绝 | 拒绝 | 两版均验证 |
| dev15 | 8007 | 双向拒绝 | 拒绝 | 原根与 8007 备份均验证 |

这里的另一版均指 dev16。dev8 起依次测试校验、预演、正式恢复 8008 备份，
确认均明确拒绝，没有目标目录，备份与新旧根的文件摘要未变。
原应用重开原根后，旧队列仍待处理。测试仅取消已核实属于本次夹具的排队项，
核对状态为 CANCELLED 后，另批一项三轮合成训练并验证完成。停掉旧版再启动 dev16，
确认新侧保留两版模板及未批准的历史变体，旧版新建的项目没有出现在新侧。两边均已停机。

dev15 另用旧程序直接校验和恢复升级前的 8007 备份。恢复副本的两份批准重置、
三份授权撤销、一项排队工作阻断，送审、拒绝、撤回决定均保留。原目录回退则保留原有授权、
审批与队列，操作员应先对账。故障回退须保留旧应用与原根或可核验的旧结构备份，
只持有 8008 数据无法退到 dev15。没有跨版本反向转换工具。

## 完整回归与静态检查

归档中使用 pytest 9.2.0。关闭插件自动发现，执行
`-B -X utf8 -m pytest -q --maxfail=8 --tb=short -p no:cacheprovider`。
Windows 使用 -I。WSL 主组排除 test_gate_e、test_gate_f、test_snapshot_linux，
三文件在同一版代码的专用隔离环境下以 -I 单独运行。子测试单列。

| 环境 | 版本 | 通过 | 跳过 | 另计子测试通过 | 用时 |
|---|---|---:|---:|---:|---:|
| Windows Python 3.13.7 全量 | `a25a1e6` | 2923 | 108 | 118 | 1761.52 s |
| Windows 修改测试后的关联复测 | `944643a` | 63 | 0 | — | 24.21 s |
| WSL Ubuntu 24.04 非 root Python 3.12.3 主组 | `944643a` | 3013 | 8 | 129 | 1546.82 s |
| WSL 隔离组 | `944643a` | 16 | 0 | — | 90.18 s |

表内均退出 0。Windows 跳过项主要需要非 root Linux、Unix 权限或进程能力。
WSL 跳过 5 项 Tk 窗口与 3 项 Windows 路径行为。关联复测覆盖 test_agent_controller_service、
test_agent_template_projection、test_candidate_package、test_controller_grid_templates。
`ruff check .`、`ruff format --check .`（732 个文件）、`mypy src`（218 个模块）通过。
完整工作区与构建提交对比，应用、静态资源、打包工具及 MANIFEST.in 无差异。

## 发现与修正

- 损坏的模板事件紧邻新草稿时，审阅校验会先发现前一事件摘要变化，返回 REVIEW_DAMAGED。
  已分别断言模板读取、套用与批准的准确错误，所有路径均拒绝写入。专项复测 127 通过，
  1 个仅 Unix 的权限用例在 Windows 跳过。
- 初次升级脚本在示例模板名中用了不允许的 &。将该输入保留为 INVALID_NAME 反例，
  成功路径改用允许的名称。安装路径仍保留 &、中文与空格。
- 首轮 WSL 全量中，五种角色共用一个测试服务，短时间内超过每秒 128 次的上限。
  一次读取收到限流回复，清理请求也被明确拒绝。独立复现后通过构建、模式、根、
  任务状态核对两个专用测试实例，各自只有一项已取消的夹具记录。使用受认证的正常停机入口
  核实 STOPPED。修订 `944643a` 给每种角色独立的测试服务，只在收到明确的 RATE_LIMIT
  时等待一个窗口再尝试一次清理。停机结果不明确时不重复请求。产品限流、权限、协议与
  安装包均未变化。两端各复测 20 项通过，包括模拟一次限流和未确认停机。
  修正前 WSL 主组 3006 通过、8 跳过、同一项 1 失败和 1 清理报错，另计 129 子测试通过，
  1424.00 秒，退出 1。隔离组 16 通过，101.70 秒。修正后复跑结果单列。

## 范围

本机 CPU、回环、受控历史和已列出的兼容路径有效。未验证实验室网络、GPU、实际数据集、
共享存储、站点配额、生产升级或跨用户隔离。现场访问与生产改动均为 0。
公开仓库的工作流仅支持手动触发，本轮未触发托管 CI，未连接外部模型。
后续现场工作需要明确目标、身份和获准操作，先核对只读状态及现有任务，再单独决定维护窗口。
