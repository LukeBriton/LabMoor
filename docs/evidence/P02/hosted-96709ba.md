# P02-Q · 96709ba 托管验证与执行安全复核

2026-12-16，**awaiting qualification**。[唯一一次手动运行 49775380674](https://github.com/LukeBriton/LabMoor/actions/runs/49775380674) 结论为 failure。四项 pytest 和 lint 成功，四项格式检查失败。未重跑。另有[账户与政策阻断](gates.md)。未连接研究服务器。

## 受测对象

起始 `git status --short --branch --untracked-files=all` 仅有 `## main...origin/main`。维护者已推送。HEAD、origin/main 与 GitHub refs/heads/main 都是 `96709ba7e16641bcda80b856db6b6521ae6e0ea5`。逐个比较 git show HEAD 下的 32 个源码文件和工作树，按[本地工程记录](verification.md)复算 private.digest 为 `4db548c4b031489ad4837d524e62f7f7c1c7f9a6dbae89994bb82fdadbfb6c21`。现有 p02-wheel 安装目录下同一组模块逐字节匹配。

以完整 head_sha 及 workflow_dispatch 查重，GitHub 连接器和已有认证的 REST 查询均为零。再次核对激活的 Local scaffold checks、[受测工作流](https://github.com/LukeBriton/LabMoor/blob/96709ba7e16641bcda80b856db6b6521ae6e0ea5/.github/workflows/ci.yml) blob `880faee435ebfa0502cdc0f3ce9853e0034b1cc9` 及远端 main。仅发一次 POST actions/workflows/ci.yml/dispatches，ref=main，HTTP 204。运行时间 UTC 10:29:23 至 10:30:27。GET runs/49775380674、jobs 和四份日志核对 attempt=1、运行 head_sha、所有 job head_sha 和每项检出后 git log -1 --format=%H 的输出均为受测完整 SHA。事后匹配数为 1。未修改仓库设置、权限或工作流。

| 作业与镜像 | setup-python 解释器 | pytest 9.2.0，均收集 450 项 | 跳过原因 |
|---|---|---|---|
| [Windows 3.11](https://github.com/LukeBriton/LabMoor/actions/runs/49775380674/job/153344553084) · windows-2025-vs2026 20261213.340.1 | 3.11.9 | 439 通过，11 跳过，21.79 s | Linux 管道、目录描述符、9 项 LinuxRunner |
| [Windows 3.13](https://github.com/LukeBriton/LabMoor/actions/runs/49775380674/job/153344553574) · windows-2025-vs2026 20261207.335.1 | 3.13.17 | 439 通过，11 跳过，22.15 s | 同上 |
| [Ubuntu 3.11](https://github.com/LukeBriton/LabMoor/actions/runs/49775380674/job/153344553451) · ubuntu-26.04 20261129.15.1 | 3.11.18 | 449 通过，1 跳过，16.85 s | test_hosts.py:561 Windows 盘符 |
| [Ubuntu 3.13](https://github.com/LukeBriton/LabMoor/actions/runs/49775380674/job/153344553841) · ubuntu-26.04 20261129.15.1 | 3.13.18 | 449 通过，1 跳过，17.07 s | 同上 |

Ubuntu 两份日志均有 test_runner_linux.py 的 9 个通过标记，test_gpu.py 30 项和 test_inspection.py 31 项均通过，包含 P01 的 test_concurrent_pipe_limits 及 test_linux_metadata_links。按[实际边界](../../../tests/test_runner_linux.py)，pytest 在所选解释器中运行，交互和 SSH 被测试夹具替代，安装、固定入口和监督使用本机真实 Linux 进程。/bin/sh 执行固定命令，/usr/bin/python3 -I -S -B 运行安装器和包，程序使用 /usr/bin/python3 解析后的路径。新控制器测试单独使用 sys.executable。未改成模拟进程。

两项 Ubuntu 的系统 Python 版本依据[该构建的镜像清单](https://github.com/actions/runner-images/blob/ubuntu26/20261129.15/images/ubuntu/Ubuntu2604-Readme.md#L26)为 **3.14.4**，独立于工具缓存。清单生成器调用 [python --version](https://github.com/actions/runner-images/blob/ubuntu26/20261129.15/images/ubuntu/scripts/docs-gen/SoftwareReport.Common.psm1#L84-L88)。受测工作流和测试未单独打印 /usr/bin/python3 的解析路径与版本，故只记为镜像证据，不能声称作业内直接测得该补丁号。若需直接见证，下一次调度前另批采集系统解释器版本和真实路径。

## 可复现缺陷和最小修复

四项 Ruff 0.17.7 check 均通过，format --check 均在 docs/evidence/P02/gates.md:23:1 退出 1，另 118 个文件通过。**后续 python -m mypy src 和清单验证均为 skipped**，安装了 mypy 2.4.1 不代表已执行。之前本地 format 覆盖 116 个文件，漏掉后写的交接文档。对受测树执行 `python -I -m ruff format --check --diff .` 复现同一问题。格式器要在 import 后插入空行，将 134 字节脚本的 SHA-256 改为 `cbf2ee462c907d3cc68345f6d7e2fa37c09b19856a616920eb8826ba6a903c6f`。

仅将固定字节样本的 Markdown 围栏从 python 改为 text，保留原始 LF、末行换行和指定摘要。新增 test_qualification_script_bytes 以原始字节核对标记、长度、声明与摘要。该仓库文档不随 sdist 分发，测试仅在缺少该文档的解包发行源中显式跳过。未变更 Runner、CLI、生产协议、依赖、既有集成用例或 CI 规则。新提交仍要单独授权推送和验证，不能以旧运行或本机结果代替。

## 安全契约复核

对照[原需求和用例映射](README.md)及[协议候选](../../03-protocol.md)，本轮未发现需要变更生产实现的可复现兼容性故障。下表是代码与受测用例复核，不提供现场授权。

| 需求 | 代码与证据 |
|---|---|
| R04、R07、R23 · Q05、Q21、Q23 | [ledger.consume](../../../src/labmoor/execution/ledger.py) 在 BEGIN IMMEDIATE 内核对预览、过期、操作者和重复计划，单行保存批准、Run、Attempt 和绑定。提交前已提交数据库事务，重复 apply 不进派发路径。并发、回滚、丢失确认与新控制器测试通过 |
| R04、R05 · Q04–Q06 | [runtime.submit](../../../src/labmoor/execution/runtime.py) 独占 mkdir，先同步父目录，accepted 临时文件落盘并替换、同步目录后才 launch。并发重复走原回执，残缺目录拒绝重建。accepted 不等于 started。七个故障边界为注入，实际四路并发与脱离会话在 Ubuntu 通过 |
| R02、R07、R19、R20 · Q03、Q08、Q21 | [控制器](../../../src/labmoor/execution/controller.py) 每次核对同一主机与原绑定，调用[隔离 OpenSSH](../../../src/labmoor/transport.py)，严格验钥、无代理转发或自动换路。交互确认依赖本人终端。观测、执行、取消意图独立，失联保留证据。重启控制器实测，boot 变化仅注入 |
| R06 · Q07 | [监督者](../../../src/labmoor/execution/supervisor.py) 读取独占标记，再验证提交、随机凭据、boot、UID、启动计数、父子关系与未回收的子进程。只向自己的直接子进程发信号，升级前重新验证。匹配信号与 wait 结果才可判取消。正常退出与超时升级测试均通过 |
| R05、R21、R28 · Q04、Q27 | 协议 stdout 与程序双管道分离，限额后继续排空。按 Attempt 和顺序校验整段事件，[重放器](../../../src/labmoor/execution/evidence.py)拒绝缺口和异常退出证据，ledger.record 拒绝改写旧前缀和终态。日志读取和退出独立 |

同 UID 可访问同一目录和控制标记，无法确认是谁发起取消。操作员必须在本机交互确认，P01 许可不授予执行权。普通程序可使用账户已有权限，Runner 不提供安全沙箱、进程树控制或 CPU、GPU、内存和磁盘硬配额。期限触发经核验的信号策略。存储失败、监督者消失或启动与身份持久化之间的中断可能留下 UNKNOWN 或仍运行的程序。不能保证任意故障下恰好一次或彻底清理。

## 修复后的本机证据

Windows 10 19045，Python 3.13.7，pytest 9.2.0，Ruff 0.17.7，mypy 2.4.1。命令在仓库根目录执行。

```powershell
$python = (Resolve-Path '.venv/p00q-dev/Scripts/python.exe').Path
& $python -I -B -m pytest -q -rs --tb=short
& $python -I -m ruff check .
& $python -I -m ruff format --check .
& $python -I -B -m mypy --strict src
& $python -I -B -m mypy --strict --platform linux src
& $python -I -B -m labmoor validate examples/experiment.toml --json
& .\.venv\p02-wheel\Scripts\labmoor.exe runner bundle --json
```

工作树 440 项和 3 子测试通过，11 项跳过（同上 Windows 原因），19.93 秒。两组严格类型检查各 32 个生产文件通过。清单返回 execution=not_submitted。原安装版与本地重算的包一致。无新构建、研究主机操作或真实终端授权。只对[预检草案](preflight.py)做语法、调用范围和固定 POSIX 引号往返检查，未发出探针。后续按[门槛](gates.md)暂停。

最后写完文档后再查 Ruff lint、format（121 个文件）及定向字节回归，均通过。[索引和文档脚本](../P01/gb-verification.md)核对 133 个文件、31 个需求、32 个用例和 21 个固定版本通过。git diff --check、git diff --cached --check 以及 git diff --exit-code 96709ba -- src .github pyproject.toml docs/evidence/P01 tests/test_runner_linux.py 均通过。

本次授权仅含一次托管调度和后续本地提交。改动限 FILES.md、docs/status.md、docs/evidence/P02/gates.md、本文、docs/evidence/P02/preflight.py 和 tests/test_execution.py。未推送修正、重复调度或进入 P03。工作树最终状态和本地提交 SHA 见交接消息。
