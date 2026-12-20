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

## dev4 按可用容量调度

2026-12-19 UTC。代码提交 `33bdb39e3f98513648b63cd7bc54e65ff27ed896`，
`git diff --name-only e585ba9 33bdb39` 列出 38 个文件，含 [ADR-0042](../../adr/0042-resource-capacity.md)、
协议、工作台和共存说明。代码提交后 `git status --short --branch --untracked-files=all`
仅有 `## main...origin/main [ahead 1]`。本次范围是 P05 研究作业准入。

| 需求 | 证据 |
|---|---|
| R04、R07、R13、R14、R23 | `test_research_gpu_choices.py` 在一台合成节点上用三个独立声明各选一张卡，时限均为 1800 秒。首项模拟提交超时，另两项取得运行回执。终态仅释放对应卡，原卡仍受保护。另测同卡竞争、过期预览不能改投和未决调用去重。没有实际 GPU 计算 |
| R13、R19、R23 | `test_research_limits.py`、`test_research_budget.py`、`test_research_multicore.py` 复核跨别名、旧队列、CPU 与内存预留和存储额度。硬件观测 64 核、进程可见 4 核时，已有 3 核预留会使后续 2 核申请在发送前停止。收到原终态后可重新申请 |
| R05、R13、R20、R31 | WSL 非 root 用户以本地管道运行两份真实归档。`test_research_worker.py` 验证 3.1 预检拒绝四核，3.2 子进程成功退出，四项线程环境变量均为 4。未测负载吞吐、强制配额或真实远端 |
| R04、R08、R20、R21、R29 | 合成升级覆盖身份漂移、在途和歧义预留、确认后调查变化、握手失败后只补握手、原部署恢复、旧计划重审、单版本报告原字节和两版混合报告恢复 |
| R15、R16、R20 | Chromium 141 在合成控制端实际填入四核、查看确认、重开后查看预留，覆盖桌面和窄屏。MCP 可将四核草稿下调为三核，增加到五核被拒绝，原共享与撤销边界保留 |

**失败与修正**　改动前，三卡并行与四核申请分别因试点预算和输入校验失败。
加上亲和性用例时先纠正了测试对两次提交共用回执链的问题，继而复现预检只核对
单项核数造成的超配。发送前增加合计复核。两端首轮广泛专项各一项失败，
旧表单用例把 7 核列作非法。改测超过字段上界，同时验证 7 核声明有效、4 核节点
拒绝放置。浏览器首轮选择器匹配两块网格，改为只检查预留区后两轮通过。
首份 dev4 测试包在 dev4 到 dev1 的 3.1 详情读取失败。恢复旧读取器依赖的
预算字段，已取消的额度使用 null。不要部署中间包。

**最终专项**　Windows 3.13.7 使用 `python -I -B -m pytest -q --tb=short --maxfail=8`，
临时根在仓库外。Ubuntu 24.04 WSL 3.12.3 在 Linux 文件系统的独立源码副本使用
`/usr/bin/python3.12 -B -m pytest -q --maxfail=6 --tb=short`。两端均追加下列文件
作为参数。Windows 380 通过、19 跳过，Linux 397 通过、2 跳过，各有 29 个子测试
通过。跳过项有平台条件。本轮没有运行全量或托管 CI。

```text
tests/test_research_gpu_choices.py
tests/test_research_limits.py
tests/test_research_budget.py
tests/test_research_inputs.py
tests/test_capabilities.py
tests/test_research_cli.py
tests/test_research_reporting.py
tests/test_research_protocol.py
tests/test_research_verification.py
tests/test_agent_operations.py
tests/test_research_multicore.py
tests/test_research_control.py
tests/test_research_worker.py
tests/test_research_capacity.py
tests/test_research_drafts.py
tests/test_research_composition.py
tests/test_research_reservation_view.py
tests/test_research_backup.py
tests/test_research_monitor.py
tests/test_research_configuration.py
tests/test_research_reading.py
tests/test_research_usage.py
tests/test_research_recovery.py
tests/test_research_tensorboard.py
tests/test_research_views.py
tests/test_research_onboarding.py
tests/test_research_object_wire.py
tests/test_local_installer.py
tests/test_controller_compatibility.py
tests/test_agent_live.py
tests/test_agent_study.py
tests/test_workbench_http.py
tests/test_queue.py
```

`ruff check .`、`ruff format --check .`、`mypy src`、`npm run build`、`npm test`
通过。格式覆盖 519 个文件，类型检查覆盖 167 个源文件，界面校验覆盖 18 个资源。

