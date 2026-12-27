# 本机候选开发记录

## 2026-12-26 UTC · 启动

- 起点 `75906a4bb70c1890587175f4bedede3d4e05677e`。开始时
  `git status --short --branch` 仅 `## main...origin/main`，单一工作树。
  `git fetch --no-prune --no-prune-tags origin` 成功，左右差异 0/0。
  本轮使用本地分支 `candidate/p08-local`。GitHub 连接器与仓库 REST 元数据均返回
  public，后者 private=false。维护者仅授权私有候选推送/发行，故不推送、不发远端
  标签、不改变可见性、不触发托管工作流。保留本机提交、构建、核验和安装。
- 本轮单次授权覆盖 P05–P09 本机实现、并行、合成测试、提交与候选发行，
  替代旧逐阶段停等。保留 AGENTS.md、维护者验收权与现场隔离。
  真实服务器操作及生产修改均为 0。不检查私有实验。机器上存在多套目录，
  不能从源码或目录名判断哪一套正在使用。原控制根、启动器及全局配置均不接管。
- 已有 dev6、v1 账本、research-3.1 至 3.4、工作台、2/22/5 种工具、
  存储/计算预留、核销、分段同步与当前数据的报告。优先填补常驻权威、
  审批消费、任务持久性与恢复、安装后多客户端闭环。其次补历史报告复算、
  比较、同步和备份。真实 GPU、主机恢复与站点核验暂缓。
- 基线 Windows Python 3.13.7，pytest 9.2.0。执行
  `python -m pytest -q tests/test_{capabilities,controller_compatibility,research_storage_breakdown,research_plan_replay,research_backup_settlement,workbench_http,agent_stdio,research_reporting}.py --tb=short`
  （花括号代表八个展开文件）。131 passed，47.90s，退出 0。
  Runner SHA-256 按 3.1–3.4 顺序为
  `98aa2571ad5a9acc7db073c0e70048e92b193968f031f05d5cedbd4d8f346547`、
  `528bf4659fd535300448768fc42a57aae10ec27924888f54fe6ba5cc351ded7e`、
  `1e5b2924cc9cbe518a9c86bc1b2295fbd481d762bae535aa6499593da8a146cf`、
  `405fe7cd8fe79c846361fc0926c6fd5393b44a0c73846ed5dfdebf0defa986fc`。

| 负责人 | 同工作树的独立范围 | 状态 |
|---|---|---|
| 集成 | [契约](../../adr/0055-local-controller.md)、控制服务、CLI、数据库、构建和验证 | 开发 |
| workbench | 工作台静态模块、类型和浏览器测试 | 开发 |
| agentclient | 受托 MCP 适配器和多进程验证 | 开发 |
| science | 有界 CPU 训练、比较和确定性测试 | 开发 |

仅集成人操作 Git 索引。合成测试按进程隔离根。旧版协议和既有资格记录独立。

## 01 · 本机队列与实验

从 `64a09ae` 开始，集成、science 完成 schema 8001、操作事务、审批、跨项目
队列容量、项目范围、事件与合成分类器。固定内置源码按字节入库。任务在本机线程
完成，未开放用户程序。Windows 实验用 3 个种子、2 档学习率、40 轮，六项在进程内
完成需 3.081 秒，WSL 非 root 需 2.307 秒。重开结果一致，仅用于验证流程。
R01、R04、R06、R13–R17、R20、R21、R23、R28–R30 的本机子集见
`test_controller_decisions.py`、`test_controller_training.py`、`test_controller_analysis.py`。
与 `test_agent_controller_service.py` 合跑 Windows 67 passed，6.16s，退出 0。
其中两项依赖下一笔服务适配。WSL 单独测试训练与比较 38 passed。尚未安装。
并行中的 GUI、CLI、MCP 和旧报告修复单独集成。分支未推送，origin/main 仍为起点。

## 02 · 多客户端闭环

从 `e3b757f` 开始，集成 CLI 生命周期、回环 API、工作台、受托 stdio 和新旧工具
`--legacy` 兼容开关。R01、R04、R06、R07、R15–R17、R20、R21、R23、R28–R30。
首次后台启动因最小环境缺少 Windows 主目录而失败，现限制为该试用根。实测 venv
启动器 PID 可与服务不同，改用每次启动的随机标识和认证回包。首次停止即使已落盘停机
也可能被同时打开的发现文件阻塞，改为核对代次、SQLite 和写锁。两个测试工具的
同名参数/函数冲突已修复。Windows `test_controller*.py`、`test_agent_controller*.py`、
工作台 http/ports/reopen、核销备份和计划重放合跑 215 passed，46.55s，退出 0。
真实子进程在第一个检查点提交后自行异常退出，重启保留中断任务且只领取下一项。

开发树 Chromium 141，`npm run build`、`npm test` 和
`node tools/controller-browser.mjs --source` 均退出 0。3 次配对，16 项中 15 成功、
1 取消。含 390px、丢失入队响应、恢复、旧标签失效、JSON/CSV 及停机。
Windows 四个独立 MCP 进程，2 个项目，4 项实跑，32 个可见事件，竞争与独立撤销。
Codex 0.177.4 默认发现失败，显式 `--legacy` 后原 2/22/5 工具和新 9 工具各自通过。
无模型调用。开发版测试与下一次安装验证分开。检验命令见
[客户端指南](../../28-controller-mcp.md)。仍在本地候选分支，远端未改动。

## 03 · 候选安装与构建

从 `b3fed86` 开始，`--local-cpu` 强制新建或核对同模式的短标识。
`python -m pytest -q tests/test_local_installer.py` 在 Windows 12 passed，
1 项 POSIX 符号链接条件跳过，退出 0。支持独立应用、启动器摘要、服务构建
核对及只读检查。构建由 `tools/build-candidate.py` 对指定本机提交执行，
给出 SHA-256、RECORD、包内源码、依赖与敏感项检查。后续按安装版实测记录级别。
候选分支未发布，main 和 origin/main 仍为 `75906a4`。

## 04 · 历史报告

从 `0c56dd8` 开始，[补同步复核](../P06/historical-report.md)已用实际 dev6 源码
复现及重开三种报告。R04、R09、R10、R15、R19–R21，Windows 86 通过、1 跳过，
WSL 85 通过、2 跳过。无授权扩展、远端操作或终态变化。当前控制器与历史快照
分开核验。保留 4096 条相关审计和 2048 次候选状态核对上限。尚未切换安装。

### 打包检查

`0c56dd8` 构建未发行。源码包扫描识别到 `test_snapshot.py` 的纯合成单行
私钥头夹具，没有密钥内容。保留原拒绝测试和发行扫描，夹具拆分字面量，
运行时输入不变。Windows `pytest -q tests/test_snapshot.py -k unicode_and_secret`
1 passed、16 deselected，退出 0。自 `0d87010` 继续本机构建。

## 05 · 回环传输

`55f5638` 后并入合成[检查点故障注入](local-transfer.md)。非 root WSL，
临时 Paramiko 端点固定 127.0.0.1，系统 OpenSSH 客户端严格验钥。
覆盖 32 MiB 边界、截断、最后一字节暂扣、相同长度来源变化、断连隔离。
相邻测试 52 通过。没有额外运行时依赖、现场访问或公共推送。

## 06 · 同名项目与可比性

从 `39173ed` 集成 [ADR-0058](../../adr/0058-registration-comparison.md)。
[核对项目登记](../P06/registration-comparison.md)和[历史报告 v3](../P06/registration-report.md)
覆盖 R04、R09、R10、R15、R19–R21。Windows 联合 139 通过，单独复核旧版报告
Windows 100 通过 1 跳过、WSL 99 通过 2 跳过。统计互有交集。Chromium 两轮，
包括窄屏。没有增加受托权限。保存的 v1/v2 仍显示当年的差值，重新比较才会核对
登记证据。没有触及现场、托管 CI 或旧安装。下一提交引入 dev8 本地控制器新根。

## 07 · 本机发行与跨秒夹具

[dev7 本机包与实测](../P09/dev7.md)对应 `55f5638`。在 `f1288f7` 后重现检查
凭证跨秒失败，修正测试夹具生成次序，保留全部运行时代码与严格审计判据。
两端 `pytest -q tests/test_research_requalification.py` 分别 12 通过。
第二次 fetch 后 `origin/main` 保持 `75906a4`，HEAD 左右差 8/0，GitHub 再次显示
public。无推送、远端标签、可见性变更和托管运行。新根维护与报告仍在并行开发。

## 08 · dev8 的恢复、续算与报告核心

从 `1cf2cf7` 并入 [0059](../../adr/0059-offline-maintenance.md)，支持
[新根恢复](../../30-controller-backup.md)和[历史报告](../../31-controller-reports.md)。
控制器 schema 8002，SSH 研究台账、协议与旧归档保持不变。Windows 3.13.7
`pytest -q -p no:cacheprovider --tb=short` 运行 test_controller*、test_agent_controller*
及 test_local_installer，246 通过、2 个 Unix 条件跳过，46.67 s。非 root WSL
3.12.3 使用临时源码副本运行前两组，235 通过，34.89 s。两者退出 0。控制器
17 个 Python 模块通过严格 mypy，Ruff 通过。此批未包括诊断包与新版前端。

S2、S3、S6。先在 4 类损伤样例稳定复现，修复后会发现共享记录丢失、模式被改、
旧实例冒充在线和请求操作不符。对完整、失败、取消及中断的第 3 轮继续到第 8 轮，
检查实际更新函数仅收到第 4–8 轮，所有指标、权重与直接训练一致。旧审批在恢复后失效。
`tools/check-controller-upgrade.py --dev7-wheel <已核对包>` 真实安装到开发树的升级
复验退出 0。16 × 200 轮共 3200 个验证点在两端均通过保存、导出、重启与重新导出。
首次新根备份可能建立空协作锁。仅有本地合成、离线和回环证据。

