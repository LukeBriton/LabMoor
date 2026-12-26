# 指标曲线比较的命令行核验

2026-12-26 UTC。基于 `2d16e67` 的 dev14 开发树，controller/1、local-cpu、8006。
范围为 [ADR-0068](../../adr/0068-measurement-comparison.md) 的命令行与本机签名服务，
使用[指标资料](../../32-local-measurements.md)导入和[停机备份](../../30-controller-backup.md)。

## 实测

Windows Python 3.13.7 和非 root WSL Ubuntu 24.04 Python 3.12 均通过
**20 项定向测试**，包含 5 项比较 CLI 用例和 15 项既有资料 CLI 回归。
两端另行运行 `tools/check-alignment.py --source`，均完成两项资料核验、八行比对、
三项有效差值和恢复前后两次完整导出核对。

| 场景 | 观察结果 |
|---|---|
| 明确选择与确认 | 服务暂停时接收 CSV 与 JSONL，均为 QUEUED 时不允许比较。READY 后先取得预览，未传 `--reviewed` 不能分页或导出。变更指标或交换方向后旧摘要失效，导出还须提供完整 evidence，拒绝附加路径、项目、请求键或权限 |
| 独立逐行复核 | 基线片段 1、候选片段 63，各取 val 拆分的 F1。两侧均七行、五个值。并集八行，可比三行、仅基线两行、仅候选两行、双方无值一行。步号 2 只有候选的零值，步号 3 两侧都有行但都缺 F1。每个行号、字节偏移和长度均与原件相符，覆盖 CRLF、LF、末行无换行 |
| 数值与边界 | 候选减基线。步号 0 和 9007199254740991 并列最高 +0.25，取首项。最低为步号 9 的 −0.375。另以 samples 核对差值 −9007199254740991 仍为整数。同一文件可用不同片段，无共同步号时不自动平移，极值与最后差值均为 null |
| 游标与抽样 | 首条 `next=0` 可续读。同一空档中，`--from-step 4` 跳至实际步号 7，`--after` 只接受已记录步号，两者互斥。另用 129 行验证图表取样后仍可定位步号 103 的极值，20、100、9 行三页与完整 JSON、CSV 一致 |
| R16 授权 | 有效的 read、prepare、execute、submit、report 角色均未见操作员专属 features。即使给出正确选择与摘要，受托签名请求仍返回 PERMISSION_DENIED。进程内 MCP 会话未列出对应工具，调用返回 NOT_SHARED |
| R30 重开与恢复 | 原服务重开后实例改变，已有文件逐字节一致。停机备份含两项 READY 原件，预演不创建目标根，恢复到新暂停根后旧授权撤销，导出目录未随备份复制。未恢复调度即可重新生成完全相同的文件 |
| 导出冲突 | 脚本根据手工核对的行与原始字节独立构造 JSON 和 11 列 CRLF CSV，复核摘要与实际文件。分别改动测试副本中的 CSV 和 JSON 后，重复导出均报 REPORT_FILE_CHANGED，冲突内容和配套文件保持原状 |

## 复验命令与边界

在仓库根执行。测试解释器需已有 pytest，核验脚本只依赖标准库及同目录的
`check-controller-series.py`。脚本要求显式选择 `--source` 或 `--require-wheel`，
并使用运行该脚本的解释器启动所有子命令。

```powershell
& $Python -I -B -m pytest -q -p no:cacheprovider tests/test_controller_alignment_cli.py tests/test_controller_series_cli.py
& $Python -I -B tools/check-alignment.py --source
```

```bash
python3.12 -B -m pytest -q -p no:cacheprovider tests/test_controller_alignment_cli.py tests/test_controller_series_cli.py
python3.12 -I -B tools/check-alignment.py --source
```

源码模式核对检出目录与服务版本、构建摘要。安装复验可运行
`python -I -B tools/check-alignment.py --require-wheel`，会检查包元数据、版本、
导入文件与当前环境前缀。Windows 可编辑安装按预期被拒绝。此处没有把源码结果计作安装包验证。
两份原件和两个控制根均为隔离临时夹具。本次未使用真实数据、已有控制根、外部网络、
远端计算或模型，也未核验浏览器展示或跨版本迁移。比较值本身无法证明两次训练的计数含义相同。
