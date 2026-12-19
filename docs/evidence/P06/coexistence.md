# 并列开发与兼容性记录

2026-12-19 UTC，起点 `f7cab0d35f009530ef5d569bf6d9dbba782fbe94`。本机、跟踪分支、
私有远端 main 一致，`git status --porcelain=v1 --branch` 仅有 `## main...origin/main`。
本次授权连续推进本机候选、隔离验证和普通推送。维护者验收另列。原 0.1.0.dev1
及其启动器、控制器、MCP 配置和现场部署保留。没有读取实际研究账本或复制其内容。

## 首轮候选 0.1.0.dev2

- R04、R19、R20、R21、R23。临时数据库复现[同列异约束及外来库问题](../../adr/0040-controller-coexistence.md)。
  新测试在修复前 15 失败、16 通过。现有 SQLite 语句集中到 `execution/layout.py`，
  事务入口和预检核对表定义、唯一约束、版本和审计，按原时机创建可选表。
  `test_controller_compatibility.py` 另覆盖移走、截断、链接、外来库、损坏与中断回滚。
- R01、R15、R16、R20。包内能力发现、可选只读快照、安装根短指纹、工作台版本与
  传输上限分别由 `test_capabilities.py`、`test_local_installer.py` 和
  `tools/workbench-browser.mjs` 验证。无新运行依赖。历史 Runner 和引导摘要保持不变。
- Windows 3.13.7，隔离的开发环境复用已有测试包。首次 `python -B -m pytest -q`
  为 1453 通过、100 跳过、118 子测试通过、2 失败。原因是临时目录设在 Git 树内，
  两个非 Git 选源用例被边界检查正确拒绝。将 TEMP/TMP 指向树外后，按上述三个文件
  加 `test_research_discovery.py` 重跑为 55 通过、2 项 POSIX 条件跳过。
  Ruff 检查与格式、mypy、`npm run build` 和 `npm test` 首轮通过。
  Chromium 141 桌面和窄屏使用合成控制端，检查诊断、离线流程与原有工作流。
- WSL Ubuntu 24.04 首次专项验证因归档遗漏历史 gates.md 文件 2 失败、149 通过。
  补齐后虚拟环境的解释器路径与 P02 原资格用例固定身份不同，6 失败后停止。
  不改断言。改用 `/usr/bin/python3.12` 后两个相关文件 20 通过、2 子测试通过。
  Gate E/F 单独在可隔离导入本轮源码的环境运行，8 通过。
  同一轮结构修复源码在 Linux 文件系统上以 `/usr/bin/python3.12 -B -m pytest -q
  --ignore=tests/test_gate_e.py --ignore=tests/test_gate_f.py` 完成其余回归，
  1546 通过、1 项 Windows 路径条件跳过、129 子测试通过。此轮尚未加能力查询。

## 双安装验证及新增回归

代码起点 `0315e28`，仅用于隔离验证，**不要部署这个中间构建**。按
`git diff --name-only f7cab0d 0315e28` 可列出 39 个文件。以 `git archive` 导出，
设置提交时间为 SOURCE_DATE_EPOCH，用 `python -I -B -m build --no-isolation`
从 sdist 生成 wheel。核对过的两个实验输入为

| 版本 | SHA-256 |
|---|---|
| dev1 · f7cab0d | `9dca9157c2a0208a2a047db4b25a8b26f7e06eae3acff1e3039021a52f997330` |
| dev2 · 0315e28 | `84560fdfd8cd85cf6057e4ba839f7f2da491f8444c6c80287b278a0e24f84f70` |

R04、R07、R09、R10、R13、R15、R16、R20、R23。在 Windows Python 3.13.7 和
WSL Ubuntu 24.04 Python 3.12.3 的开发环境中，分别用下列命令验证两个方向。
参数指向独立保留的包和对应摘要，不能使用活动应用目录或原有控制根。

```sh
python -I -B tools/check-coexistence.py --baseline "$old" --baseline-sha256 "$oldHash" --candidate "$next" --candidate-sha256 "$nextHash"
```