## 09 · dev8 UI、诊断、安装资料与协作验证

`b8d10d2` 之后整合[浏览器操作](controller-browser.md)、
[三 MCP 与 GUI 协作](mixed-clients.md)及[千项规模测量](controller-scale.md)。
覆盖 S1–S4、S6、S7。最终开发树的 20 条计划页在一个读快照只读取一次内置程序。
新决定与下一页重新取证。配对测量 Windows 22.107 → 2.152 ms，
WSL 3.184 → 0.881 ms。此前完整规模结果与专项复测分开。
新增操作员主动生成的汇总诊断。浏览器提供预览与下载，CLI 可运行
`controller --home ROOT diagnostics`。完整校验仍使用 doctor。

Windows 执行 Ruff 全树检查及格式检查（623 文件），`mypy src`（196 模块），
`npm run build`（22 资产）均退出 0。pytest 的 controller_continuation、
controller_diagnostics、controller_lifecycle、candidate_package、controller_backup
五文件 71 通过、1 个 Unix 条件跳过。归档指南和内部校验和按提交时间打包。
当前工作树构建 SHA-256 为
`55d0b986c53eb59a2503c8b700fe0297c3270f0e8877280fb20d3322ffeac8b8`。
准备按本提交从 Git 独立导出、构建、安装、执行双系统回归。不推送公开仓库。

## 10 · dev9 首批研究模式修复

以 dev8 打包提交 `cbab8b8` 为基线。对应 [0060](../../adr/0060-storage-numbers.md)，
修复超大检查点索引导致 MCP 整页不可用、浏览器定位舍入和 32 MiB + 1 B 进度误读。
[CLI、MCP 与 390/1440 像素浏览器实测](../P06/storage-numbers.md)记录复现与回归，
118 项通过，102.57 s。授权、精确准入和 16 GiB 传输上限不变。
旧 Runner 和生产状态不受影响。安装版复验另记。

## 11 · dev8 发行核验完成

[cbab8b8 离线包及双系统证据](../P09/dev8.md)已齐。
Windows 2168 通过，WSL 两组共 2273 通过，未计另列的子测试。
实装复验覆盖浏览器、三客户端并发、CLI、离线升级与历史 research-3.4。
安装版、合成截图和完整压缩包保存在各自独立目录。12:17 UTC 再次只读同步，
origin/main 为 `75906a4`，本地在其上 12 提交，远端仍公开。继续在
`candidate/p08-local` 集成 dev9 的调度、进程隔离和跨版验证。

## 12 · dev9 独立进程和逐项调度

[0061](../../adr/0061-local-executor.md) 与 [0062](../../adr/0062-controller-scheduling.md)
覆盖 G1/G5 和 S2–S4、S6。任务按轮收取指标和检查点，控制器仍是唯一写者。
[真实直接子进程与故障验证](local-executor.md)在两系统通过，不能确认退出时
保留中断状态。排程审计不改动审批参数。测试发现最后一次调整若仍允许暂缓，
会无法释放，已限制并在[浏览器和 CLI](scheduling-browser.md)验证完整的 128 次。
每第 8 次领取优先最早合格任务，包括原先第一项在领取前检查未通过的情况。
旧根离线导出至[新暂停根](../../30-controller-backup.md)。历史原始字节不回写。

Windows 开发树 pytest 的 controller_scheduling 和 controller_decisions 两文件
63 通过，7.72 s。首次新增断言误将 UTC 尾缀限定为 Z，按原协议更正为 +00:00。
WSL 非 root 在相同两文件上加入 diagnostics、backup、lifecycle 和 upgrade_history，
109 通过，33.39 s。最后在 Windows 重跑 scheduling、manifest 和 candidate_package
共 53 通过，5.80 s。Ruff 全树检查和格式核验 637 文件，mypy src 198 模块，
npm run build 22 项均通过。固定执行程序未变。下一步从本提交单独导出和安装，
核对前两代、CLI 与多客户端、浏览器、精确存储、发行工件和全量测试。

## 13 · dev9 已交付，dev10 首批研究修复

本机分支 `candidate/p08-local`，从 `95705cc` 经 `6e17dc9` 发行
[dev9](../P09/dev9.md)。已复验两个系统、干净安装、早期版本、CLI、GUI 和 MCP。
Windows 2307 项、非 root WSL 2412 项通过。旧式研究模式发现两个不同问题。

- `69a3083` 修正已有区间下载阻止分析文本显式补齐的情况。双副本独立验证，
  保留原授权，未重复计量。[实测与局限](../P06/dual-copy.md)。
  该修复在 dev9 打包之后，只进入后续版本。
- `3f4196c` 修正开发工具对大字节数合同的假定。[两代共存复验](../P06/coexistence-numbers.md)
  回测实际 dev6、dev8、dev9，未修改发行包。
- 12:49 UTC 复核公开 origin/main 仍为 `75906a4`。所有提交留在本机。
  下一轮分工仍在同分支且文件互斥。science 负责配对统计和升级脚本，workbench
  负责历史报告操作，agentclient 负责上面两项研究修复。集成负责单计划委托、
  CLI、MCP、同根并发、安装与回归。只有集成人使用索引。

## 14 · dev10 单计划委托和历史配对

在 `bb4925c` 之后整合 [0063](../../adr/0063-paired-report.md) 的
[配对数值](paired.md)与[工作台交互](paired-browser.md)，并实施
[0064](../../adr/0064-approved-plan-grant.md)。8004 仅用于新的合成根。
已在 Windows 和非 root WSL 实测三个旧版的安装包到本版源码的恢复。
开发版构建 `c18109d335faf81dc006ac71f953eae6d08543632cabf473ffa05273d41115a2`。

- Windows `tests/test_controller_permits.py` 12 项。含双审批、并发、时间回拨、
  重新批准、撤销、重放、错配、恢复与移除凭据。Windows 最后重跑权限、配对、
  升级、真实签名与 stdio、HTTP 等 8 文件 113 项通过。非 root WSL 权限、Agent、
  诊断、备份、调度和升级 7 文件 119 通过（早于新增的同根签名交叉重放用例）。
- Windows `node tools/check-controller-mixed.mjs --source --expiry`，GUI、CLI
  及 4 个真实 MCP 进程，4 项成功、344 条进度。第一次新增用例只跑 3 轮，
  110 ms 的客户端采样未观察到中间轮次而失败。保留原进度断言，将新增算例延长
  到 72 轮后通过。另以 --require-wheel --dev9 核对上版三进程旧流程。
- `tools/check-controller-mcp.py --codex <本机可执行文件>` 在 Windows 开发版
  使用隔离 Codex 0.177.4 的两个独立配置。execute 9 个工具，submit 8 个，
  原 4 项和另批 1 项均实际完成。没有模型请求。
- Ruff 检查和格式 650 文件，严格 mypy 200 模块，npm run build 23 项，39 份文档
  的 376 个本地链接通过。12:57 UTC 只读同步确认 origin/main 未前进。
  继续对冻结提交做隔离安装和实际客户端验证。真实网络与生产环境保持停用。

## 15 · dev10 离线发行与下一轮交接

- `candidate/p08-local`，`bb4925c..5865865` 的冻结提交完成[安装、升级与跨平台回归](../P09/dev10.md)。
  全部路径、摘要、命令及产品场景在该页。13:17 UTC 复核 public，origin/main
  仍为 `75906a4`，保持仅本机。无真实远端或生产变更。
- 交付空试用根 STOPPED，`dist/preview-5865865` 六张合成截图。
  两端安装与升级均独立，重跑了 dev8、dev9 恢复界面、WSL 三个旧版和四方并发。
  此时另有 dev11 工作树改动，未进入上述包。
- 临时副本 `.venv/p08-pair-dev-5er1nvlz`（约 2.2 MB）的自选清理遭平台
  自动审批拒绝，保留不绕过。无生产文件操作。下一步验证本机断点导入、
  跨格式行级来源、限额、备份、工作台以及旧四版恢复。

## 16 · dev11 本机数值资料

在 `candidate/p08-local` 的 `1083a2f` 后，按 [0065](../../adr/0065-local-measurements.md)
加入 8005 的接收、独立核验、分组与行级证据。此前的四种根只离线处理，不自动迁移。
操作员显式选择数值文件。MCP 无新增权限。备份包含原件与已收前缀，触及 128 项或
8 MiB 应用上限后拒绝继续新建。取消保留证据，也仍占一个名额。没有原位回收。
另有 808 B、19 行的合成样例，包内文档说明复核方法。作者分工如下。

- science 单独实现[解析](series-codec.md)及[实际升级验证](series-upgrade.md)，
  agentclient 负责[命令行和原件导出](series-cli.md)，workbench 负责
  [指标浏览器页面](series-browser.md)。集成负责 ADR、账本、签名服务路由、
  后台调度、停机恢复、产品回归与包。均用新建合成数据，无现场、生产或外部发布动作。
- [核心专项](../../../tests/test_controller_series.py)涵盖读取原始字节、完整重放、
  同版本竞争、许可拒绝、128 项与 8 MiB 预留、晚到错误、真实事务回滚、
  后台写入失败后重启、完整备份与 13 种记录损坏。延迟核验时独立的合成计算仍可完成。
  初跑 Windows 和 WSL 各 171 通过、1 失败。原断言比较字典字符串，重放的键序
  与初次响应不同。改为规范编码逐字节比较，保留单次版本及事件计数断言。
