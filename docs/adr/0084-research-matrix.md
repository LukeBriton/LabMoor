# ADR 0084 · 从冻结草稿准备参数与重复试验矩阵

状态 proposed，2026-12-27 UTC，dev25 研究工作台 v1 操作员功能。

## 需求和边界

一次只改变一个位置无法表达同一学习率在三个随机种子下的重复实验。重新读源目录还会
引入训练代码变化。允许研究者从已保存、未关闭、未使用的离线草稿审阅一个小矩阵。
只读取已冻结的文件，保留基线、环境名、项目登记、引用、参数顺序和资源申请。不能选
设备、创建运行、审批、占用、分派、同步、恢复旧授权或联机观测。旧版单参数入口不变。
不新增依赖、表、网络服务、远端协议、Agent 能力、Runner 文件或后台任务。

## 操作员接口

- CLI `research matrix --plan UUID --confirm SHA --position N --value V --value V2
  --axis seed --unit-position M --unit 17 --unit 43` 默认仅预览，另加 `--save SHA`
  才保存。`research matrix-view --matrix SHA` 逐项回查。
- 研究工作台 `matrix-preview` 严格接收 `plan confirm position values axis unit_position units`，
  `matrix-save` 另收 `review`，`matrix-view` 只收 `matrix`。核心 `matrix.preview(home, spec)`、
  `matrix.save(home, spec, review)`、`matrix.view(home, matrix)` 和上述操作返回同一对象。
  CLI 返回 `{"matrix": 对象}`。无批量发布或执行接口。
- `position` 和 `unit_position` 是从 1 开始、不同的 argv 值位置，不含入口。原值和新值
  都需合规。`values` 为 2 至 4 项正十进制数或简短 ASCII 类别，`units` 为 2 至 4 个
  不重复的十进制整数串 0 至 999999，无多余前导零。`axis` 为 `seed` 或 `fold`。
  数字允许科学计数法，长度最多 32，非零数的首位十进制指数在 -100 到 100，
  相同数值的不同拼写按重复拒绝。类别以英文字母起始，其后仅字母、数字或下划线，
  不接受 NaN、Inf、Infinity。项目私有词过滤继续适用。程序不解析任意项目的训练脚本，
  由研究者确认位置确为该语义，特别检查输出是否在每个 Run 内独立。
- 返回 `id saved parent confirm snapshot position values axis unit_position units count settings
  rows`。`settings` 为原始草稿经过工作台过滤后的设置，含每项的资源申请和时限，
  `seconds=0` 为未设上限。`rows` 按 values 外层、units 内层枚举 4 至 16 项。每项含
  `index value unit argv input draft current confirm phase run attempt`，序号从 1 开始。
  预览行有确定的 `draft` 标识，`phase=PREVIEW`，其余未发生的标识为 null。
  保存后 `current` 和行内 `confirm` 指向沿关闭记录得到的最后计划，`phase` 为
  `DRAFT`（原离线草稿）、`REPLANNED`（另行评估）、`WITHDRAWN` 或原 Run 的台账阶段。
  `run attempt` 仅在确有运行记录时提供。过期、能否执行、剩余资源以逐项打开后的
  权威复核为准。历史对象不携带执行凭据或可提交的计划体。

## 保存、回执和长期兼容

预览只用既有台账只读连接，核对冻结文件和当前登记。`id` 是带版本的规范意图摘要，
绑定基线、设置和快照摘要、位置、轴、原样有序取值。参数位置和顺序也是审阅内容。
保存时重新验证并比对摘要，同一 writer 下一个事务保存全部 `draft_version=1` 草稿及
原有审计。原草稿保留。每项计划号按矩阵摘要与序号确定，Run 和 Attempt 仍各自独立。
重复保存先核对已存在的完整矩阵，返回原历史，即便成员或父草稿已撤回。缺行、身份、
来源、审计或关闭链冲突都拒绝整批，不能补发或覆盖。回执丢失先凭摘要查证。
相同输入若确需第二批，先单独保存新的基线草稿。

新增的 `matrix` 元数据只出现在原始离线成员，纳入原计划摘要。全库 `research verify`
检验每批完整性。重新评估沿 v1 的 `previous_plan` 和关闭历史关联，不随新合同传播
矩阵元数据。多次评估只跟踪原链，不自动纳入重试或另外创建的实验。旧客户端可逐项
读取、撤回和评估，不能解释组关系。研究根仍需停机备份后核对版本，合成根另行管理。
不导出项目私有位置、节点实名和隐藏字段。文件冻结、摘要和本地台账无法防御有权限
改写全部历史的同一账号。旧客户端及损坏账本通过仅含合成数据的隔离夹具复核。