两个系统均以 0 退出。每个方向新建临时 Unicode 控制根，分别安装两个不含开发包的
venv。安装器拒绝错误指纹。独立包在合成的丢确认后保留 1 条发送围栏、原 Attempt 和
预留，只向原目标校对，确认终态后释放。互换版本续读 512 KiB 边界的日志和 32 MiB
边界的检查点，完成校验。两个同版前后端通过配对 HTTP 依次核对详情。三个并发
MCP stdio 子进程核对监控权限、预算去重、跨版消费及独立撤销。两版均拒绝未来
非零版本的写事务，主文件字节不变。测试使用真实本地 SQLite、文件、安装及进程，
SSH 为受控替身。没有交叉加载不同版本的浏览器资源，没有使用生产账本。

- Windows 再跑 `python -I -B -m pytest -q tests/test_research_download.py`，29 通过。
  `npm test` 在 Chromium 141 桌面和窄屏流程通过。以上两个工具、安装夹具和
  下载夹具已通过 Ruff 检查与格式复核。
- Windows 归档全量回归 1458 通过、100 跳过、118 子测试通过、4 失败。深目录下
  TensorBoard 事件路径超出本机 Windows 路径上限，含两次产品写入、两次测试准备。
  短临时根下 `test_research_tensorboard.py` 和 `test_research_discovery.py` 合计
  23 通过、2 跳过。短根复核没有解决长路径产品故障。
- 独立审查复现首次事务回滚后空库被拒及并发首次打开误拒。保留对来历不明的零版本
  文件的拒绝，修正首用时机后重新验证，再交付候选版。原 dev1 未受到此项回归影响。

`5d283c9` 变更为 `tools/check-coexistence.py`、`tests/installed_peer.py`、
`tests/test_research_download.py`、`MANIFEST.in`、`FILES.md` 和本记录。
开发分支仍为 main，检查时远端为 f7cab0d，尚未推送中间构建。
上述归档的 WSL 完整检查为 1553 通过、1 项 Windows 条件跳过、129 子测试通过，
另有独立 Gate E/F 8 通过。命令和运行方式与首轮 Linux 复核相同。

## 首次打开修复 · 4fc8b72

`execution/ledger.py`、`tests/test_controller_compatibility.py`、ADR-0040 和本记录。
R01、R04、R20、R21。增加未知 Run 查询后重试、受控并发首次写入、实际子进程分别
在基础建表和第一次操作中退出、原有空目录拒绝五项测试。修复前
`python -I -B -m pytest -q tests/test_controller_compatibility.py -k "first or empty_execution"`
4 失败、1 通过。改为先发布已提交的基础库后，按以下命令复核。

```sh
python -I -B -m pytest -q tests/test_controller_compatibility.py tests/test_capabilities.py tests/test_research_onboarding.py tests/test_research_verification.py tests/test_research_access.py tests/test_local_installer.py tests/test_research_backup.py
```

Windows 109 通过、3 项 POSIX 条件跳过。另在三个临时根各用六个独立进程首写，
保留 18 条不同审计，三库 quick_check 均为 ok。WSL 于 Linux 文件系统用
`/usr/bin/python3.12 -B -m pytest -q` 跑上述前五个文件，87 通过。未模拟硬件断电。

## Windows 事件导出 · d612cec

R15、R19、R20。`research/eventfiles.py`、`tests/test_research_tensorboard.py`、
工作台手册和本记录。复现目录创建 WinError 206 和长事件文件原子改名失败。
仅在本机核过的报告目录下派生内部 Windows 长路径。检查本地盘、路径链和同一父目录
身份，保留原相对路径、摘要、冲突拒绝和原子发布。测试访问长路径时使用独立路径，
不调用产品路径生成器。深临时根下 `python -I -B -m pytest -q
tests/test_research_tensorboard.py` 25 通过、1 项 POSIX 条件跳过。覆盖 Unicode、
非 BMP 字符、二次发布、冲突、UNC 与设备路径拒绝。映射盘和身份异常为注入。
不证明第三方查看器或上游报告支持任意深度。没有修改系统策略。

## 共享项目归属 · 1e1bac2

