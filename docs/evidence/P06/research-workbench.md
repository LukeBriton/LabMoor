# P06 · 从浏览器提交到原实验取回

这是[三节点试点](../P05/research-pilot.md)的本机控制端证据。已实现范围可评审，
不宣称全部 P05、P06 或 P07 已验收。安装步骤、配置示例、恢复顺序和常见错误见
[操作手册](../../23-research-workbench.md)。本机与托管执行记录见[版本核验](qualification.md)。

## 使用者可以做什么

通过安装目录下的启动器打开本机工作台。库存、已关联环境、草稿、Run、Attempt、
受管部署、审计和结果游标与 CLI 共用。已有控制根只做重开，禁止重新初始化。
项目和节点的真实路径留在私有配置文件中。浏览器可以核对由本机 CLI 发起的待确认
登记，按许可清单勾选源文件、选择入口、逐项输入参数并预览 CPU 或单卡候选。
提交前有独立的源文件、资源、设备、环境、输入、期限和输出确认。

主要入口为[命令行](../../../src/labmoor/research/commands.py)、
[类型化服务](../../../src/labmoor/workbench/service.py)和[浏览器代码](../../../src/labmoor/workbench/static/app.js)。
浏览器不计算调度名次、不提供 Shell、目录浏览、密钥接口、任意信号或凭据管理。
默认回环随机端口，私有启动页一次配对。旧页签、过期决定与已使用的权限不能重放。
研究操作需单独核准。受信的站点授权回调只在进程内部注入，未暴露给网页。
浏览器的可读性和脱敏依赖受控本机账户及可信扩展。

## 真实 Windows 浏览器和 SSH

2026-12-18 UTC，使用 `209bfce` 的工作台和原控制根。浏览器自动化操作真实界面，
后端调用已批准的外部覆盖网和严格 SSH。各项决定在私有控制端按试点范围逐项校验。
没有借用真实 TTY、虚构人工签名、切换到演示数据或把真实截图放入仓库。

| 步骤 | 实际证据 | 限定条件 |
|---|---|---|
| 1–4 打开、刷新、查看 GPU 和既有环境 | 浏览器通过本机一次配对读取节点，显式刷新 B。取得两卡、显存、驱动和已关联前缀记录 | 静态元数据不能证明可以运行，实际版本取自启动事件 |
| 5–7 规划、批准、提交 | 核对私有源清单、入口、参数、数据引用和放置。两次不同的语音输入各自生成一份计划、一个 Run 和一个 Attempt | 首次完整试验确认失败。修正后的短验证为新输入、新审批，无歧义重试 |
| 8 关闭和重开 | 修正后的验证经过三个独立控制进程。23:05:30 接受，23:05:32 放行，23:05:51 退出 0 | 关闭了本地界面和对应控制进程，未关闭 Windows 或重启服务器 |
| 9 状态核对与增量读取 | 重开后同一部署、Run、Attempt、输入和游标。现场观测 stdout 分段增加，最后一次取回完成双流和指标哈希核验 | 未在实机注入重复发送、进程身份冲突或取消 |
| 10 结果与追溯 | 远端检查点仅元数据。导出已核验指标，界面读取 12 轮真实训练记录 | 不能根据文件名恢复训练，也没有验证远端模型内容 |

**后续版本复核**　针对同一组九次真实实验，安装版在阻断传输的条件下重新打开工作台。
先前有过期缓存时核对三台的历史存储、四个前缀、设备和启动时间。随后在
2026-12-19 03:33 UTC，批量刷新经一次界面确认，三个独立请求均遇到建连超时。
工作台没有把原有实验改判为失败。`541a139` 的浏览器复核确认三台身份待核实，
设备观测全部隐藏，按原部署、环境和执行模式列出六组独立启动回执。
`5c8a195` 的安装版再以 34 次本机类型化请求核对三份模板、九次实验、
语音验证 6 条曲线共 72 个点、8 × 8 混淆矩阵、三份已核验输出和两次输入间
2 个文件修改、1 个文件未变。确认后生成一份检查点私有位置记录，回读原部署、
提交、文件身份与 936583 B 大小。远端文件读取为零，账本中没有新增计划、实验或
SSH 调用。没有声称后续每个界面版本都重新提交过实机任务。

## 需求到证据

下表中 `research_X` 表示 `tests/test_research_X.py`，`workbench_X` 表示
`tests/test_workbench_X.py`。T0–T5 含义见[验收层级](../../06-qualification.md)。
没有注明现场的故障项均在临时控制根和受控传输中执行。