- Windows `python -I -B -X utf8 -m pytest -q --tb=short -p no:cacheprovider`
  执行 candidate_package、controller_decisions、series 三文件、backup 和
  upgrade_history，243 通过、1 项 Unix 权限跳过。非 root WSL 相同控制器六文件
  241 通过。Windows Ruff 与格式 665 文件、严格 mypy 205 模块和
  `npm run build` 24 个资源通过。初次试跑误指不存在的 worker 测试文件，
  无测试运行。实际并发、调度和故障场景已按上述文件执行。
- Windows 固定开发副本 `b106142e` 执行 `node tools/controller-browser.mjs --source`、
  加 `--restore-dev10` 和 `node tools/check-controller-mixed.mjs --source` 通过。
  16 项 55 轮、200 轮独立续算，CLI 和 4 个进程共享审批、4 项 344 条进度。
  本次未加 --expiry，正式安装使用真实过期。分项测试构建与冻结提交分开列示。
  13:28 UTC 同步 origin/main 无前进。接下来对提交本身做双系统、安装、旧版与 GUI 回归。

## 17 · dev11 发行及别名预留

- `candidate/p08-local` 的 `1083a2f..fe8d803` 完成[双端离线安装](../P09/dev11.md)。
  试用根交付前为空、已停止。可从用户选择的文件核对数值并导出。
  `e0e3dae` 另交付[满额实测工具与结果](series-scale.md)。当时已有其他资格测试并发。
- `c97f12a` 修复完全阻塞的预览中同机入口漏算预留，见[12 项复现](../P06/stale-holds.md)。
  当系统样本新鲜而调查过期，两个已核对入口仍可能指向同一启动身份。用历史证据
  保守扣减，不赋予授权。旧混合计划保持原始字节。后续处理其过期备选的显示。
- 13:49 UTC `origin/main` 为 `75906a4`，领先 22、落后 0。GitHub 仍为
  public，未推送。下一步仅限独立控制根的桌面维护、同结构兼容、停机复核与安装测试。

## 18 · dev12 维护窗口与混合预览

- `candidate/p08-local` 从 `8d53a54` 起。agentclient 的混合计划修正合入
  [3f2e94d](../P06/stale-holds.md)。过期备选的 CPU 和内存不再显示未核实余量。
  Windows、非 root WSL 各 47 项通过，Chromium 两种宽度核对。未改审批字节。
- 主集成负责[维护契约](../../adr/0066-local-maintenance-center.md)、受控启动、
  同实例与模式核对、停机导出、安装绑定与版本。workbench 完成[桌面窗口](maintenance-desktop.md)，
  science 完成[同结构切换](same-schema.md)。各自使用分离目录，文件归属不重叠。
  启动、备份与授权的开发副本在 Windows 通过 76 项、跳过 1 项，WSL 通过 77 项。
  另一份含绑定与界面的开发副本在 Windows 通过 55 项、跳过 1 项，WSL 通过 51 项、
  跳过 5 项。窗口调整后重跑 Windows Tk 真实控件、Ruff、mypy 和前端构建通过。
  这些结果与发行核验分开。无头 WSL 不具备 Tk，保留可用的命令行入口。
- 13:58 UTC `origin/main` 仍为 `75906a4`，公开，未推送。下一步冻结 dev12，
  用实际安装核验入口、旧版切换和恢复。保持合成目标，不接触实验室或现用根。

## 19 · dev12 实装资格与后继

- `candidate/p08-local` 的 `3f2e94d..6ce856d` 已[本机发行](../P09/dev12.md)。
  冻结副本的 Windows、非 root WSL、独立安装、五条升级和原研究共存均通过。
  WSL 可用 CLI，缺少 Tk。Windows 另用离屏新安装驱动五张维护预览。
  14:23 UTC `origin/main` 仍为 `75906a4`，领先 25、落后 0，public，未推送。
- 下一版独立进行 8006 的单报告限时授权。主集成负责结构、授权、分页、恢复和发行，
  science 负责封存数值，agentclient 负责 MCP，workbench 负责 GUI 和浏览器。
  当前均在同一分支按独占文件开发，发行版测试只用冻结目录。后续须核对事务回滚、
  授权事件和分页边界，验证 dev11、dev12 到新根的迁移。

## 20 · dev13 单份报告与授权故障

- `candidate/p08-local` 自 `6ce856d` 开发，`3442cbc` 为 dev12 交付记录。
  按 [0067](../../adr/0067-frozen-report-access.md) 新增 8006。主集成完成签发、
  单报告可见性、凭据回滚、授权分页、审计和迁移。分工及测试见
  [数值口径](report-share-values.md)、[MCP](report-share-mcp.md)与
  [浏览器](report-share-ui.md)。原四种权限不增加报告权限。不更改 Runner。
- science 交叉审查发现凭据提前落盘、授权事件戳漏验和异常游标遗漏。主集成用
  `tests/test_controller_report_grants.py` 复现 10 项失败，修正后重跑均通过。
  另复现同名文件被截断时的误清理，按实际写入长度与内容复核。提交已生效但丢确认
  时保留原凭据，复用同一请求。测试 512 份真实合成权限，全量响应超限时提示分页。
- 初次双端故障测试中，WSL 的五项模拟同时阻止了回滚时的目录同步，返回
  GRANT_ROLLBACK_UNCONFIRMED。保留该拒绝，拆分单次故障和持续同步失败。
  同一产品摘要 `eb031f628f4b17b88c081743c720fd912432c80dee659dd7eaf96aa51d2ae1da`
  的九个定向文件在 Windows 通过 175 项、跳过一项 Unix 检查，WSL 通过 176 项。
  覆盖报告授权、单计划、诊断、备份、升级历史、三组 Agent 与封存数值。
  先期还从真实 dev12 安装恢复到 dev13 开发副本，49,152 字节前缀经过两次恢复后
  续传并与原文件一致。下一步对冻结提交做安装、GUI、Codex、旧版与全量检查。

## 21 · dev13 冻结与本机交付

- `3442cbc..2d16e67`。在 `candidate/p08-local` 由主集成冻结，三个子任务已交回。
  15:00 UTC 同步 origin/main 为 `75906a4`，27/0。GitHub 仍为 public，
  未发布或推送。安装、摘要、命令和限制详见[dev13](../P09/dev13.md)。
- Windows 2717 通过、108 跳过，WSL 主组 2801 通过、8 跳过，另 16 项隔离通过。
  Windows 安装实测 22 份授权及双端各两客户端读取单份报告、旧版迁移，
  浏览器并发撤销。真实实验室访问和生产改动 0。下一批处理两份指标资料的
  对齐、差值证据和同一 8006 根的停机切换。试用根交付前 STOPPED，不复用作测试。

## 22 · dev14 同步号比较

- 从 `2d16e67` 到 `ed78397` 的交付记录后继续在 `candidate/p08-local` 开发。
  采用 [0068](../../adr/0068-measurement-comparison.md)，保留 8006 与原五种授权范围。
  任务板已交回，science 负责[数值](alignment-values.md)，agentclient 负责
  [命令行专项](alignment-cli.md)，workbench 负责[交互](alignment-ui.md)，
  主集成负责控制器、复核、并发、私有文件、CLI 接入、升级和发行。
- 两份各 8,192 行的已核验资料可得到 16,384 行并集，导出不取样。
  在读取事务内获取两份证据，事务外串行计算。计算中可另行暂停队列。
  导出前重新核对来源，损坏、身份变化、摘要冲突或额度不足时拒绝。
  按实际步号定位，中间无记录时明示下一步。浏览器首次截图发现极大有限数
  在纵轴缩短后显示 Infinity，改用指数回退并复测整图。
- Windows 冻结前重跑对齐计算、CLI、控制器、候选包、原资料与报告共 7 个文件，
  pytest 168 通过。WSL 非 root 对齐、资料与报告 144 通过。Tk 控件、Ruff 705、
  mypy 213 和 npm build 25 项通过。Windows 上实际 dev13 切换至开发副本，
  反向打开恢复副本并测试重放、三份授权和 512 行比较。两份[离线包示例](../../33-measurement-comparison.md)
  真实导入测试核对 7 行、3 个差值和第 11 行缺失。后续以冻结提交核对安装和跨版矩阵。

## 23 · dev14 冻结与本机交付

- `ed78397..0d90a27`，本机候选及摘要见 [dev14](../P09/dev14.md)。15:33 UTC
  同步后 `candidate/p08-local` 对 origin/main 为 29/0，远端 `75906a4`，仍
  public，不推送。主集成完成双端安装、7 个旧版本、CLI、Codex 和真实浏览器复查。
- Windows 2784 通过、108 跳过，非 root WSL 主组 2868 通过、8 跳过。
  隔离组首次 15 通过、1 项严格前缀时序失败，未变的同组重跑 16 项通过。
  交付前试用根 STOPPED。下一批为 dev15 送审、拒绝、撤回和原审批身份，
  另修复历史 3.1 同一端点多次部署的容量组恢复次序。

## 24 · 历史账本与严格前缀

- `d441f05..97680b2`，science 负责历史核算，主集成核对证据与共存指南。
  早期 3.1 的同端点多部署可跨次核实容量组，证据不一致时拒绝。
  [回归](../P06/accounting-invariants.md)的新增项在原版 9 项失败，修复后双端各 130 项通过。
  97680b2 的独立合成历史性能计量另行进行。