R02、R16、R19、R21。复现同名、同文件允许清单、同快照改绑到另一根后，旧共享
仍能生成对应新登记的草稿并消耗额度。没有复现读取未授权实验或原始日志。
改动为 [ADR-0041](../../adr/0041-project-registration.md) 和索引、`research/project_scope.py`、
`agent/{grants,prepare,queries}.py`、`tests/test_agent_project_scope.py`、本机 Agent 手册、
`FILES.md` 和本记录。在查询、准备时复核原登记、最新审计和本地登记文件。
保留原共享 v1/v2 形状、工具和按实验授权的历史读取。

Windows 新增测试 7 通过。另用 `python -I -B -m pytest -q` 验证七个 `test_agent_*.py`
及 `test_research_{tensorboard,reporting}.py`，111 通过、1 项 POSIX 条件跳过。
覆盖双项目同快照、顺序、分页、独立日志和请求、预算、改绑恢复、登记审计丢失、操作者
不符和登记文件更新未提交。实际使用前仍要检查旧共享进程，不能由新安装替它收紧权限。

## 读取中断、撤销与封存

R07、R09、R10、R21。变更为 `research/{access,reading,results,segments,sync_tasks,verification}.py`、
`tests/test_research_sync_recovery.py`、工作台手册、兼容表、`FILES.md` 和本记录。
初始四个复现全部失败。新增七项测试，检查封存变化和空流、过期跟踪、进程重开、
撤销竞争及重复收尾。在 512 KiB 分界处切开 UTF-8 字符，撤销后无新票据，重开仅补
3 字节，导出一致。已提交的片段不丢失。另一写者占锁时，到期已撤销的对象可能
缺少额外的 EXPIRED 记录，不能据此推断未发生中断。

Windows 用 `python -I -B -m pytest -q` 跑 `test_research_` 下列八组
`sync_recovery, segments, sync_tasks, reading, access, logbook, download, verification`，
104 通过。WSL 的 `/usr/bin/python3.12 -B -m pytest -q` 同组另加
`test_research_tensorboard.py` 及 `test_agent_{project_scope,live,operations}.py`，
160 通过、2 项 Windows 长路径条件跳过。Ruff、格式及严格 mypy 通过。

未作现场、分布式或实机长时训练鉴定。
用户操作、限制与回退见[兼容矩阵](../../26-version-coexistence.md)。

## 隔离候选 · 17d3e66

2026-12-19 UTC。最终代码为 `17d3e668a71a0878daaaf38d910db790915d79bc`。
`git diff --name-only f7cab0d 17d3e66` 列出 57 个文件，含上面的修复与测试。
提交后 `git status --porcelain=v1 --branch` 只有 `## main...origin/main [ahead 6]`。
从此提交的独立归档重新构建，dev2 wheel 的 SHA-256 为
`5db6ed09f4f4144390fd39b554a9cf8e9203759f761fe2a09d0138633d7ec40a`。
同一版本号的早期构建未包含全部修复，不能只比版本号。

| 复核 | 实际结果 |
|---|---|
| Windows 3.13.7 · `python -I -B -m pytest -q --tb=short --maxfail=8` | 1486 通过，100 跳过，118 子测试通过 |
| WSL Ubuntu 24.04 · 3.12.3 · 按首轮命令在 Linux 文件系统运行 | 1575 通过，3 项 Windows 条件跳过，129 子测试通过。另用隔离环境执行 Gate E/F，8 通过 |
| 两系统按上文执行 `tools/check-coexistence.py`，以新摘要替换候选输入 | dev1 到 dev2 和 dev2 到 dev1 均通过。原 Attempt、续传、MCP 消费与撤销和拒绝未来版本同前 |
| Windows 独立安装 · 新建空控制器 | 启动器 `--check`、`research capabilities --controller --json` 与 `research verify --json` 通过，Run、部署和预留均为 0 |
| Chromium 141 操作安装版 | 实际配对、8 个离线页面和窄屏诊断通过，正常退出 |

以上对应 R01、R04、R07、R09、R10、R13、R15、R16、R19–R21、R23 的本机范围。
未接触原控制器、共享机器或托管 CI。没有切换实际运行版。原 Runner 和引导摘要不变。

