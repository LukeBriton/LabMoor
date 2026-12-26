# P05 · 导出恢复记录前的许可与调用检查

2026-12-26。起点 `de33030`。范围为 [ADR-0051](../../adr/0051-offline-settlement.md)
的导出前只读校验和摘要，保持 `records-1` 格式。`backup-check` 仍独立检查旧归档。

| 需求 | 本机验证 |
|---|---|
| R04、R07、R14 | `test_research_backup_settlement.py` 允许远端运行、提交未决、握手失败、未用许可、合法重复撤销、先开始后撤销的调用。未结束的本机调用继续阻止导出 |
| R20、R21 | `test_research_backup.py` 检查三处摘要和归档成员，不导出原始传输文件。独立核验已有备份不依赖当前调用记录是否齐全 |
| R23、R24、R28 | 预览与确认同查签发、许可范围、操作者、传输、撤销和 UTC 时序，破坏任何一侧不发布文件。测试包括备用连接、分段下载、128 次附加调用和较早记录遗失，检查查询次数恒定 |

修复前在临时根复现缺失调用、缺失许可、缺失传输或撤销审计、未来撤销、
空结果和非法结束时间仍可预览。对四个 `git archive` 历史副本（`f7cab0d`、
`17d3e66`、`aa38531`、`9b44f66`）各自使用隔离 Python 和合成记录生成备份。
本候选均能独立核验、再次预览、确认导出和核验。首个版本的四笔许可含五条撤销。
原根仅在只读快照中调用一致性检查，未撤销和未结束均为零，未创建或导出真实备份。

记录关闭不证明远端已停止。不防范同一账号恶意重建整套数据。未触发现场任务、
控制端切换或远端网络。旧包兼容结论限上述记录类型。等待维护者审阅。

## 验证命令和文件清单

- `python -m pytest -q tests/test_research_backup.py tests/test_research_backup_settlement.py`
  在 Windows Python 3.13.7 的独立临时目录通过 51 项、跳过 1 项 POSIX 用例，20.04 秒。
  从暂存快照导出，在本机 WSL Ubuntu 24.04 的非 root Python 3.12.3 通过 52 项，10.48 秒。
- `python -m ruff check .`、`python -m ruff format --check .`、`python -m mypy src`
  对暂存源码副本通过，格式覆盖 554 份文件、类型检查覆盖 176 份源码。`git diff --cached --check` 通过。
- 上批 `de33030` 的 9 份核销及准入测试已从该提交独立导出到同一本机 Linux 环境，
  232 项全部通过，74.41 秒。两次 Linux 验证使用既有依赖，与托管 CI 和现场作业分别记录。

以下为 `git status --short --branch --untracked-files=all`，本批仅含左栏已暂存路径。

```text
## main...origin/main
M  FILES.md
M  docs/23-research-workbench.md
A  docs/adr/0051-offline-settlement.md
M  docs/adr/README.md
A  docs/evidence/P05/offline-settlement.md
M  src/labmoor/research/backup.py
A  src/labmoor/research/backup_settlement.py
M  tests/test_research_backup.py
A  tests/test_research_backup_settlement.py
 M tests/test_research_storage_budget.py
?? docs/adr/0052-storage-identity.md
```
