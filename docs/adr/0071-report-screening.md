# ADR-0071 · 从封存的参数网格筛选复验候选

状态 proposed，dev17。沿用 [0063](0063-paired-report.md) 的直接训练资格和
[0059](0059-offline-maintenance.md) 的封存报告。现有均值可能基于不同种子，
两两配对也不能保证多档学习率用的是同一组种子。拟提供统一的筛选和复验预览。

## 输入与读取

仅本机操作员使用。controller/1，local-cpu，8008，功能标志 report-screening-1。
新只读动作 `report-screen` 接受 `report,epochs,metric,top`，可选 `seeds`。
目标轮数 1–200。val_loss 从小到大，accuracy、f1 或 uar 从大到小。
top 取 1–4，指希望保留的前几档。seeds 为下一批 1–8 个互异的整数，范围 0–999999。
不接收路径、脚本、请求键、来源 ID 列表或使用者指定的指标方向。
只在经核验的单份封存报告中选取目标轮数的全部学习率。沿用报告的训练程序、评测集、
计数和最终轮定义。任何两个可用直接训练的运行时证明不同即拒绝，不挑选多数环境。

按记录中的学习率和种子生成矩阵。每个格子为原任务引用、种子、最终值及排除原因。
未选入报告的组合记为 ABSENT。未成功、续算和缺少运行时证明的记录遵循 0063。
仅在每档都有有效记录的共同种子上计算各档均值和样本标准差。其他轮数只计数量。
n 是共同种子数，missing 是种子并集减 n。无共同样本时均值为空，n 小于 2 时标准差为空。
不足两档或不足两个共同种子不排名。采用竞赛排名，均值完全相等时并列，按学习率
升序展示。截止位并列全部保留，超出网格上限不自动截去任何并列项。

## 响应与上限

响应为 screen，含 format、report、report_sha256、input_sha256、project、source、
runtime、epochs、metric、direction、top、seeds（原并集）、used_seeds、n、missing、
groups、ignored、warnings、blocker、proposal、evidence。groups 每项有
rate、rank、mean、stdev、selected、values，每个值含 seed、task、value、reason。
evidence 为除自身外的规范响应内容摘要，绑定选择、来源和建议。另存再次筛选时的
输入种子 replication_seeds，以便解释被拒绝的建议。CLI 使用同名命令和长选项。

- SCREEN_GROUPS、SCREEN_SEEDS 分别表示学习率或共同种子不足。
  SCREEN_RUNTIME 表示与当前内置程序或解释器不符，仍允许查看封存值。
- SCREEN_NEW_SEEDS 表示尚未指定复验种子。SCREEN_REUSED 表示与报告中任一轮次的种子重合。
  SCREEN_GRID 表示并列项或组合超过既有 4 档、16 项限制。以上情形均无 proposal。
- 警告 INCOMPLETE、SINGLE_SEED、NO_PAIRS、TIED_CUTOFF、IGNORED_EPOCHS 和
  SELECTION_BIAS 提醒样本、并列、选择及多重比较局限。只有探索性排序，
  不能当作独立数据集、统计显著性、测试集排名或训练收益承诺。
- 参数错误 INVALID_REQUEST、INVALID_GRID，混合运行时 PAIRED_RUNTIME_MISMATCH，
  缺报告 UNKNOWN_REPORT，证据冲突 REPORT_CHANGED。无新错误权限。

允许时 proposal 仅含 project、seeds、rates、epochs、priority（5）。复验只保证种子未在
该报告里出现。操作员复核后另用普通 draft 创建独立实验，单独批准和入队。原报告、
页内筛选和新实验不建立持久关联，复验前应单独留存证据摘要和参数。
不新增持久写入、授予旧 MCP 角色新权限或触发后台运行。不改变 Runner、外部依赖或
自动迁移。与 dev16 切换同一合成根须先停机，旧应用不提供新操作。
