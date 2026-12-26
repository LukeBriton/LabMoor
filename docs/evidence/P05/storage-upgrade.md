# P05 · 旧预算台账升级复现

2026-12-26。本机候选，旧版 `9cbd498`，候选源码 `0af38aa`。
验证[节点存储预算](../../23-research-workbench.md#节点存储预算)能恢复长期实验的
合理余额，同时保留无法确定结果的提交。只使用测试对端。无真实训练、外部连接、
现有控制根写入、远端安装或清理。

## 复现方法

从包含旧提交的本地仓库，以安装了项目测试依赖的 Python 运行
[storage_upgrade.py](storage_upgrade.py)。脚本以本地 `git archive` 读取原版，
不接受用户目录参数。两个独立进程分别导入原版与候选版，确认各自导入位置。
两次运行使用独立的临时控制根。夹具禁止网络连接与子进程启动，
模拟部署、提交与状态回复，使用真实本机计划、批准、计费及审计代码。

```powershell
python -I -B -X utf8 docs/evidence/P05/storage_upgrade.py
```

先建立一项已确认未发送的记录，再为 25 次模拟提交分别声明两路各 61 MiB 日志和
16 MiB 产物。计入工作区 64 MiB、元数据 1 MiB 和小型源码。第一组全部成功，
第二组最后一次提交未收到回复。旧版余额同为 46,982,681 字节，约 44.8 MiB。
即使下一项实验只申请每路 1 字节的日志和 1 字节的产物，也会遇到 `STORAGE_BUDGET`。

## 观测值

Windows CPython 3.13.7 和本机 WSL Ubuntu 24.04 普通用户 CPython 3.12.3 的输出一致。
WSL 由隔离解释器的父进程显式加入本机已存在的 pytest 目录后运行原脚本。
以下各项单位均为字节，按旧版历史重新核算，未执行任何现场测量。

| 合成状态 | 原声明与部署 | 当前占用 | 其中在途 | 默认余额 |
|---|---:|---:|---:|---:|
| 25 项成功 | 5,321,726,439 | 1,704,139,689 | 0 | 105,670,042,711 |
| 24 项成功，1 项提交失联 | 5,321,726,439 | 1,848,843,159 | 212,861,420 | 105,525,339,241 |

| 需求 | 观测结果 |
|---|---|
| R01、R02、R20 | 原版和候选版的离线完整性检查均通过。候选首次读取前后 SQLite 文件逐字节相同。未连接真实主机 |
| R04、R07、R14 | 已确认未发送的作业不占用。提交失联时仍计入完整申请，重投原调用报 `RECONCILE_FIRST` |
| R13、R19、R23 | 独立新计划按默认 100 GiB、显式 5 GiB、显式 1 GiB 和重置后的 100 GiB 分别预览，就绪、就绪、阻断、就绪。每次修改先预览再确认 |
| R21、R24 | 每组的 26 份原 Run 标识、摘要与正文完全不变。重置后计费明细、在途和余额均与最初候选查询一致 |

初次手工跨版本复现曾在 Windows 上使用同一临时目录的两种路径写法。
原记录绑定的控制根字符串不同，26 份记录均报 `APPROVAL_RECORD`。
已确认两个路径指向同一目录，改为从开始就向两进程传入同一绝对路径后通过。
保留原批准校验，未改写台账。操作说明见[切换清单](../../26-version-coexistence.md#操作员切换清单)。

此处只验证本机预览和账本读取。真实作业的文件大小、检查点、缓存和站点配额各不相同。
在途为零也不能据此推算节点空闲量，现场恢复需另外核对原尝试。

## 配套检查和清单

`python -m ruff check .`、`python -m ruff format --check .`、`python -m mypy src`
在独立暂存树通过，分别覆盖项目、566 份待格式检查的文件与 176 份源码。检查本轮涉及的
25 份 Markdown 文档，331 个本地链接的文件和章节均可定位。`git diff --cached --check` 通过。
离线执行 `python -m build --no-isolation` 复建源码包与 wheel，核对 204 个包文件、
217 项 RECORD、固定归档与示例。使用解包代码复跑[计划核算记录](plan-replay.md)
列出的八份文件，214 项全部通过，用时 145.02 秒。此次构建未安装或分发。

以下为 `git status --short --branch --untracked-files=all`。

```text
## main...origin/main
M  FILES.md
M  README.md
M  docs/01-requirements.md
M  docs/03-protocol.md
M  docs/26-version-coexistence.md
A  docs/evidence/P05/storage-upgrade.md
A  docs/evidence/P05/storage_upgrade.py
M  docs/glossary.md
```
