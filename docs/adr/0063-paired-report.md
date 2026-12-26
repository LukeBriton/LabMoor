# ADR-0063 · 历史报告内按种子配对

状态为 proposed，限 P08 本机合成实验 dev10。沿用 [0059](0059-offline-maintenance.md)
的 `local-report-1` 和 [0062](0062-controller-scheduling.md) 的本机控制根。
不改保存、报告 ID、JSON、CSV、备份、已有分组比较、SQLite 或训练程序。
新增操作只对操作者开放。旧根仍使用对应旧应用，旧服务没有此动作。新应用可对
经离线恢复的旧报告使用本操作，不授予旧客户端访问新根的权限。

## 选择

两组学习率的均值可能来自不同种子集合。研究者指定一份已封存报告、
一个目标轮次和两种不同学习率，用同一批种子逐对查看最后一轮的实际差值。
固定方向为候选减基线。只提供描述统计，没有显著性检验、因果推断或自动胜负判断。

- 服务在一次只读事务内校验报告内容、输入、保存事件和原始任务证据。只读取该快照，
  不调用训练，不从现有任务、当前解释器或安装源码补值。报告损坏、重复试验、来源、
  计划或曲线证据矛盾拒绝计算。没有原始任务运行时摘要的旧数据仍可阅读。
- 限同一项目、程序和目标轮次，种子精确相等。两侧都必须是直接训练并正常完成的
  独立任务，排除续算和运行环境未核验的记录。所选两组中有运行环境证明的直接成功
  任务如存在两种不同运行时，整项拒绝，包括单侧种子。不会挑选占比更高的环境。
- 范围只含报告中已记录的试验，不从计划网格推定未选中任务。种子总数以指定两组
  的并集为准。未成对的种子全部列出并逐侧说明。其他学习率和轮次的行单列，
  不用于推算缺失。没有配对也返回核对结果。每个配对只贡献一个最终差值。
- 对 `loss` 和 `val_loss` 使用自然对数单位 nat，差值为负表示候选损失较低。
  `accuracy`、`f1`、`uar` 的差值以比例表示，例如 +0.02 等于 +2 个百分点。
  取配对差值的算术平均和样本标准差，离均差平方和除以 n−1 再开方。n=0 时两者为 null，
  n=1 时只有标准差为 null。没有对缺失值进行补零、插值或取上一轮替代。

## controller/1

`report-paired` 只读，参数恰为 `report`、`epochs`、`baseline`、`candidate`。
报告 ID 为 32 位小写十六进制。轮次 1–200，两个学习率均为 1–1000 的千分数整数，
不能相等。不接受写请求键、路径、临时任务列表、代理权限或其他筛选条件。

返回 `paired` 对象，包含以下字段。

| 字段 | 含义 |
|---|---|
| format、report、report_sha256、input_sha256、project、source | 固定 `local-paired-1`、原报告 ID、原文件和输入的 SHA-256、登记 ID、训练程序摘要 |
| runtime、epochs、baseline、candidate、direction | 有资格的直接成功任务的共同运行时摘要，没有则 null。其余为请求的原值和固定 `candidate_minus_baseline` |
| total、n、missing | 选中种子的并集大小、配对数和排除种子数。total = n + missing |
| pairs | 按 seed 升序。每项含 seed、baseline、candidate、delta。两侧各有 task 和 point，point 为原最终轮的完整测量。delta 仅列五项指标的差值 |
| excluded | 按 seed 升序。每项含 seed、baseline、candidate。两侧各有 task、state、reason，缺位一侧的 task、state 为 null，合格一侧的 reason 为 null |
| ignored | 其他轮次或学习率的每一行，按任务 ID 升序列 task、seed、rate、epochs |
| metrics、definitions | 各指标的 mean、stdev 和原报告的测量定义 |
| warnings | 有排除项为 INCOMPLETE，只有一对追加 SINGLE_SEED，零对追加 NO_PAIRS |
| evidence | 去除 evidence 后对整个 paired 对象按 LabMoor 规范 JSON 编码计算 SHA-256。包含方向和两侧顺序，不含读取时间 |

排除原因依次判断。没有记录为 ABSENT。未成功则为原终态 CANCELLED、BLOCKED、
INTERRUPTED 或 FAILED。成功的续算为 CONTINUATION。直接成功而未留运行时为
RUNTIME_UNVERIFIED。该统计仅适用于当前快照的可配对种子。缺失较多时可见结果
可能偏向容易完成的任务，同一合成数据划分的多个种子也不能代表独立数据集。

参数不合规用 INVALID_REQUEST，受托角色用 PERMISSION_DENIED，报告未找到用
UNKNOWN_REPORT。指定轮次缺少任一学习率组用 PAIRED_GROUP_MISSING。两种已知
运行时混用为 PAIRED_RUNTIME_MISMATCH。快照证据矛盾用 REPORT_CHANGED。
不追加事件、不保存比较结果、不生成新报告，不扩大 MCP 的访问范围。
