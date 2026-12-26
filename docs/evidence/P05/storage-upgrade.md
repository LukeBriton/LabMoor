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

## 节点与计划的临界值显示

接续 `b69fce1`。在合成节点页上，1,040 MiB 与上限 1 GiB 原先都显示成 1 GiB，
但页面同时提示超额 16 MiB。另有余额与申请只差一个字节、取整后看起来足够的情况。
现在保留后端所有判断，前端只调整格式。数值可安全精确表示时，临界值和缺口
使用整单位加零头字节或完整字节数。

| 需求 | 验证 |
|---|---|
| R13、R20 | Chromium 加载节点页，检查占用 1,040 MiB、上限 1 GiB、超额 16 MiB、基础缺口 81 MiB 加 4 字节。复核 390 像素宽页面，无横向溢出 |
| R14、R23 | 渲染放置候选，申请 65 MiB 加 4 字节、余额 65 MiB 加 3 字节，显示还差 1 字节。另检查比 100 GiB 少 1 字节的显示 |

`npm.cmd run build`、`npm.cmd test` 通过。Chromium 141.0.7390.37 完成桌面与移动
宽度流程，另在一次性测试控制根运行带截图的浏览器检查，复核节点页和超额提示。
`python -m ruff check .`、`python -m ruff format --check .` 和 `python -m mypy src`
在暂存树通过，检查了 566 份文件的格式和 176 份源码的类型。`git diff --cached --check` 通过。

本次只改浏览器格式、断言和文档。与[计划核算回归](plan-replay.md)相同的 Python 源码
已在 Windows 完整复跑，1,919 项通过，107 项跳过，118 个子测试通过，765.81 秒。
本轮采用支持长路径的临时目录清理，pytest 和包装器均返回 0。未将两轮数字相加。

最终静态资源随 `python -m build --no-isolation` 的源码包和 wheel 复核。204 个包文件
与源码一致，217 项 RECORD、七个归档和命令及八个示例均通过。解包后独立导入，
`pytest -q -o pythonpath=` 指定以下七份文件，51 项通过，22.80 秒。未安装或分发。
单位显示只影响浏览器，计划、台账、预算判断和原部署不变。

```text
tests/test_research_storage_breakdown.py
tests/test_research_measurement_scope.py
tests/test_research_plan_replay.py
tests/test_workbench_http.py
tests/test_workbench_observations.py
tests/test_capabilities.py
tests/test_research_views.py
```

本次 `git status --short --branch --untracked-files=all` 如下。

```text
## main...origin/main
M  docs/23-research-workbench.md
M  docs/evidence/P05/storage-upgrade.md
M  src/labmoor/workbench/static/common.js
M  src/labmoor/workbench/static/compose.js
M  src/labmoor/workbench/static/dashboard.js
M  tools/workbench-browser.mjs
```