在 dev1 和本候选的独立源码归档上还复现了两项既有报告限制。合成实验补读 stdout
或补齐第二个 Run 的指标后，原 JSON 和 CSV 未改，旧报告派生事件却被
`REPORT_CHANGED` 拒绝。另一个 8192 字节检查点分段取回并完整核验后，旧版报告
文件行仍显示零字节。后续需在保留原报告核验的前提下支持历史状态并区分对象来源。

## 项目视图与预留 · dev3

2026-12-19 UTC。dev2 交付记录已推送并核对远端 main 为 `93e749b`。
本次代码为 `124c0f043d69360cc7915c98df1f7160223114a0`，提交后工作树只有
`## main...origin/main [ahead 1]`。用 `git diff --name-only 93e749b 124c0f0`
列出全部 26 个文件。涉及研究投影、只读 CLI、配对工作台、测试、[ADR-0041](../../adr/0041-project-registration.md)
及安装说明。未变更 SQLite 格式、预留计算、执行权限或远端协议。

| 需求 | 证据 |
|---|---|
| R02、R15、R19–R21 | `test_research_project_scope.py` 六项修复前均失败。修复后同名异根、相同内容、同根别名、清单变化、工作树对照、审计缺失、项目与 Run 交集、范围内分页、空根只读均通过 |
| R13、R15、R16、R19 | `test_research_reservation_view.py` 检查两项目共用节点、别名去重、旧队列来源隐藏、操作者不符、无效引用及 MCP 不透传。只展示原预算已计入的预留 |
| R09、R10、R15 | Chromium 141 配对工作台，三个登记共用同一快照。核对当前与历史卡片、文件计数、选项清除、跨页保持和窄屏。移除合成登记审计后停止显示该范围的文件，显式清除后才恢复全局。此场景禁止任何传输 |

Windows 3.13.7 和 WSL Ubuntu 24.04 的 Linux 文件系统分别运行以下专项。
Windows 78 通过、1 项 POSIX 条件跳过。Linux 用 `/usr/bin/python3.12 -B`
代替 `python -I -B`，79 通过。Windows 另跑第二组，63 通过、1 项 POSIX 条件跳过。

```sh
python -I -B -m pytest -q --tb=short tests/test_research_project_scope.py tests/test_research_reservation_view.py tests/test_agent_project_scope.py tests/test_research_sync_tasks.py tests/test_research_working.py tests/test_research_provenance.py tests/test_research_source_review.py tests/test_research_cli.py tests/test_research_queue_counts.py tests/test_research_onboarding.py tests/test_research_sync_recovery.py
python -I -B -m pytest -q --tb=short tests/test_capabilities.py tests/test_workbench_http.py tests/test_research_limits.py tests/test_research_download.py tests/test_local_installer.py
```

`ruff check .`、`ruff format --check .`、`mypy src`、`npm run build`、`npm test`
通过。初次格式检查指出新测试一处换行，整理后 517 个文件通过。类型检查覆盖
167 个源文件，前端校验覆盖 18 个本地资源。两轮真实 Chromium 操作均通过。
前一版的全量测试不计入此次专项。未调用托管 CI 或进行现场验证。

从 `124c0f0` 的 Git 归档按上文命令先构建 sdist 再生成 wheel。
`labmoor-0.1.0.dev3-py3-none-any.whl` 的本次 SHA-256 为
`5fc555ea0dd4f86597662073abbe9911e04edcbaf9cccd8344bac0c0de3e2e8d`。
Windows 与 WSL 均对 dev1 原包和此包执行 `tools/check-coexistence.py`，
两个方向均以 0 退出。R04、R07、R09、R10、R16、R23 的同一发送围栏、原 Attempt、
日志和大对象续传、跨版 MCP 共享额度、撤销和未来版本拒绝通过。未经 dev2 与 dev3
直接混用验证。Windows 另用 `tools/install-local.py --initialize` 在独立空目录安装，
启动器检查、能力查询、`research verify` 和 `research files --filter pending` 通过。
部署、预留和 Run 均为零。安装版 Chromium 141 配对、8 个离线页面和窄屏诊断通过。

人工队列项目筛选仍按名称。历史比较、模板与复用配置仍须人工核对输入来源。
原报告恢复限制尚存。同 UID 下不能用筛选隔离访问，开发控制器不能代替原控制器调度。
