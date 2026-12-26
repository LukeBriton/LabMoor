# P08 · dev11 与 dev12 共用 8005

2026-12-26 UTC，本机核对 [ADR-0066](../../adr/0066-local-maintenance-center.md)
提出的安装与控制边界。两版均使用 `controller/1`、`local-cpu`、8005。
数据库版本可以相同，应用版本和构建摘要仍需分别核对。使用原应用停机并备份后
才切换。手动切换保留原根上的未消费审批、未撤销授权、排队工作和历史请求。
换到新根恢复时，这些权限、待办与回执的处理见[停机维护指南](../../30-controller-backup.md)。

## 条件与结果

[升级验证工具](../../../tools/check-controller-upgrade.py)使用真实本机回环服务和
独立临时安装。每次把当次 dev12 源码复制到私有临时目录运行，防止并行开发中的后续
文件更新影响同一轮核对。不同轮的源码副本可能不同。没有连接包索引、生产根或远程主机。
安装校验项目包含旧版 wheel 固定摘要，所有实验和指标文件均为合成数据。

- Windows Python 3.13.7 与非 root WSL Ubuntu 24.04 Python 3.12.3 上，
  从实际 dev11 安装切至 dev12 源码，并以原 dev11 命令行读取由 dev12 恢复的新根，
  两端均通过。WSL 使用一次性 venv 与本地已有的 pip 25.2 wheel。
- dev11 用 `fe8d803` 的 `labmoor-0.1.0.dev11-py3-none-any.whl`，
  SHA-256 为 `950c99dc76302f79d0849072b82094a8b7022d516b445598ae5d8e1282ce20d4`。
  原根由 dev11 创建，独立核对旧版导出的备份后才在该根运行 dev12。
- 另做八次跨 schema 回归。非 root WSL 将 dev7、dev8、dev9、dev10 分别迁移
  至固定 dev11 安装包，四次通过。Windows 将这四版分别迁移到 dev12 源码，
  四次通过。每次都验证双向拒绝直接启动不兼容根、两次停机恢复、报告再导出、
  任务与排程证据，以及五种指标文件状态。
- Windows 首轮检查在读取活动根文件时遇到 `PermissionError`。写者持有操作系统锁，
  使用中的锁文件不能假定可读。工具改为在线核对签名健康应答与最新事件，
  只在停机后比对整根文件摘要。Windows 和 WSL 均用修改后的工具复测通过。
- Windows 核对全部五个旧版本 wheel 的固定摘要，逐一拒绝 15 种同版或降级选择。
  另拒绝了含一个降级来源的混合选择、把 dev10 包当成 dev11 的错误输入。
  Ruff 格式、检查及 `git diff --check` 通过。

## 可观察的边界

| 需求子集 | 实际验证 |
|---|---|
| R17、R30 · 在线版本冲突 | dev11 运行且已暂停，dev12 的 `Center.overview()` 返回 `DIFFERENT_BUILD` 和空动作列表。尝试停止得到 `REVIEW_REQUIRED`。签名健康应答除查询时刻外一致，最新事件未变 |
| R17、R30 · 同版复核 | dev12 接手已停机的原根，维护中心可见停止动作。刷新一次后，使用旧审阅票据停止被拒绝，同一实例继续运行。dev11 已安装应用的 `--no-open` 检测到构建不同并退出，未增加配对文件 |
| R04、R21 · 同根切换 | 原暂缓任务保留，尚未因恢复进入阻断。按原请求键重读排程得到相同任务。execute 与限定单份审批的 submit 两份授权及其绑定保持原值。逐轮数据、检查点和已核验指标文件记录未改变 |
| R20、R21 · 独立恢复 | 活动根拒绝导出。停机后两次检查摘要、独立核验、全新目标预演、拒绝覆盖、实际恢复、新身份与启动后暂停。每次离线流程前后的源文件摘要相同。直接切换过程单独记录正常启停事件 |
| R17、R30 · 授权撤销 | 首次恢复撤销两份共享，两个未消费审批退回草稿，原排队工作被阻断。旧请求回执为空，重放原排程被拒绝。再次恢复保留授权记录，另撤销升级后新签的限定授权 |
| R15、R29 · 科研历史 | dev11 三轮训练另批续至五轮，dev12 另批续至七轮。核对原曲线前缀、不同任务与尝试、报告 JSON 和 CSV 字节、四次排程。原 dev11 命令行可在由 dev12 写入并停机恢复的副本上验证所有成功任务 |
| R15、R21 · 文件状态 | 先在 dev11 核验一份 CSV。dev12 另建待核验、接收中、暂停和已取消的文件。再次恢复后使用 dev11 启动该副本，确认一项已就绪、一项排队、两项暂停、一项已取消。原文件接收凭证相同。停机后再用 dev12 明确续传并核对原字节 |

源码检查通过试验报告构造维护中心，使用当前应用版本、构建、控制器身份和
64 个零作为 wheel 摘要占位。它只验证维护逻辑。使用已安装的 dev12 候选时，
工具改为读取经绑定验证的 `workbench.py --check` 报告，并要求构建冲突时
`--status` 仍可读，`--no-open` 与 `--stop` 均被拒绝。安装包级别须另行实测。
旧版启动器和显式 CLI 保留原权限，不能据此认为它们有新版的停机保护。
整个检查没有打开浏览器、触发 Tk 界面或使用现场权限。

## 重现

变量指向独立核对过的本地安装包及摘要。第一条使用当前源码作为后继，
第二条使用独立构建的后继安装包。

```powershell
python -I -B -X utf8 tools/check-controller-upgrade.py --dev11-wheel $Dev11Wheel
python -I -B -X utf8 tools/check-controller-upgrade.py --dev11-wheel $Dev11Wheel --candidate-wheel $Dev12Wheel --candidate-sha256 $Dev12Sha256
```

保留 8001 至 8004 各自的旧版检查。用 `--dev7-wheel`、`--dev8-wheel`、
`--dev9-wheel` 和 `--dev10-wheel` 选择其中一项或多项。以下分别重现向 dev11
安装包和当前源码的迁移。旧包摘要另见[指标文件升级记录](series-upgrade.md)及
[备份指南](../../30-controller-backup.md)。

```powershell
$Old = @("--dev7-wheel", $Dev7Wheel, "--dev8-wheel", $Dev8Wheel, "--dev9-wheel", $Dev9Wheel, "--dev10-wheel", $Dev10Wheel)
python -I -B -X utf8 tools/check-controller-upgrade.py @Old --candidate-wheel $Dev11Wheel --candidate-sha256 $Dev11Sha256
python -I -B -X utf8 tools/check-controller-upgrade.py @Old
```