| 需求 / 判据 | 自动化证据 | 能证明的范围与保留项 |
|---|---|---|
| R01–R03、R19、R25 / Q01–Q03、Q11、Q26 | `research_access`、`research_trust`、`research_bindings`、`research_survey`、`research_storage` | 权限范围、两路留证、信任文件与凭据别名冲突、路径分量和显式协作例外。T3/T4 有真实身份绑定、现场超时和只读元数据，不含实机更换主机公钥 |
| R04、R05、R07、R28 / Q04–Q06、Q17、Q27 | `research_protocol`、`research_control`、`research_actions`、`research_fences`、`research_recovery` | 回放、发送围栏、重复与丢确认、保留占用、隔离后同一尝试恢复。现场有真实进程重开和取回。无法证明投递恰好一次，未知状态保留 |
| R06 / Q07–Q08 | `research_worker`、`research_control`、`workbench_http` | Linux 本机直接子进程、身份核对、信号与退出分离，浏览器取消竞态。实机没有为验证而取消实验，未验证远端重启 |
| R08、R23–R24、R31 / Q09–Q11、Q21–Q23 | `research_inputs`、`research_selection`、`research_provenance`、`research_source_review`、`research_configuration`、`research_registration` | 选择、摘要、冻结、源变化、私有配置更新、旧批准失效与原快照取用。T3/T4 包含独立 Python 入口和远端只读输入 |
| R09–R10 / Q12、Q27、Q31 | `research_segments`、`research_logbook`、`research_reading`、`research_capacity`、`research_exports`、`research_locations` | 有界续读、UTF-8 跨界、偏移、截断、写入失败、重读冲突和独占导出。现场 26 项校验完成。16 MiB 产物与 64 MiB 读取测试为本机范围 |
| R11–R12、R25 / Q14–Q15、Q23–Q24 | `research_survey`、`research_worker`、`research_launch_view`、`research_inputs` | 仅已有外部前缀、指定库和批准输入，启动核对解释器、导入和真实 CUDA。目录身份不代表模型权重内容。R26 缓存、Q13 现场构建和 E4 不在本轮 |
| R13–R14 / Q16–Q17、Q25 | `research_gpu_choices`、`research_budget`、`research_limits`、`research_queue_counts`、`research_drafts` | 两次实机双候选分别落在 B、C。过期、显存变化、竞争、重复申请、修订和撤回经受控验证。无独占抢卡、自动派发、后台重试或多机训练 |
| R15、R20 / Q02、Q18、Q21 | `workbench_http`、`workbench_observations`、`workbench_reopen`、`research_concurrent_views`、`research_offline_history`、`research_expiry` | 回环认证、Origin、会话、交互重开、只读快照、状态到期、身份隔离。T3/T4 由 Windows 发起，Linux 的界面后端为本机测试 |
| R15、R29 / Q18、Q29 | `research_comparison`、`research_measurements`、`research_templates`、`research_reporting`、`research_tensorboard` | 只在必要条件一致时求差。样本数、划分、来源或数据绑定不一致时保留警告。支持 2–4 次实验比较和单个 argv 位置的 2–6 组预览。无自动排名或自动启动 |
| R16 / Q19 | `test_agent_briefs.py`、`test_agent_stdio.py`、[本地 Codex 检查](../../../tools/check-codex.py) | 仅单份限时摘要和两个只读工具。互通用合成摘要，没有把现场记录交给模型或配置常驻服务 |
| R20、R21 / Q30 | `research_cli`、`research_verification`、`research_usage`、`research_onboarding`、`test_local_installer.py` | 离线自检、审计对应、可归档报告、留存清点和原根重开。未验证整个控制根跨机恢复，不提供无人值守清理 |

### 本机验证中发现的问题

- Linux 受控接收端曾发生回环超时，Windows 和 Linux 拒绝未读完的请求也出现过连接重置。
  调整超时与有界关闭顺序。复测包括 100 次本机重启、Windows 880 次和 Linux
  1320 次拒绝请求。没有放宽身份或来源检查。
- 删除合成预留曾使旧草稿重新出现。增加预留、状态和撤回记录与审计的相互核对，
  数据缺失时停止，不根据摘要伪造执行回执。已初始化的研究台账允许浏览已提交状态，
  测试在另一个持有写锁的事务下通过 HTTP 读取。此前相同用例超时。
- 原环境时间曾误取控制端的批准时间。改用 Runner 的 `ready` 事件，复核四个实际
  前缀，时间差分别为 5、12、14、11 秒。另列 `spawn`、`started` 和退出时间。
- 64 MiB 合成结果导出改用分段复核和独占发布。首次导出的 Python 跟踪分配峰值从
  139092154 B 降到 1160613 B。该值不包含所有进程和操作系统缓存。容量测试不代表实机吞吐。

## 可选的本机分析

四组私有报告覆盖九个不同 Run，另含一次单独列出的验证。用独立安装的
TensorBoard 2.22.0 事件读取器核对 CSV 和事件文件。含重复展示共 9 个事件文件、
145 个采样步和 394 个标量。去重后的 8 个成功实验共 133 步、322 个标量。
失败记录没有虚构分数。只生成新的标量事件，不上传、启动服务或导入任意远端事件文件。
[事件导出约定](../../adr/0022-local-tensorboard.md)与[只读 Agent 接口](../../24-local-agent.md)
均为可选范围，Python 应用安装不依赖 TensorBoard、Node 或模型客户端。

## 后续顺序

1. 优先由操作者核对外部覆盖网和原主机信任，走原通道 P01 有效巡检，再刷新硬件和环境。
2. 要运行现有项目的完整模型，需补齐权重清单和内容证据，复核模型代码、数据边界、
   多进程行为与预算。不能由本轮小型独立基线推断完整项目已合格。
3. 需要更长训练、调度服务、跨机检查点恢复、分布式训练或远端清理时，逐项另定契约、
   测试和权限。当前没有开放 P08、P09 或通用 Agent 执行权。