**安装与共存**　从代码提交以 `git archive` 干净导出，按上文方式设置提交时间，
用 `python -I -B -X utf8 -m build --no-isolation` 从 sdist 生成 dev4 wheel。

| 文件 | SHA-256 |
|---|---|
| labmoor-0.1.0.dev4-py3-none-any.whl | `692cee924574eb2c441a4f86b35d0d9510f46cdde91de109f465539441ab48d4` |
| research-3.1，122037 B | `98aa2571ad5a9acc7db073c0e70048e92b193968f031f05d5cedbd4d8f346547` |
| research-3.2，122095 B | `528bf4659fd535300448768fc42a57aae10ec27924888f54fe6ba5cc351ded7e` |

Windows 通过 `tools/install-local.py --initialize` 在独立新目录安装，
`workbench.py --check`、`research capabilities --controller --json` 及
`research verify --json` 通过。部署、Run、预留均为零。实际 Chromium 141
配对、八个离线页面和 390 px 宽诊断页通过。关闭后启动器退出码为 0。

在 Windows 和 WSL 使用上文 dev1（`f7cab0d`）及本节 dev4 的 wheel 与摘要，
分别执行以下命令。两个系统均以 0 退出，两个方向各用独立临时控制根和真实安装包，
远端交互用合成响应。

```sh
python -I -B -X utf8 tools/check-coexistence.py --baseline "$old" --baseline-sha256 "$oldHash" --candidate "$next" --candidate-sha256 "$nextHash"
```

- R04、R07、R09、R10、R15、R20。3.1 作业在两版之间校对同一条未确认提交，
  只留一次发送记录。旧版可重开详情，日志在 512 KiB 处、对象在 32 MiB 处续读。
  两版均拒绝未来台账版本，文件内容不变。
- R13、R16、R20、R23。MCP 共享预算去重、只读范围与独立撤销通过。比对契约时
  仅将 CPU 字段的新上界还原为 2。另以 dev4 创建 3.2 的四核预留，dev1 尝试为
  另一项单核作业做规划时拒绝，台账逐字节未变，dev4 仍看到原预留。

这些结果限于上述路径。启用 dev4 要重审旧计划。存在 3.2 部署或多核记录后，
不要用旧应用接管。dev4 未和 dev2、dev3 直接配对测试。
没有接入生产台账、替换稳定安装、连接共享主机或发起真实任务。旧版历史报告
在补同步后可能无法重开的问题仍存。实际部署与新版本现场启用另行审查。

## dev5 同卡显存预算与可选时限