- `97680b2..9f7f828`。针对 dev14 首轮 WSL 隔离组的 stdout 前缀失败，
  将资格夹具改为 10 秒，仍要求第一次同步读取严格前缀、第二次完成后取全。
  非 root WSL 在独立副本运行 `tests/test_snapshot_linux.py::Workflow::test_qualification_pair`
  两轮，27.65 和 28.17 秒，均通过。未改 Runner、日志格式和断言。

## 25 · dev15 送审与撤回

- 同一工作树按文件分工。主集成负责 [ADR-0069](../../adr/0069-plan-review.md)、结构 8007、
  决定回放、回执、CLI、诊断、升级与离线包。workbench 交付[审批页及真实浏览器](review-ui.md)，
  agentclient 交付[受托接口和旧客户端范围](review-mcp.md)，三方改动合并后以精确提交另测。
  未修改研究模式、历史 Runner、现用安装或实验室节点。
- 先以 8006 真 wheel 和开发副本验证两次新根恢复，保留三种决定、49,152 字节前缀及 512 行对齐。
  Windows 运行 `node tools/check-plan-review.mjs --source --expiry`，在打开的确认框等待
  完整 300 秒，入队被拒、重批生成新决定、随后撤回。加入诊断汇总和回执复核后再跑
  `--source`，15 项计划、3 次竞争、重启与计数相符。开发版摘要前缀 `951a253f1137`。
- `pytest -q --tb=short -p no:cacheprovider` 定向测试
  `test_controller_{reviews,decisions,upgrade_history,backup,permits,continuation,reports,report_grants,diagnostics}`
  及 `test_agent_controller_reviews`，Windows 223 通过、1 项 Unix 跳过，非 root WSL 224 通过。
  附加打包与客户端测试首次指定不存在的 test_controller_service，未运行。修正为
  test_agent_controller_service，连同 test_candidate_package、test_controller_alignment_view
  和 test_agent_report_access 共 52 项通过。直接运行[指南](../../34-plan-review.md)的 PowerShell 示例，
  核对 DRAFT、REQUESTED 和 DECLINED，独立根已停机。
- Windows 开发副本 `tools/check-controller-desktop.py --source`、Ruff 检查和格式、
  mypy src 215 个文件、npm build 25 项通过。15:46 UTC 同步，
  `candidate/p08-local` 的上游基线 origin/main 仍为 `75906a4`，public，未推送。
  旧根只能停机导出、预演并恢复至新根。8006 受托兼容不会给旧服务增加审批动作。

## 26 · dev15 本机交付

- 2026-12-27 UTC，`9f7f828..2ba4617`。冻结源码、安装包摘要、S1 至 S7 及失败复测见
  [dev15](../P09/dev15.md)。Windows 2849 通过、108 跳过。非 root WSL 主组
  2933 通过、8 跳过，隔离组 16 项通过。两个平台各完成八个旧版来源的安装恢复。
- 独立检出 `candidate/dev15`。修订浏览器中计划已入队的判断并对冻结 wheel 复测。
  未纳入后续模板工作。04:28 UTC 复查 origin/main 仍为 `75906a4`。
  本次仅准备候选源码分支，不变更主线、可见性或现用安装。无真实服务器操作。

## 27 · dev16 模板、升级与回退

- 2026-12-27 UTC。公开源码候选 `candidate/dev15` 的远端分支头已核对为
  `4478db0`。本轮从 `02dec0b` 分出 `candidate/dev16`，用 `1c3cc18` 纳入 dev15，
  `git merge-base --is-ancestor origin/candidate/dev15 HEAD` 退出 0。两者可按先后顺序保留，
  新试用者无需先安装 dev15。主线仍在 `75906a4`。分支合并不会自动迁移控制根。
- `bf7863f` 改进早期 research-3.1 缺少索引时的[只读审计](../P06/audit-reads.md)。
  写入路径与原执行协议保持不变。`6ee16cb` 增加版本化模板、草稿来源和角色过滤，
  `dab8145` 配套工作台和交互测试。参见[契约提案](../../adr/0070-grid-templates.md)、
  [模板界面](template-ui.md)和[客户端互通](template-mcp.md)。
