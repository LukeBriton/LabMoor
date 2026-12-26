# 本机 CPU 控制器的停机备份和异地恢复

适用 [离线维护候选](adr/0059-offline-maintenance.md) dev8。仅处理
`controller/1`、`local-cpu` 根。SSH 研究台账、远端 Runner、原工作台和其他
项目仍按[共存指南](26-version-coexistence.md)管理。备份是含项目名称、合成训练
源码、指标、检查点和历史标识的私有明文文件。不要上传、提交或放进共享目录。

| 原根 | 直接启动 | dev8 停机导出 | dev8 恢复 |
|---|---|---|---|
| dev7，8001 | 仅 dev7 | 支持 | 新建 8002，保留历史 |
| dev8，8002 | 兼容的 dev8 | 支持 | 新建 8002，保留历史和报告 |
| 其他模式或未知 schema | 本流程拒绝 | 拒绝 | 拒绝 |

## 一次维护窗口

1. 确认原应用和控制器身份，安排好运行中的工作。暂停派发后仍可能有正在运行的任务。
   用原版本核对终态、停机并确认 `STOPPED`。仅关闭浏览器或处于 `PAUSED` 仍不能导出。
2. 准备操作者独享的本地目录。Windows 须按继承的 ACL 核对访问权，Unix 父目录须由
   当前用户拥有且不向组或其他用户开放。不要使用符号链接、联接点、硬链接、UNC
   或其他控制器和应用内部的路径。归档文件和恢复目标必须原先不存在。
3. 使用已核对的 dev8 运行维护命令。可先按[隔离安装步骤](27-local-controller.md)
   将 dev8 安装到全新应用并初始化空的练习根。维护命令逐次指定真实操作目标，
   不会改写应用绑定。以下 PowerShell 示例中的相对路径须替换为本次批准的隔离路径。

```powershell
$Old = ".\PreviousApp\Scripts\python.exe"
$New = ".\CandidateApp\Scripts\python.exe"
$Root = ".\PreviousController"
$File = ".\Private\study.lmb"
$Target = ".\Private\RecoveredController"
& $Old -I -B -m labmoor controller --home $Root status
# 仅在原服务在线且确认可停机时执行下一行。
& $Old -I -B -m labmoor controller --home $Root stop
& $Old -I -B -m labmoor controller --home $Root status
& $New -I -B -m labmoor controller --home $Root backup --output $File
```

单独保管成功结果中的 `sha256`、`schema`、`controller_tag` 和 `counts`。
核对约定来源后再输入完整的 64 位小写摘要。仅根据待恢复文件重新计算的摘要
不能证明它来自可信的原控制器。任一步返回非零均应停止并核对原因。

```powershell
$Pin = Read-Host "Reviewed archive SHA-256"
& $New -I -B -m labmoor controller verify-backup --file $File --sha256 $Pin
& $New -I -B -m labmoor controller --home $Target restore --file $File --sha256 $Pin --dry-run
```

`verify-backup` 不需要原控制器。预演会在临时目录创建新身份、执行所需的 schema
升级、撤销与审计，再清理临时目录。核对 `source_controller_tag`、`source_schema`、
`counts`、`blocked`、`reset_approvals` 和 `revoked`。预演不会留下目标。
确认后单独运行恢复，再核对新根。受信 Linux 环境用相应应用的 `bin/python` 执行
相同的 `-I -B -m labmoor` 参数。

```powershell
& $New -I -B -m labmoor controller --home $Target restore --file $File --sha256 $Pin
& $New -I -B -m labmoor controller --home $Target doctor
& $New -I -B -m labmoor controller --home $Target start
& $New -I -B -m labmoor controller --home $Target tasks
& $New -I -B -m labmoor controller --home $Target plans
& $New -I -B -m labmoor controller --home $Target stop
```

要把启动器绑定到恢复结果，使用已独立核对的 dev8 wheel 和全新应用目录，
传入恢复成功结果的 **新** 16 位 `controller_tag`。沿用[安装检查](27-local-controller.md)
的 `--local-cpu --expect-controller`，不要使用 `--initialize` 或编辑原绑定。
恢复、启动和恢复派发分别需要显式操作。先复核研究内容和权限再决定是否 `resume`。

## 恢复后的含义