2026-12-20 UTC，P05 私有候选。源码为 `fcdfc51ac4818b0a4b3948fc0de8ad7b6fd25335`。
[ADR-0043](../../adr/0043-research-runtime.md) 仍为提案。
[操作说明](../../23-research-workbench.md#多核与多项单卡实验)和
[共存清单](../../26-version-coexistence.md#操作员切换清单)分别覆盖新任务和既有安装。

### 变更与验证范围

`git diff --name-only 984ff46 fcdfc51` 给出完整的 62 个文件。分组如下。

- `FILES.md`、`README.md`、`pyproject.toml`、`examples/research/gpu.toml.example`，
  文档 03、04、23、24、26，ADR 索引和 0043。
- `src/labmoor` 的包版本、能力、安装检查、`scheduling/planner.py` 及
  `agent/{operations,prepare,study}.py`。
- `research` 下的 actions、admission、commands、control、deployment、evidence、
  limits、monitor、planning、protocol、records、supervision、views 和 workspace，
  另有 `frozen32` 中原 admission、evidence、protocol、supervision 四份源文本。
- 工作台的 agent、app、common、compare、compose、dashboard、dialogs、experiments、
  templates，界面类型、浏览器脚本、安装包互测工具及下表对应的测试与夹具。
  另含 `test_research_inputs.py`、`test_research_composition.py` 和 `installed_peer.py`。
- 后续证据提交只更新本页、`docs/status.md` 与 `docs/26-version-coexistence.md`。

| 需求 | 用例与实际观察 |
|---|---|
| R13、R14 | `test_research_gpu_choices.py`、`test_research_runtime.py`。24 GiB 卡已用 20 GiB，申请 4096 MiB，在 0%、5%、6%、80% 均可放置。无可共用预留时 81% 和 100% 等待。利用率未知、物理身份冲突、分区不符或显存不足不会放行 |
| R13、R23、R24 | 两个项目在同一物理卡上分别申请 8192、12288 MiB。第二项在 100% 通过预检、批准提交并取得启动回执。原有 4096 MiB 外部占用保留。多申请 1 MiB 会等待，已分配部分不重复扣减。先结束第一项只释放其预算。预检和创建进程两次观测取小值 |
| R04、R07、R14、R23 | `test_research_runtime.py`、`test_research_control.py`。发送未确认、状态未知、失联或取消待确认均保留整卡。相同命令阻止重复提交，不同命令因预留变化需重审。原任务在确认前结束后不能沿用共用条件。预检余量下降时未发出第二次提交 |
| R05、R06、R20、R28 | `test_research_protocol.py`、`test_research_worker.py` 和 `test_research_actions.py`。本机非 root Linux 通过管道启动真实 CPU 子进程，时限分别为 0、86400 秒，重连及回执重放通过。零时限和正时限独立取消，1 秒时限触发终止请求。两天跨度只用模拟时钟，没有运行两天。拒绝零时限的伪造截止事件 |
| R13、R16、R20 | `test_capabilities.py`、`test_agent_operations.py`、`test_agent_study.py`。能力输出区分 80% 和 100%、可选时限和旧版字段上界。MCP 不得将有限预算改成无限，受托 CPU 试验保留独立限制 |
| R04、R21、R23 | `test_research_multicore.py`。模拟 3.1 直接升级和 3.1 经 3.2 升级，非闲置时拒绝，握手失败不改变关联，重试仅补握手，旧记录可按原部署核对和生成混合版本报告 |
| R15、R20 | `tests/browser_fixture.py` 和 `tools/workbench-browser.mjs`。Chromium 141 中实测空闲栏为 18432 MiB，已预留 8192 MiB，可再申请 12288 MiB。12289 MiB 等待，12288 MiB 可进入确认，核对共用上限、时限、指定卡等待与窄屏显示 |

### 构建与安装

Windows Python 3.13.7。两次从 `git archive --format=tar fcdfc51` 的独立解包目录，
设置 `SOURCE_DATE_EPOCH` 为提交的 `%ct`，执行
`python -I -B -X utf8 -m build --no-isolation`。两次均从 sdist 构建 wheel，
wheel 逐字节一致。表中摘要为 SHA-256。

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| labmoor-0.1.0.dev5-py3-none-any.whl | 574468 | `d9f43516fc98d0b235b8e54d0ac3eb9451af17e11f4a351324a030fecc08fe09` |
| research-3.1 | 122037 | `98aa2571ad5a9acc7db073c0e70048e92b193968f031f05d5cedbd4d8f346547` |
| research-3.2 | 122095 | `528bf4659fd535300448768fc42a57aae10ec27924888f54fe6ba5cc351ded7e` |
| research-3.3 | 123737 | `1e5b2924cc9cbe518a9c86bc1b2295fbd481d762bae535aa6499593da8a146cf` |

Windows 在独立新目录执行 `tools/install-local.py --initialize` 并核对上述摘要。
`workbench.py --check`、`research capabilities --controller --json`、
`research verify --json` 通过。候选根部署、Run、开放计划、预留和核验问题均为零。
Chromium 141.0.7390.37 实际启动安装版、配对、打开 8 个离线页面和窄屏诊断，启动器正常退出。

另在一次性控制根以安装版导入本地测试夹具 `Local`、`configure`、`observe`，
用合成应答验证同一 UUID 下 4 项各 5120 MiB，利用率依次为 80%、100%、100%、100%。
耗尽 20480 MiB 预算后，第五项申请 1 MiB 仍等待。按第 2、4、1、3 项顺序结束，
每步均通过离线核验且只释放 5120 MiB。独立解释器从三份实际归档加载准入函数，
用合成显卡 CSV 核对旧版计算客户端检查、3.3 显存边界、MIG、利用率未知和 100% 共用。
以安装版独立进程运行 `research plan --file ... --json`，使用同类临时夹具和 TOML。
省略 `seconds` 时为 0，填写 86400 时保留原值。80% 可选、81% 等待、100% 同卡共用、
超出 1 MiB、UUID 脱敏与台账离线核验均符合预期。

### 跨版本实装验证

以 dev5 为候选，Windows 与 WSL 各执行两次下列命令，分别以 dev1 和 dev4
作为基线。两种系统上每组都在新目录安装两个实际 wheel，分别从两个
版本开始操作。两版共享同一个临时控制器，远端为合成应答。

```sh
python -I -B -X utf8 tools/check-coexistence.py --baseline "$old" --baseline-sha256 "$oldHash" --candidate "$next" --candidate-sha256 "$nextHash"
```

| 基线 | wheel SHA-256 | 双向接管及旧写者拒绝结果 |
|---|---|---|
| dev1 | `9dca9157c2a0208a2a047db4b25a8b26f7e06eae3acff1e3039021a52f997330` | 3.1 通过。遇 3.2 四核、3.3 不限时预留均拒绝新规划 |
| dev4 | `692cee924574eb2c441a4f86b35d0d9510f46cdde91de109f465539441ab48d4` | 3.2 四核通过。遇 3.3 不限时预留拒绝新规划 |

R04、R07、R09、R10、R16、R20、R21、R23。四组验证均通过。未确认提交仅一次
发送，核对同一 Attempt。512 KiB 日志与 32 MiB 对象边界续读、MCP 只读范围、
计数和撤销均通过。仅在比较 MCP 类型时归一已知的 CPU 与时限范围差异。
各版均拒绝未来台账版本。旧写者拒绝新预留时台账逐字节未变，dev5 仍看到原预留。
未与 dev2、dev3 做直接配对。没有自动迁移，切换前仍应核对所有记录和实际权限。

### 本地回归和证据边界

在代码提交上运行 `ruff check .`、`ruff format --check .`（521 个文件）、
`mypy src`（167 个源文件）、`npm run build`（TypeScript、18 个资源和模块图）
及 `npm test`，均通过。Chromium 141.0.7390.37 覆盖新建、确认、等待、共享、
窄屏、恢复及撤销路径。开发中首次验证预留不足时，测试数据也不满足实测空闲量，
正确返回 `VRAM_LOW`。将实测空闲提高到 18432 MiB 后独立验证 `VRAM_RESERVED`。
并发测试将相同命令和不同命令分开，分别验证 `RECONCILE_FIRST` 和 `REVIEW_REQUIRED`。

Windows 和 Linux 测试均禁用外部 pytest 插件自动加载和字节码写入。
Linux 历史清理夹具把系统解释器绝对路径纳入合成身份摘要，而独立 CLI 子进程
需要可导入该版包的 `-I` 环境。首轮用系统解释器直接跑时有 4 个快照子进程
找不到包。虚拟环境用含 `..` 的解释器路径又造成早期命令绑定不一致。改成绝对路径后
通过。最终整体验证首次全用虚拟环境，触发 8 项历史清理夹具身份不符后停止。
在系统解释器单独重跑该文件 10 项通过。按下列两组运行覆盖全部 Linux 文件，
不改历史夹具、非 root 账号或系统环境。

```sh
# Windows, isolated dev interpreter
python -I -B -X utf8 -m pytest -q --maxfail=8 --tb=short
# WSL Ubuntu 24.04, Python 3.12.3, pytest on the local test path
/usr/bin/python3.12 -B -X utf8 -m pytest -q --maxfail=8 --tb=short --ignore=tests/test_gate_e.py --ignore=tests/test_gate_f.py --ignore=tests/test_snapshot_linux.py
# Absolute venv interpreter with only the exported src and test dependencies added via .pth
"$testPython" -I -B -X utf8 -m pytest -q --maxfail=8 --tb=short tests/test_gate_e.py tests/test_gate_f.py tests/test_snapshot_linux.py
```

| 环境 | 通过 | 跳过 | 另计通过的子测试 | 耗时 |
|---|---:|---:|---:|---:|
| Windows 3.13.7，全量 | 1568 | 105 | 118 | 787.04 秒 |
| WSL 3.12.3，系统解释器组 | 1654 | 3 | 129 | 709.19 秒 |
| WSL 3.12.3，独立子进程组 | 16 | 0 | 0 | 106.64 秒 |

三次最终命令均退出 0。每个平台覆盖 1673 项，Linux 两组合计 1670 通过、
3 项 Windows 专用测试跳过。Windows 的跳过项为平台或夹具条件限制。
核对 `FILES.md` 与 `git ls-files` 的 572 个路径一致，本轮变更的 Markdown
文件中 264 个相对链接和锚点可解析。`git diff --check` 通过。代码提交后、
证据更新前，`git status --short --branch --untracked-files=all` 仅显示
`## main...origin/main [ahead 1]`，远端仍为 `984ff46`。

**限制与后续**　未运行托管 CI，未连接计算主机、修改现有安装或其他研究项目，
没有真实 GPU 作业、训练数据传输或生产部署。合成 GPU 不能证明显存峰值、碎片、
外部进程竞争和现场驱动行为。预算依赖声明，启动前无法排除 OOM。利用率门槛只
用于新任务。既有时限仍按原批准值执行。实际切换须另行核实授权和维护窗口，
在无在途预留的目标节点单独安装 3.3，再重新观测和预览。真实同卡共用、
长时训练和恢复须另行验证。旧报告补同步后的重开问题不在本次变更范围。