- `a25a1e6` 将模板操作与[回退流程](../../26-version-coexistence.md#回退到旧版本)
  编入本机离线包。Windows、WSL 各对 dev7 至 dev15 九份旧安装执行双向拒绝、
  两次恢复和切回原应用，Windows Chromium 九组恢复均通过。两端各以原研究模式
  互测 dev15 与 dev16，同一合成 Attempt 双向恢复。Windows 另测 dev6。未接入实际服务器。
- 首次 WSL 全量暴露测试共用端点触发限流，`944643a` 拆分角色并补充停机清理回归。
  仅变更测试。产品限流、命令和安装包未修改。各端 20 个相关测试通过。
- [dev16 交付和复跑结果](../P09/dev16.md)。Windows 冻结版 2923 通过、108 跳过，修订后关联复测 63 通过。
  WSL 修订后主组 3013 通过、8 跳过，隔离组 16 通过。修改清单可在交付提交执行
  `git diff --name-status 4478db0 HEAD`，此前应用提交是 `a25a1e6`。后续可考虑固定源码归档时间，
  保持同环境重建时外层清单一致。现场访问和生产操作为 0。

## 28 · dev16 后续开发起点

- 2026-12-27 UTC。初始 `## candidate/dev16`，含未跟踪文件在内干净。fetch 后本地和
  origin/candidate/dev16 均为 `118a1cc`，已包含 origin/main `75906a4` 和 dev15。
  新分支 candidate/dev17。保留原 dev15 工作树。GitHub 返回 public，附件限私有发布，
  默认保留本机分支和安装包，未更改可见性。旧版和现用安装、控制器及启动配置不动。
- 本轮授权覆盖 P08、P09 与有关 P05–P07、分支协作、隔离测试、本机安装和普通提交，
  取代旧的逐门停工条件。保留 AGENTS.md 与人工验收边界。另行明确的现场范围优先于
  附件中的零访问基线。三节点限时只读复核，身份漂移节点不重接入。其余两节点各至多
  一项单核 512 MiB 合成 CPU，空闲时两者合计最多一项单卡、单核、显存 1 GiB、
  主存 2 GiB 合成检查，均至多 120 秒。每台新目录 8 MiB，取回本次脱敏指标与日志
  至多 1 MiB。授权允许必要调整，变动单记。不改网络、环境或旧项目，不用科研数据。
- dev16 源码冻结于 `a25a1e6`，本机 wheel、sdist 和离线 ZIP 摘要与
  [交付记录](../P09/dev16.md)一致。已有本机进程、恢复、模板、封存报告、按步比较、
  角色委托和研究模式跨登记比较。Windows 基线以隔离 Python 执行
  `pytest -q --maxfail=3 --tb=short -p no:cacheprovider`，选择 test_controller_grid_templates、
  test_controller_reports、test_controller_paired、test_controller_alignment 和
  test_candidate_package，164 通过，27.76 秒，退出 0。
- 工作分配以 118a1cc 为起点。主分支负责服务、CLI、权限、现场资格、安装和集成。
  独立工作树 w17-search（slice/search17）负责报告筛选与复验界面，
  w17-metrics（slice/metrics17）负责本机训练记录转换，
  w17-build（slice/build17）负责可复现归档。三者不使用生产根或现场权限。
  下一步优先验证共同种子排名、受限导入、同结构切换和实际客户端协作。

## 29 · 现场资格与版本隔离

- 2026-12-27 06:14–06:18 UTC。仅读取原绑定及只读方式打开的既有状态，未启动旧服务。
  三节点均通过原有严格 SSH 验钥和账号匹配。首次各一次，全部观察到启动标识与关联
  摘要变化。按补充授权各做两次有限只读核对，分别区分存储和路径证据、确认启动
  时间及环境别名。9 次传输成功，合计标准输出 1764 B。三处指定根、一处指定数据
  目录和四个指定环境路径均存在。只检查目录存在性，未枚举或打开科研样本。
- 与已登记的指纹比较，启动标识及包含它的摘要变化，挂载编号在两处重排。其余
  已核对的身份字段未见差异。三个根各有一项未核销预留。即使瞬时利用率为零仍然
  保留占用。运行时长支持主机有过重启，无法证明重启原因或存储延续性。
  无独立现场确认，按 [0044](../../adr/0044-node-readmission.md) 不重接入或改账。
  保留脱敏本机回执，不把机器标识、地址、路径、运行编号和账号纳入源码或候选包。
- 远程写入、目录创建、科研文件下载、作业提交、部署、环境修改和生产库写入均为 0。
  现场 CPU/GPU 资格仍未完成。下一步由现场独立核对身份与存储并按旧部署规则核销，
  不以合成根、另一客户端或手工提交绕过原预留。下列集成测试仅限本机合成环境。

## 30 · dev17 交付前的集成记录

- `fd5b3f3`、`d765704` → `4360e56`。按封存报告共同种子筛选、保留并列、
  下载证据、另建复验草稿。R15、R21、R23、R29 的 Windows 源码验证使用
  `node tools/check-screening.mjs --source`，15 项合成任务、2 份报告，检查 4 个指标、
  390 px、深色、键盘、迟到响应、只读预览和独立审批。封存证据不因筛选而变更。
- `85de186`、`92a9e4d` → `614d7bb`。离线转换、显式零学习率策略、记录编号和只读复核。
  先用专属两组与 series_codec 共 226 项。再用隔离 Python 启动
  `tools/check-trainer-history.py`，验证两次独立确认、源变化、同长度改写、排队、
  停启、逐行来源、两条曲线、二进制导出，均通过。转换不向 Agent 分享数据。
- `04fe271`、`8e6ef56`、`d8dfbe0`。规范归档时间，测试 8008 双向切换及两次恢复。
  预演使用临时改版本的测试 wheel，结果与正式候选分开。一次 Windows 初始化
  遇到 WinError 5，原始原因未确定。独立夹具可用开放的账本句柄复现。仅最终
  Windows 改名遇到 5 或 32 时，在目录、文件身份仍相同且目的地不存在时最多
  重试 4 次，总计划等待 150 ms。不重跑初始化、任务或派发。相关组 116 通过、
  1 个 Unix 测试跳过。另修复平铺离线包的示例链接，源码专有链接标记为仓库位置。
- `ded2b98` 接入 CLI、安装包、指南与示例。合并后 Windows 源码侧 161 项定向
  通过，追加离线链接测试后 test_candidate_package 6 项通过。两组有重叠。
  下一步按冻结提交导出两端源码，独立构建两次并对比全部文件，按 S1–S7 验证。
  现有其他工作树保留。下一批手册在 slice/manual18 独立开发。

## 31 · dev17 本机交付

- 2026-12-27 07:29 UTC。candidate/dev17 的冻结点 0083213，16 个增量提交含合并。
  [交付记录](../P09/dev17.md)列出版本、变更清单命令、S1–S7、失败和复验。
  Windows 3103 通过，WSL 最后一次主组 3183 通过，隔离组 16 通过。完整安装
  与 dev7 至 dev16 十个起点均做过双平台验证。文档提交不替换冻结产物。
- 刚复核 origin/candidate/dev16 118a1cc，origin/main 75906a4。冻结点相对分别
  为 0/16 与 0/59（仅远端/仅本机）。冻结与发证前 git status --short --branch
  仅有 ## candidate/dev17。源仓库公开，保留分支和本机离线包，未 push、
  发标签、提交资产或触发 CI。实际现场计数与第 29 节相同。
- 接续工作树 w18-watch 组合单计划跟踪、限时只读授权和离线手册。w19-recovery
  起草原研究根的只读预留诊断，w19-audit 独立验证回执原子替换。全部实验均用合成根。
  其他科研工作树、原生产安装与旧候选保持原状。

## 32 · dev18 观察与离线手册

- 2026-12-27 07:30 UTC。candidate/dev18 从 7117c4a 分出，9e48dc0 合并
  slice/watch18。独立分支 watchdata18、watchstore18、watchui18 和 manual18 分别落在
  1624467、e3e463d、ff0a15f、9ce4ef6。主线补齐 CLI、操作员列表、MCP、兼容性、
  安装材料、预演与指南。git diff --name-status 7117c4a..9e48dc0 列 69 文件。
  记录前 git status --short --branch 仅 ## candidate/dev18。
- [0074](../../adr/0074-plan-watch.md) 是提案。计划、目标与版本逐次核对。
  客户端不继承其他角色。普通角色的读取操作不会提供按计划过滤的任务列表。
  Windows 合成 16 项各 200 轮的 11 次测量中，校验、状态和 50 点曲线的中位数
  分别为 18.344、23.642、35.505 ms，观察读取无写入。另用 512 份授权的合成记录
  验证恢复，所有授权关闭，16 项旧任务阻塞。不作为训练或多用户性能结论。
- 源码定向测试 276 通过，39.92 秒。严格 mypy 223 个模块，Ruff 424 文件。
  Chromium 对 10 项合成任务跑完暂停、断线、恢复、逐项链接、撤销、窄屏和比较，
  对 12 章手册核对 58 段代码和 238 个静态链接。旧版轮换脚本验证 8006 至 8009
  各自菜单；dev17 安装到 dev18 源码两次恢复与 8008 回退通过。
- 首轮观察进程测试曾在临时目录清理处遇到 PermissionError，模板检查在 revoke
  阶段失败，后者原因未确定。只给 Windows 的独立临时目录增加有界清理重试，
  遇到路径被替换立即失败。两项原流程分别重跑通过，不会自动重试业务请求。
  预演 8e6fb7d 的临时 wheel 以真实隔离 Codex 调用三个工具，检查两个客户端、
  四个任务、32 个点。预演不替代冻结构建。下一步双平台完整测试与发行检查。
- dev19 预留核对提案 78cc453。w19-triage 处理同一快照核验，w19-reviewui 做研究
  工作台入口，w19-audit 单独复现回执时序，w19-recovery 主集成。以上专项均不得
  接触现场或生产根。无外部发布、真实任务及现场计数增量。

## 33 · dev18 本机交付

- 2026-12-27 08:22 UTC。7117c4a 至 69ad44d，25 个提交含合并。构建、摘要、
  两次复建、S1–S7、原版本回退和命令见[交付记录](../P09/dev18.md)。
  Windows 3337 通过，WSL 主组 3417、隔离组 16 通过。两个平台均验证 dev7 至
  dev17 的实际安装。观察功能经实际 Chromium、CLI、隔离 Codex 和两个 stdio 客户端核对。
  交付时练习根停止。冻结点及记录前 git status --short --branch 仅 ## candidate/dev18。
- origin/main 75906a4、origin/candidate/dev16 118a1cc，冻结点相对为 0/85、0/42
  （仅远端/仅本机）。仓库公开，保留本机分支与离线包，无上传、托管触发或现场增量。
  旧 8008 根须走停机备份和新根恢复。旧版应用和生产研究未切换。
- 独立候选 w19-recovery 加入离线审计及预留核对。w20-cohort 集成通用日志的多组比较、
  浏览器下载与复核。w21-racing 的 e6684e7 提出有预算的分轮学习率搜索，仍在开发中。

## 34 · dev19 离线预留和历史一致性

- 2026-12-27 08:23 UTC。candidate/dev19 自 3096665 分出，0bbe645 合入
  slice/recovery19 的 17fcde9。git diff --name-status 3096665..0bbe645 列 47 文件。
  记录前 git status --short --branch 仅 ## candidate/dev19。origin/main 75906a4，
  origin/candidate/dev16 118a1cc。远端仍公开，继续限定本机。旧合成根 8009 和研究
  模式 v1 未迁移，未动其他工作树或安装。现场计数仍见第 29 节。
- w19-triage 提供 05d61c2 与 e690d13，w19-reviewui 提供 fce90d3，主树接入 CLI、
  同一时间点和接口检查、安装工具与[指南](../../39-research-recovery.md)。w19-audit
  独立检查并交付 a09d188。另见[回执时序实证](receipt-race.md)。仅在合成根复现了
  读取窗口，不据此断定 dev17 初次失败的唯一原因。未放松原校验或增加提交重试。
- a6c69fd 上 5 个旧账正例通过，6 个损坏负例未如预期拒绝。164a4ac 核对遗留调用和
  状态类型。随后复现单项回滚至准备阶段但提交意图尚存，e7f282f 追加顺序、唯一性和
  放弃前检查。9ee3469 保留另一条完好任务的单项诊断。原规则保留，终态和核销须有依据。
  新测试 17 通过，e7f282f 的相关组 147 通过、1 项仅适用 Linux。早期类型检查发现
  两个可能为空的下标，f47329b 明确拒绝，严格 mypy 224 模块通过。源码 Chromium 使用
  临时研究根、实回环 HTTP、模拟远端，桌面与 390 像素核验。预演从已安装 dev18 到
  dev19 源码，同根停机切换和两次异地恢复通过。以上均非发行包结果。
- 573121f 与 47e8736 同一 9261056 B 临时库三轮交替复查。1000 项全量中位从
  1045.470 降到 770.237 ms，单项从 28.832 降到 26.312 ms。Windows 仅复用 DLL
  入口，每次仍查询当前操作者。在 e7f282f 用 tools/check-recovery-scale.py 复量
  10 / 100 / 1000 项全量中位为 18.790 / 72.842 / 718.519 ms，各项只重放一次。
  最大库 9265152 B，6023 条 SQL、Python 分配峰值 1539749 B。单项 26.772 ms、
  29 条 SQL。均为一次连接、零写入，含一项预留及其余确认未发的合成历史。
  提交检查还按总调用字节数扫描，不承诺常数时间。等待完整 Windows / WSL 回归、
  安装版和新旧 wheel 联调。

## 35 · dev19 本机资格与下一批分工

- 2026-12-27 09:24 UTC。`2adfc31` 冻结开发树，`79f5c42` 单独加强旧工作台测试的
  两条目的链接断言。核对前 `git status --short --branch` 仅 `## candidate/dev19`。
  相对 `origin/main` 75906a4 仅本地 113 个提交，`origin/candidate/dev16` 118a1cc
  仅本地 70 个提交。远端政策未变，不推送或发布。没有新增现场操作。
- [交付、命令、S1 至 S7 与限制](../P09/dev19.md)。两端实装及 v1 双向检查通过。
  Windows 主组、WSL 隔离组通过。WSL 主组原 `RUNNER_INPUT_CHANGED` 已留档，
  同一冻结树定向及完整复验通过。旧浏览器脚本因两个导航目标失败，更正脚本后复验通过。
  首次日志与复验分开保存于本机忽略的 `.venv/p08-dev19`。测试不改冻结 Runner。
  练习控制根已停机，生产服务未切换。
- 并行树仅用于后续版本。w20-cohort 已纳入 0076 多组比较、`6fbdbe3` 短任务等候落盘和
  0079 可选浏览器记住设置。用户要求关闭页面重开和超过八小时仍可使用。
  w20-return-web、w20-return-test 分别承担设置交互与两类工作台真实浏览器。
  w21-racing 已集成规则、回放、界面、命令行和备份，`bc2fd7d`。w22-sync 在
  `6aba146` 接入分段副本与文本独立进度、建议和单对象检查，w22-ui 完成 `75c9cce`。
  均须继承上述浏览器修复及前一版确切发布身份再构包。继续使用隔离根，勿迁移生产。

## 36 · 2026-12-27 UTC · dev20 集成

- 09:38 拉取确认 `origin/candidate/dev16` 仍为 `118a1cc`、主线 `75906a4`。从 dev19 交接
  `e57a118` 新建 `candidate/dev20`，集成 `2e29dd2`。`git diff --name-only e57a118..HEAD`
  为本轮路径。未推送，现场计数没有增加。开发使用 `.venv/w20-*`，无生产切换。
- `5c81338` 前后完成 0076 多组分析、可复核导出、CLI、GUI 和手册。`6fbdbe3` 修正
  短任务测试的时序。`8450b0b`、`793a46c`、`91cb973`、`0c1be24`、`b785c35`、
  `a16ef0f`、`6c0226f`、`ea180a7` 和 `d99afcd` 完成 0079 两种工作台的可选浏览器回访、
  撤销及桌面和终端重开。仅原服务有效。旧短会话和 CLI 主动配对方式保留。
- Windows 开发树 `w20-bound-return1` 61 通过，WSL `a16ef0f` 对应 56 通过、5 项缺 Tk。
  新增终端 O 后修正枚举与测试的名称冲突。`w20-forget1` 19 通过，严格类型检查 227 文件。
  Chromium 141 在同一配置关闭所有窗口后重开，模拟跨 28,890 秒续期、撤销及剩余时间，
  两类工作台均通过。`w20-assets-return1` 38 通过。组间重叠不累加。dev20 安装版、全量
  结果与升降级仍待冻结树实测。开发组日志在本机 `.venv/p08-dev19`，WSL 与候选组在
  `.venv/p08-dev20`。后续按序合入 `slice/racing21` 和 `slice/sync22`。

## 37 · 2026-12-27 UTC · dev20 本机交付

- 10:10 UTC 复核 GitHub 为 public，重新拉取没有更新。`candidate/dev20` 冻结在
  `19f33359a27bb3f9d3ead6f18a626ea9bc7f690e`，相对 origin/candidate/dev16 仅本地
  114 个提交。无推送、标签、CI、远程作业或现场变更。
- [交接、复验命令和限制](../P09/dev20.md)。构建 26 项可复现、Windows 主组 3722、
  WSL 主组 3802、隔离组 16 通过，安装版两类浏览器回访和 5 个旧版的双向检查通过。
  两端已停止练习服务。Windows 试用入口和 32 张离线图在 `dist`。浏览器快进为
  隔离测试，不改变系统时间。保留旧应用，现有安装未被覆盖。
- 继续从 `slice/racing21` 的 `526f0e6` 集成 8010，随后从 `slice/sync22` 的
  `fc16219` 继承 8010，追加进度/核验。`0c1c350` 修正对象参数和已核验日志告警，
  新的 `w22-guide1` 96 通过。`slice/observe23` 正在实现 8011，仅限单项搜索的
  受托观察，`2d511ad` 已含四 stdio 进程工具和投影复核，待安装版、跨版本和桌面验证。

## 38 · 2026-12-27 UTC · dev21 集成

- 10:12 UTC 拉取无更新。从 `3c02142` 建 `candidate/dev21`，`3d61768` 集成
  `slice/racing21`。合成根 8010，保留 dev20 的可选回访和同源转接规则。
  仅操作员审批，内置合成分类器从头训练。统一种子，在预览的总数和 300 秒内
  逐轮入队。关闭搜索只阻止后续轮次，恢复到新根后不接续未用授权。
- 开发组 `.venv/p08-dev19/w21-*`。`hot-repro1` 复现最后一批全部阻断后搜索未结案，
  修复后 `hot2` 39 通过。`gate1` 546 通过、1 跳过。首次格式检查发现 1 文件，
  整理后集成树 Ruff 447 文件通过。独立 CLI 14 项训练、30 epoch，另验提前关闭、
  重启、丢回执、恢复退役。Chrome 390 与桌面交互通过。整合回访后 `docreturn1`
  35 通过、类型及 33 项资源核对通过。下一步在 `.venv/p08-dev21` 冻结复验。
  只允许私有推送，仍保留本地。无正式根切换或现场访问。

## 39 · 2026-12-27 UTC · dev21 实测和并行交接

- 10:45 UTC 再拉取，远端 `candidate/dev16` 仍为 `118a1cc`，`main` 为 `75906a4`。
  仓库仍然 public，私有推送、发行与托管 CI 未执行。工作树 `candidate/dev21` 冻结
  `4ba411c`，相对上次本地交付 `3c02142` 增 31 个提交、61 个文件。
  `.venv/p08-dev21` 存放冻结测试记录，Windows 3981 通过、109 跳过，非 root WSL
  主组 4061 通过、13 跳过，独立组 16 通过。真实合成分轮两端各 14 次、30 epoch，
  重启、提前关闭和恢复通过。两端试用服务已停止。`dist/preview-4ba411c` 38 张离线截图。
  dev16 至 dev20 逐版升级与回退在两端通过，较早版本仍在跑，最终逐项核对另记。
- 文件核对和回访由 `slice/sync22` 协调，`530e259` 含 `a5520ea` 的 CLI 回访、
  `bd8b293` 的界面和 `3bc9509` 的非空搜索切换。真实回访重开、失去本地记住资料、
  键盘与窄屏均已验证。Windows `.venv/p08-dev20/w22-allfeatures1` 和 WSL
  `.venv/p08-dev21/nix-w22-allfeatures-linux2` 各 122 通过。首次 WSL 启动参数
  不完整，传入 undefined 使 pytest 找不到路径，未跑用例。改正调用后在原归档复测。
  下一步用冻结安装版验证回访与同步，停机切换不延长审批。
- 观察角色由 `slice/observe23` 集成到 `fb57928`。`7eebf1d` 让授权和投影共用
  同一读事务的一次复核，每次请求重新查验。28 项、96 epoch 本机样本中，SQLite
  跟踪到读取状态从 1113 条语句降至 565 条，读一页曲线从 1319 条降至 771 条。
  `w23-replay-a` 311 通过，`w23-package2` 408 通过、1 跳过。`w23-switch1` 跨
  8010 → 8011 的两份恢复，保留 14 点、3 轮，分别撤销 2 份授权，未开新任务。
  等待 dev22 wheel 身份与 8011 冻结复核。
- `slice/import24` 从 `1bb9f64` 继续。`slice/formats24` 的 `3d2316c` 覆盖
  Lightning 稀疏列、十进制冲突与物理行索引。`slice/convert24` 的 `c399f14`
  覆盖 CLI 预览、独立写入、复验和导入，`slice/guide24` 负责随包示例和离线手册。
  `slice/previewui24` 负责预检、转换与导入界面，主线核对预检的时限、内存与零登记。
  拟在单独本机 CPU 测试环境核对框架实产数据，无新增产品依赖。
  以上开发未切换日常应用、研究台账或真实远程节点。

## 40 · 2026-12-27 UTC · dev21 本机交付与下一批研究功能

- 11:07 UTC 再次同步和核对可见性。远端仍为 public，`origin/candidate/dev16`
  为 `118a1cc`，`origin/main` 为 `75906a4`。本地 `candidate/dev21` 为 `1247abe`，
  领先上述两个远端分支 147 和 190 个提交，无落后提交。没有推送或远端发行。
- [dev21 安装和复验](../P09/dev21.md)列出冻结提交、逐文件清单命令、摘要和限制。
  Windows 与非 root WSL 各完成 dev7 至 dev20 的 14 组升级和回退。两端的研究
  v1 dev20 ↔ dev21 兼容和历史重放通过。Windows 安装版 Chromium 复验两类
  工作台记住与撤销、模拟超过 8 小时、独立方案的回执丢失和关闭后重新加载。
  两端 28 份单独的 `*-up*.status` 均为 0。未更改日常应用和现有研究任务。
- 后续 `slice/import24` 已合入 `ea537fa` 的离线样例、`a704d6b` 的工作台
  及 `dabb5af` 的框架实产核验。`6d0ea0d` Windows `w24-bound1` 239 通过、
  1 跳过，严格类型 235 模块，格式 468 文件。安装验证待办。独立测试环境仅使用
  核对过的本地缓存或官方源 wheel，不改变应用依赖或全局环境。
  Windows 本机 PyTorch 2.9.1+cpu、Lightning 2.6.0，6 次 SGD 训练，
  17、29、43 三个种子，各 4 个 epoch、每轮 3 个训练批。120 条原始 CSV
  记录得到 96 个指标点和可逐行对照的索引。重启后在共同验证步 11 重新计算，
  学习率 0.03125 和 0.25 对应平均损失约 0.59521 和 0.33639。
  只验证合成输入的转换与复算。没有据此推荐真实任务参数。
- `slice/matrix25` 从 ADR 0084 开始，`7cb746c` 实现冻结草稿的参数与重复试验矩阵。
  `slice/cli25` 负责命令行和跨进程验证，`slice/tests25` 负责审计、重放和受损历史，
  `slice/ui25` 负责研究工作台。早期测试发现单行缺少来源字段时内层泄出 KeyError，
  `6d61765` 修改为明确的历史损坏错误。需继续验证整批审计与旧客户端并存。
  以上均用本机合成夹具，现场计数保持第 29 节记录。

## 41 · 2026-12-27 UTC · dev22 冻结前检查

- 本机 `candidate/dev21` 已到 `0f869f9`。在此基础创建 `candidate/dev22`，
  `136d58e` 合并 `slice/sync22`。沿用 8010 和 v1，不改变既有配对时限或执行授权。
  [回访](../../adr/0081-revisit.md)在两类工作台提供当前状态和无凭据的复制入口，
  `revisit` 仅回到记住浏览器的本机服务。主动 `open` 仍会撤销旧配对。
  [研究文件核对](../../42-transfer-review.md)检查原对象、分析进度和关联来源，
  所有建议仍须逐项复核，离线查看不发新请求。未读写生产根或访问现场。
- 复验使用 `.venv/p08-dev22` 下的独立归档和空白安装。复用已核对的旧 wheel，
  测试代表路径 dev7、15、18、20、21 到 22，另跑 dev21 已有非空搜索同根切换、
  回退与新根恢复。前缀 w24 和 w25 的记录仅属后继开发。dev25 旧研究回归组
  `w25-baseline1` 321 通过。矩阵的严格布尔、空合同和整数版本校验见 `82e7d11`。
  本次提交仅冻结源码，生成物身份、全量结果和候选状态待核对。

## 42 · 2026-12-27 UTC · dev22 本机交付与恢复检查工具修正

- 11:40 UTC 拉取并核对可见性。`origin/candidate/dev16` 仍为 `118a1cc`，
  `origin/main` 为 `75906a4`。本地 `candidate/dev22` 当时为 `b0e6528`，
  领先上述两个远端分支 181 和 224 个提交，无落后。仓库仍为 public，未推送或托管发行。
- [dev22 安装与复验](../P09/dev22.md)列出 `c7417c1` 的 SHA、两次构建、清单命令、
  升级、回退及限制。安装版 Chromium 实测两类工作台回访、未保存编辑、清除资料与撤销。
  `822d426` 的独立安装工具另验关闭整个浏览器、`revisit` 的干净网址、
  未记住时拒绝且保留旧页、主动重配和停机后新授权。仅临时安装。原试用服务已停止。
- `browser-restore21` 首次因检查脚本中的固定版本正则在启动前失败。
  `b0e6528` 改为按共享版本表解析，并逐版测试。原安装版加修正脚本
  `browser-restore21b` 通过，冻结脚本和 dev20 的 `browser-restore20` 也通过。
  未重新使用已有版本号构建。Windows / WSL 各验证 dev7、15、18、20、21 至 22。
  两端 `check-race-switch.py` 对非空原根保留 14 个指标点、原晋级期限，只追加 2 项。
  来源变化、原始副本与分析文本进度、核对失败状态用合成传输验证。
- 后继 `slice/observe23` 已到 `763ec70`，包含 dev22 pin 和参数解析修正。
  `slice/import24` 为 `cad420a`，`slice/matrix25` 为 `0668c79`。矩阵真实合成台账
  10/100/1000 成员实测见`docs/evidence/P08/matrix-reading.md`，流式核对改动
  `8ea4998` 在 Windows 和非 root WSL 各 194 项通过，未跨事务保留审阅结果。
  安装版旧客户端和新草稿矩阵兼容仍待对应 wheel。
- `slice/events26` 以 ADR 0085 约定受限标量转换。`slice/wire26` 的 `98a0efa`
  检查帧、类型和载荷。`slice/tbcli26` 的 `cdc154d` 验证 CLI 及独立导入。
  `slice/ui26` 负责目录与映射，`slice/tbtrain26` 负责实际框架产物核对。
  本机独立测试环境额外核对 8 个官方二进制 wheel，19146672 B，TensorBoard 2.20.0。
  只读复用前述 PyTorch 测试环境。产品未增加运行依赖。没有新增现场访问或生产操作。

## 43 · 2026-12-27 UTC · dev23 单次搜索观察

- 在 `candidate/dev22` 证据 `fb866a9` 上合入 `slice/observe23` 的 `763ec70`。
  [第 43 章](../../43-race-observation.md)与 ADR 0080 对应。搜寻中途和终态均可独立签发。
  操作员可在工作台确认方案与披露上限、查看原搜索并撤销。角色 `race` 仅开放三项只读工具。
  合成根 8011 要求新目录。旧观察权限不迁入。恢复的未终结搜索不能再追加轮次。
- 源码 `w23-package2` 408 项通过、1 项跳过。重放与一致性检查 `w23-replay-a`
  311 项通过，mypy 覆盖 233 文件。针对单次搜索减少重复 SQL，见 `7eebf1d`。
  `w23-switch1` 验 dev21 切换到新根，两个恢复根各退役一次、关闭两项授权。
  源码实测 4 个 stdio 客户端、10 个任务和 13 个指标点，以及两种宽度下的浏览器流程。
  后续在冻结安装包重跑，并与授权前后、旧服务和只读报告行为交叉检查。
- 隔离树继续完善事件转换。`slice/ui26` 到 `eeeca60`，`slice/tbtrain26` 到 `452a3d0`。
  Windows 合成训练 6 组，官方读回共 114 帧、96 个标量，与源码转换逐值比对。
  此处不计为安装版或现场结果。现网生产配置、服务和远程任务均未改动。

## 44 · 2026-12-27 UTC · dev23 安装、恢复和原报告复核

- 12:26 UTC 核对远端。`candidate/dev23` 的 `c483e27` 相对 `origin/candidate/dev16`
  的 `118a1cc` 领先 211，相对 `origin/main` 的 `75906a4` 领先 254，均无落后。
  可见性仍为 public。未推送、合并主分支、创建标签或托管发布。
- [dev23 安装与复验](../P09/dev23.md)记录原始构建、安装身份、版本和主要结果。
  4 个 stdio 客户端验证 2 个独立搜索，撤销其中一份授权不影响另一客户端。
  恢复后原根与副本不共享访问。Chromium 实测 17 组，归档预览选取 56 张合成截图。
  Windows 和 WSL 各验 9 个来源版本，包含 dev21 非空搜索的恢复与退役。
- 另在专用临时安装开展跨 8 小时的真实浏览器回访。`slice/matrix25` 的 `234a51f`
  增加可选 `--after-eight-hours`。使用原 dev23 wheel，时间与方法见交付记录。
  日志在 `.venv/p08-dev23/win-soak-eight.*`。不会操作试用应用或正在使用的配置。
- 独立树 `slice/import24` 的 `1abd030` 修复服务端接收文件前的重启位置检查，
  `slice/events26` 中 `328db32` 包含事件文件边界，两次首败日志均保留。
  `slice/selection27` 的 `98e13dd` 包含 ADR 0086、CLI、GUI、先验证再测试与私有证据，
  Windows 435 项、手册和打包等 50 项，非 root WSL 合并组 473 项通过。
- `slice/archive28` 的 `c8ff02b` 在同一研究根核对原报告行、补读、等长篡改、
  链接、v1/v2/v3 和异常证据。Windows 112 通过 1 跳过，非 root WSL 加投影和
  指标组 178 通过 2 跳过。`b123c0d` 另用合成对端和 52 次独立 CLI 核对历史来源。
  尚未用这些后继版本的 wheel 复验。没有新增现场或生产操作。

## 45 · 2026-12-27 UTC · dev24 日志预检与转换

- 在 `candidate/dev23` 安装证据之后合入 `slice/import24` 的 `1abd030`，
  冻结[第 44 章](../../44-file-preview.md)、ADR 0082、0083 和离线包示例。
  独立根沿用 8011，进程内预检不改变导入、备份、授权或研究 v1。
- 源码 Chromium 测试覆盖 CSV、JSONL、Trainer、Lightning 四类原件，核对 4 份下载、
  172118 字节暂停续传与独立确认。Windows 隔离环境实际运行 6 组 Lightning CPU 训练，
  合成多种子验证集。120 条宽表记录合并为 96 条有效测量，结果在冻结安装版复验。
  未把可选训练环境作为运行依赖。
- `w24-restart-before` 复现 2 项失败，Lightning 表头后第 1 行和过界的 Trainer 位置会被
  预检会话接收，收齐才拒绝。`1abd030` 提前执行格式边界检查。`w24-restart-fixed`
  266 项通过，严格 mypy 通过。记录在 `.venv/p08-dev21`。没有新增现场或生产操作。

## 46 · 2026-12-27 UTC · dev24 安装确认与后继研究入口

- 13:07 UTC 完成远端查询。`candidate/dev24` 的 `3a639d8` 相对远端 dev16 `118a1cc`
  领先 240，main `75906a4` 领先 283，均无落后。仓库仍是 public，保持纯本机发行。
  [安装、身份与实测](../P09/dev24.md)含两端各 5 个升级来源、18 组浏览器测试、
  隔离 Lightning 训练和跨版本研究根复核。原 dev23 真实 8 小时回访测试仍在运行。
- `slice/archive28` 的 `702e8b1` 含已保存报告查阅、原行导航和手册。
  `w28-pack1` Windows 230 项通过、1 跳过，非 root WSL 229 项通过、2 跳过。
  旧 dev7 → dev8 实装亦用 `slice/selection27` 的回归工具验证，`w27-early-before` 退出 0。
- 研究 v1 的第二次启动实测在 `bdc12fc` 复现 CONTROLLER_BUSY。原配置手动访问仍可用。
  `slice/revisit29` 的 `e4752a5` 修复回访入口和绑定启动器。超长通知测试 `w29-revisit1`
  从辅助写入函数提前被拒绝，调整合成坏文件注入位置后 `w29-revisit2` 55 通过、1 跳过，
  WSL 56 通过。`w29-package1` Windows 107 通过、1 跳过。
- `b1e3d51` 临时 Windows wheel 的实际批处理回访测试先因 TEMP 的 8.3 别名断言失败。
  `w29-shortcut1-browser`、`w29-shortcut-repeat` 和两次定位日志保留，独立安装通过。
  `253548b` 在测试根派生前展开短路径，不改变产品身份检查。`w29-shortcut-native1`
  同轮安装、启动、配对一次、完整退出 Chromium，运行 `Open-LabMoor.cmd` 回到原根，
  共 3 次回访、1 次预期的浏览器打开失败、空配置和撤销后拒绝，清理通过。
- `slice/reportseries30` 的 `964a6eb` 集成研究报告转换和独立根预检。纯转换新测 90 项，
  浏览器 6 份下载经 CLI 核验。独立源树实测 66 次研究 CLI，8 份文件 168 行，
  CPU 根另行批准接收、重启后复算选步。待候选安装复验。此批零新增现场和生产操作。

## 47 · 2026-12-27 UTC · dev25 从冻结草稿准备参数矩阵

- 在 `candidate/dev24` 安装确认后合入 `slice/matrix25` 的 `3b56d05`，包括 ADR 0084、
  [第 45 章](../../45-research-matrix.md)、`tools/check-research-matrix.py` 与浏览器验证。
  研究根延续 v1，4–16 份离线草稿整组提交到本地台账，旧版只能按项操作。
  不改 Runner、调度、库存、资源或审批。合成 CPU 根沿用 8011。
- 已在 Windows 和非 root WSL 定向复核。`8ea4998` 的审计读取改进见
  [10、100、1,000 项合成历史](matrix-reading.md)，按本次快照重放。未省略审批或跨事务复用。
  正式安装验证包括 dev24 旧应用逐项回访、混合读写和当前批次复查。
- 包含隔离 [浏览器回访测试](../P09/dev23.md#专项核验) 的短时和可选 8 小时模式。
  长时验证沿用已启动的 dev23 安装，未当作本版本通过。无新增现场或生产操作。

## 48 · 2026-12-27 UTC · dev25 安装通过与研究后台

- 13:49 UTC fetch 和仓库复核。`candidate/dev25` 的 `4a7d254` 相对 dev16 `118a1cc`
  领先 275，main `75906a4` 领先 318，无落后。远端 public，仍仅本机发行。
  [安装和复验](../P09/dev25.md)含两端各 5 个升级来源、19 组浏览器脚本、
  66 张离线截图、原应用逐项回访与丢失保存回执找回，未修改其他应用。
- `slice/reportseries30` 的 `c13bf58` 完成安装材料准备。Windows 定向测试
  `w30-packed1` 373 项通过，非 root WSL `w30-linux1` 372 通过、1 跳过。
  离线手册 24 章、125 段代码和 483 个静态链接，未访问研究服务器。
- `slice/background31` 的 `04d4def` 按 ADR 0090 实现原研究根独立后台，
  `0b27e0c` 和 `79ff54b` 加入独立进程与绑定入口。`w31-hr1` 首轮超时来自测试
  前台只绑定未启动请求循环，`498fa2a` 修正夹具，`w31-hr2` 和非 root WSL 各 56 项通过。
  Windows 子进程退出时短暂持有工作目录，改用解释器目录，停机后可以立即清理测试根。
- `9d492c6` 临时 wheel `d6bd020523e42500cdf16f5475426401d5de2f38f858ed3d8cda85a3ca43d506`。
  `w31-installed1.log` Windows 安装版 Chromium 91.734 秒通过。两次独立服务、
  三次配对、重复启动不重配、关闭后返回、另一配置拒绝、明确撤销、重启和停机。
  仅接管默认浏览器打开请求。`45b8be8` 打包组 `w31-packed1` Windows 238 通过、
  3 跳过，非 root WSL `w31-linux2` 241 通过。手册 25 章和 499 个静态链接。
- 下一批 `slice/desktop32` 从 `ba38030` 分工。主线负责维护核心，build 负责
  `w32-bind` 的独立绑定，search_ui 负责 `w32-window` 的窗口，metrics 负责
  `w32-check` 的隔离安装验证。各自私有测试根。dev23 的真实 8 小时回访仍在独立运行。
  本批零新增现场访问、远程作业或生产改动。

## 49 · 2026-12-27 UTC · dev26 从训练事件查阅标量

- 从 `candidate/dev25` 的 `8258a4f` 合入 `slice/events26` 的 `a561442`。ADR 0085、
  [第 46 章](../../46-tensorboard-scalars.md)和浏览器使用同一后端契约。只处理
  一个静态事件文件。原件经确认后发送本机服务，预览不导入。命令行可完全离线。
  保留独立的来源索引、原字节范围与摘要。训练环境可选，不增加应用运行依赖。
- `w26-bound-before` 先发现 3 处早期限额不一致，`328db32` 修正。Windows 定向
  593 通过、1 跳过，非 root WSL 592 通过、2 跳过。隔离 PyTorch CPU 训练生成
  114 帧，复核 96 个标量，忽略 12 个媒体项。安装后另跑事件读取、混合版本、
  独立导入和浏览器撤销。沿用 CPU 8011、研究 v1 及原 Runner。未新增现场或生产操作。

## 50 · 2026-12-27 UTC · dev26 安装及研究维护窗口

- 14:27 UTC fetch，远端 public。`candidate/dev26` 的 `ad2568e` 比
  `origin/candidate/dev16` 的 `118a1cc` 多 306 个提交，比 `origin/main` 的
  `75906a4` 多 349 个提交，无落后。仅本机[安装及验证](../P09/dev26.md)，
  含两端各 5 个升级来源、70 张离线截图和单线程 PyTorch 训练。
  更正 dev25 交付页的数量笔误，两轴各 2–4 项，和第 45 章及实现相同。
- `slice/desktop32` 的 `1f4aa18`、`30dc7a2`、`e89b124` 按 ADR 0091 增加独立研究
  管理窗口与有条件的单次维护复核。Windows 临时安装包的 wheel 为
  `43440bc60264bd4d5fd7c2dafe69b65f9847d52e5f624827c7c50b96b67b22e6`。
  `w32-installed1` 在 Tk 8.6.15 真实组件上操作 11 次，含取消 3 次、转交 3 次、
  拒绝旧窗口操作新实例，退出窗口后后台在线，最后停止。`w32-browser-return` 和
  `w32-browser-background` 另测双击与重启。默认浏览器打开由夹具接管。
  首轮类型检查时并行的窗口模块尚未合入，集成后 253 个模块通过。
- `w32-packed1` Windows 296 通过、3 跳过，非 root WSL 294 通过、5 跳过。
  手册 26 章、131 段代码、513 个静态链接。单独交付空白研究试用根，检查时停止。
  实际八小时观察为独立临时安装。开发版试用包不可冒充后续冻结版。
- `slice/arguments33` 的 `f636b20` 规定只读冻结入口。Windows `w33-review1`
  82 项通过，涵盖过期快照、类型和位置。`w33-check1` 初次浏览器验证时合成对端仍
  比对旧夹具字节，拒绝后界面测试超时。`w33-check2` 更正夹具后保留原字节和提交次数断言，1440 和 390 像素通过。
- 约 14:26 UTC 用户指示完成在途批次即暂停。以 dev26–33、两项八小时观察与交接
  为收尾范围，不新增功能批次、现场访问或生产改动。

## 51 · 2026-12-27 UTC · dev27 先按验证集选步

- 从 `candidate/dev26` 的 `b2fba0a` 合入 `slice/selection27` 的 `82799ad`。ADR 0086 和[第 47 章](../../47-validation-selection.md)
  规定选步只读验证值，测试值只能取同一片段的已选步。保留每个种子或折的来源，
  缺失时不回退到其他步。本机 CPU 端 `series-select` 和浏览器共用规则。
- 冻结前 Windows 定向 435 项及额外 50 项，非 root WSL 473 项通过。
  `tools/check-selection.py` 检查两个学习率和四个种子，含未选步上故意给出的高分。
  冻结后另跑全量、兼容安装和浏览器。保留 CPU 8011、研究 v1 和原部署。

## 52 · 2026-12-27 UTC · dev27 安装与复验

- 15:31 UTC fetch，`candidate/dev27` 的 `8d45e0e` 相对 `origin/candidate/dev16`
  的 `118a1cc` 多 324 个提交，较 `origin/main` 的 `75906a4` 多 367 个提交，无落后。
  远端 public，只在本机交付。[安装与场景记录](../P09/dev27.md)给出差异、完整摘要与命令。
- 两次构建 34 项相同，独立安装验证后已停止。两端各 5 个升级来源，
  76 张离线预览截图，研究 v1 双向复验。未更改研究现场、生产根或账号。
- 首次浏览器选择器不唯一，`33895c7` 修正测试后在原安装复验通过。首次 Windows
  全量的两个项目边界失败，改用仓库外临时目录后，定向与完整复验通过。
  两处初始日志保留，详见[首次失败与补测](../P09/dev27.md#首次失败与补测)。
- 15:05 UTC 用户追加每台登记模型上限反馈，纳入本轮末版 dev33。未扩大现场范围。

## 53 · 2026-12-27 UTC · dev28 复核已保存的研究报告

- 从 `candidate/dev27` 的 `7afb2ad` 合入 `slice/archive28` 的 `73568df`。ADR 0087，
  [第 48 章](../../48-research-report-library.md)。`report-list`、`report-show`、`report-rows` 与 `report-curve` 限于原研究根的已保存报告。
  复核旧指标来源、缺件与损坏，禁止重新生成旧报告或隐式补读。
- 仍采用 SQLite 8011、controller/1、research v1 和既有 Runner。仅做隔离本机验证，
  沿用第 50 节收尾范围。