- 服务停止，新根模式为 `PAUSED`。生成当前操作者的新身份和密钥。所有旧共享撤销，
  需要重新签发。配对、启动参数、锁、原始目录绑定、凭据及其指纹均不在包内。
  本机客户端的幂等请求缓存按控制器身份隔离。新根不继承旧响应，不得盲目重放旧请求。
- 保留原计划、Run、Attempt、已消费审批、任务进度、事件和已保存报告。
  记录 `RESTORED` 事件及原控制器 ID、完整备份摘要。已核验的报告可重新导出
  JSON 和 CSV。此前的导出目录不会随包复制。
- 未消费的批准退回 `DRAFT`，待领取任务变为 `BLOCKED / RESTORED_REVIEW_REQUIRED`。
  已消费的计划不能再次消费。需要运行的工作须用当前受信程序和环境重新审查、批准。
  dev7 缺少运行环境证据，旧结果可核对，旧检查点不能直接续算。
  程序或环境不匹配时保留历史，另建当前版本的实验。恢复过程不执行包内源码。
- 原根仍保留原有权限、待办和历史。恢复后不要同时在两侧推进同一项研究。
  切回前先停新服务并单独保留新根的记录，再用原应用确认旧根状态。
  两侧历史不会自动合并。禁止手改版本号、覆盖还原或把新库交回旧写者。

## 文件与故障边界

`local-backup-1` 包含至多 16 KiB 的规范 JSON 清单和至多 128 MiB 的独立 SQLite
快照，不压缩。原数据库也受 128 MiB 限制。清单包含范围、完成标志、导出构建摘要、
UTC、来源身份、排除项、各类计数以及快照字节数和摘要。只按已知表结构复制逻辑行，
不复制空闲页。导出、独立核验、预演和恢复都需要私有临时空间，建议预留数倍库大小。

| 情形 | 应对 |
|---|---|
| `CONTROLLER_BUSY` | 核对原服务、运行记录和正常停机结果。残留实例、未结束任务或 SQLite 辅助文件需要原版本先处理。不要手动删锁或辅助文件 |
| `BACKUP_DIGEST`、`BACKUP_FORMAT`、`BACKUP_INVALID` 或审计错误 | 保留原件，从已核对的来源重新取得完整包和独立摘要 |
| `INCOMPATIBLE` | 核对应用和 schema，使用兼容的旧版停机，再用 dev8 离线导出 |
| `BACKUP_OVERLAP`、`ROOT_EXISTS`、`BACKUP_EXISTS` | 选择不重叠的新路径，保留已有内容 |
| `BACKUP_LIMIT`、`BACKUP_IO` | 核对大小、权限及空间，保留原库，确认后用新路径重试 |

持有协作写锁时只读原台账与配置。首次维护从未启动过的根时，锁机制可能创建
`research` 目录及空的 `writer.lock`。导出前检查原操作凭据与未撤销共享的指纹。
原库损伤、凭据不符或活动实例均应阻止导出。发布时独占新建目标，最后写入控制器
配置。若断电或写满导致路径已占用，保留现场并换新目录。协作锁无法抵御同账号
进程或管理员干预，离线摘要也不能证明备份之后没有发生新决策。

## 本地回归

- `python -B -m pytest -q tests/test_controller_backup.py` 在 Windows 36 项通过、
  1 项 Unix 专用检查跳过，非 root WSL 37 项通过。覆盖审批消费、旧共享撤销、
  续算血缘、报告重导出、活动写者、未结束领取、异常清单、损坏台账、权限和路径冲突。
- `python -I -B tools/check-controller-upgrade.py --dev7-wheel <已核对的旧版wheel>`
  在 Windows 以实际 dev7 安装和 dev8 开发树通过。工具固定核对该 dev7 wheel 的
  SHA-256 `f5d839dac04642d8e3d8eedc145e8ba685d51ec59c277578327b683ae4851d9c`。
  旧库文件摘要保持一致，新旧版本双向拒绝直接启动，恢复后三轮指标和检查点相同，
  另行批准的新任务可完成。该检查使用真实临时本机服务，无生产根或研究服务器。
- 对正式构建的候选回归时，追加 `--candidate-wheel` 和
  `--candidate-sha256` 两项，工具会离线安装候选并另建绑定到恢复根的应用。
  需要含 pip 的开发 Python，所有安装、原根和目标均在一次性私有目录中。
