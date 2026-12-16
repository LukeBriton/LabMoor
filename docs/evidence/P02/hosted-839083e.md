# P02-Q2 · 839083e 托管复验与共用账户评估

2026-12-16 · [修正后的运行 49780017772](https://github.com/LukeBriton/LabMoor/actions/runs/49780017772)四项成功。保留[上次四项格式失败](hosted-96709ba.md)和[原运行 49775380674](https://github.com/LukeBriton/LabMoor/actions/runs/49775380674)。**P02 仍为 awaiting qualification**。研究主机连接次数为零，下一步只申请 [p10 只读预检 A](gates.md)。

## 受测身份与实际日志

起始 `git status --short --branch --untracked-files=all` 只返回 `## main...origin/main`。本机 HEAD、origin/main 和 GitHub refs/heads/main 均为 `839083e18a087c396b56af5a3b63dc907f1ebf45`。本地与 GitHub 的[工作流](https://github.com/LukeBriton/LabMoor/blob/839083e18a087c396b56af5a3b63dc907f1ebf45/.github/workflows/ci.yml) blob 均为 `880faee435ebfa0502cdc0f3ce9853e0034b1cc9`。

按该完整 SHA 和 workflow_dispatch 在 GitHub 连接器及 REST 查重，均为 0。复核活动工作流和远端 main 后，向 actions/workflows/ci.yml/dispatches 发出一次 POST，ref=main，HTTP 204。UTC 10:55:05 至 10:56:14，attempt=1，事后匹配数 1。GET actions/runs/49780017772、jobs 和四份作业日志交叉核对，运行和各 job 的 head_sha 以及四次检出后的 `git log -1 --format=%H` 均为上述完整 SHA。无重复调度、设置或触发器变更。

| 作业日志 | setup-python | pytest 9.2.0，每项收集 451 | 跳过 |
|---|---|---|---|
| [Windows 3.11](https://github.com/LukeBriton/LabMoor/actions/runs/49780017772/job/153360555445) | 3.11.9 | 440 通过，11 跳过，21.29 s | Linux 管道、目录描述符、9 项 LinuxRunner |
| [Windows 3.13](https://github.com/LukeBriton/LabMoor/actions/runs/49780017772/job/153360555531) | 3.13.17 | 440 通过，11 跳过，20.00 s | 同上 |
| [Ubuntu 3.11](https://github.com/LukeBriton/LabMoor/actions/runs/49780017772/job/153360555564) | 3.11.18 | 450 通过，1 跳过，12.19 s | Windows 盘符 |
| [Ubuntu 3.13](https://github.com/LukeBriton/LabMoor/actions/runs/49780017772/job/153360554824) | 3.13.18 | 450 通过，1 跳过，14.47 s | Windows 盘符 |

镜像为 windows-2025-vs2026 20261207.335.1 与 ubuntu-26.04 20261129.15.1。两项 Ubuntu 日志中 [test_runner_linux.py](../../../tests/test_runner_linux.py) 各有 9 个通过标记，test_gpu.py 30 项和 test_inspection.py 31 项均通过，包括管道及目录描述符测试。Linux 用例使用本地真实进程和固定 POSIX 入口，替代 SSH 传输及交互确认。系统 /usr/bin/python3 的实际补丁号未单独输出，表中是 pytest 所用版本。

四份日志均确认 `python -m pytest` 后的步骤实际执行。Ruff 0.17.7 的 `python -m ruff check .` 成功，`python -m ruff format --check .` 覆盖 121 个文件且通过。mypy 2.4.1 的 `python -m mypy src` 按项目严格设置检查 32 个文件无问题。`python -m labmoor validate examples/experiment.toml --json` 均返回 ok=true、schema_version=1、execution=not_submitted。

## 生产代码和 Runner

`git diff --exit-code 96709ba 839083e -- src .github pyproject.toml docs/evidence/P01 tests/test_runner_linux.py` 返回 0。逐文件比较工作树、`git show 96709ba:<路径>` 和原 p02-wheel 安装目录。32 个模块字节均相同，按[原算法](verification.md)复算 private.digest 为 `4db548c4b031489ad4837d524e62f7f7c1c7f9a6dbae89994bb82fdadbfb6c21`。

工作树的 [bundle.installation()](../../../src/labmoor/execution/bundle.py) 与安装版解释器独立生成的 archive() 包逐字节相同。p02.1 共 34612 字节，SHA-256 为 `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad`。安装命令 SHA-256 为 `422de0d76174f90c3f88ea27a709aa0c5e7aaa440e8cae3689fff4e10c67d623`。均与 [96709ba 的本地实现](verification.md)及上轮复核相符。没有上传或安装。

## 单控制端评估

[维护者裁决](../../adr/0012-existing-run.md)允许协作共享 UID 作为候选。在一个受信任控制端、其他使用者约定不干预、运行根限原节点、存储和政策均合格的条件下，未发现必须修改生产代码才能进行首次试验的缺陷。保留当前协议和包身份。依据为代码复核、上述两项 Linux 进程测试组与[原测试映射](README.md)，没有在共享账户上模拟干预。

| 需求与用例 | 实现、测试及限制 |
|---|---|
| R04、R07、R23 · Q05、Q21、Q23 | [ledger.consume](../../../src/labmoor/execution/ledger.py) 在 BEGIN IMMEDIATE 中核实操作者与批准，原子保存审批、Run 和 Attempt UUID，提交事务后才能派发。concurrent_apply_lost_ack_and_restart 覆盖同一计划竞争和重启。独立台账各有独立批准，可能为同一程序各建一次运行，UUID 不能跨控制端去重 |
| R04、R05 · Q04–Q06 | [runtime.submit](../../../src/labmoor/execution/runtime.py) 排他创建 Attempt 目录，持久化 accepted 后才启动监督者。重复时读原回执，提交冲突或缺损即停。concurrent_duplicate_and_conflict、fault_windows 覆盖重复及故障窗口。接受与启动之间仍可能中断 |
| R02、R19、R20 · Q03、Q23 | [安装器](../../../src/labmoor/execution/bundle.py) 按内容寻址并排他创建包，installer_does_not_replace_or_trust_drift 验证不覆盖和篡改拒绝。但根目录使用 exist_ok=True，无法确认既有根是谁创建。不得复用来源不明的根、部分包或测试目录。无通用清理命令，仅核实终态后按本次创建清单逐项另批 |
| R07、R20 · Q06、Q08 | [控制器](../../../src/labmoor/execution/controller.py) 逐请求验证原绑定，lost_ack_new_controller_process 覆盖原 Attempt 恢复。失联不判失败，不换主机重交。固定 HOME 根无节点分区。若跨节点读同一未终结回执，不同 boot 可能被[重放逻辑](../../../src/labmoor/execution/evidence.py)解释为 BOOT_CHANGED。synthetic_boot_and_disappearance 只验证模拟变化，不能排除共享 HOME 风险 |
| R06、R19 · Q07 | cancel 独占创建标记。[监督者](../../../src/labmoor/execution/supervisor.py) 复核原提交、事件、随机凭据、boot、双方 PID、启动计数、UID、父子关系与未回收状态。verified_cancel、no_wrong_signal 和正常退出竞态验证仅控制直接子进程，须信号和等待结果吻合。共用 UID 可伪造标记或在外部发信号 |
| R05、R21、R28 · Q04、Q27 | Receipt.load 校验规范字节、Attempt、提交和事件重放。ledger.record 拒绝改写本地历史前缀或终态。terminal_replay_gap_stale_and_conflict、nonzero_and_bounded_output 和 corrupt_log_block 验证重放及输出边界。同 UID 仍可能篡改回执和输出，无法证明是哪位使用者操作 |

## 断开会话的待验假设

短暂网络中断可能只造成观测空白。SSH 连接真正结束时，远端 shell、PTY 及前台作业的生命周期需要分别考察。关闭 VS Code 窗口可能涉及集成终端释放，也可能是任务或调试器终止了关联程序。服务端还可能按会话或登出政策清理进程。先前个例没有足够证据区分这些原因。

[启动器](../../../src/labmoor/execution/runtime.py)让监督者新建会话、关闭继承描述符并将标准流指向空设备。子进程另建会话，双管道由监督者有界排空、持久保存。保留该实现，不引入 tmux、nohup 或守护服务。按 [D](gates.md) 关闭提交客户端及 SSH，由新控制器确认原 Attempt 仍运行，再离线至预期结束并核对唯一启动、退出和两流。这只能验证当时 p10 的条件，不能推断所有注销场景或诊断历史事件。

A 之后仍需负责人确认政策与存储、必要的测试文件创建、安装、独立握手、D、E 确认丢失、F 直接子进程取消、最终只读核查和独立清理。即使全部成功，结论也只限 p10 测试窗口内的协作执行、所测故障下去重与恢复、回执和输出持久化、经验证的取消及有界清理。不能推及 p9、p11、人际隔离、抗篡改、多进程训练取消或 CPU、GPU、内存、磁盘硬配额。

## Q2 工作树的本地验证

下列两项新增测试和探针修订只在本机验证，未包含在 839083e 的托管运行中。

```powershell
$python = (Resolve-Path '.venv/p00q-dev/Scripts/python.exe').Path
& $python -I -B -m pytest -q --tb=short -rs
& $python -I -B -m pytest -q tests/test_execution.py -k 'preflight or qualification_script_bytes' --tb=short
& $python -I -B -m mypy --strict src
& $python -I -B -m mypy --strict --platform linux src
& $python -I -B -m labmoor validate examples/experiment.toml --json
& .\.venv\p02-wheel\Scripts\labmoor.exe runner bundle --json
& $python -I -B -m ruff check .
& $python -I -B -m ruff format --check .
git diff --exit-code 96709ba -- src .github pyproject.toml docs/evidence/P01 tests/test_runner_linux.py
git diff --exit-code 839083e -- docs/evidence/P02/hosted-96709ba.md
git diff --check
git diff --cached --check
```

- Windows 工作树 442 通过，11 跳过，3 子测试通过，19.53 s。两种严格类型目标各 32 个文件通过。清单为 not_submitted，安装版包与上文一致。Ruff 检查和格式（122 文件）通过。[索引、链接与语法检查](../P01/gb-verification.md)覆盖 134 个文件、31 个需求、32 个用例、21 个固定版本。
- [定向测试](../../../tests/test_execution.py) 3 项通过。保留原 134 字节测试脚本，新增 test_preflight_request_bytes 核对探针及命令长度、摘要、LF 和 POSIX 引号往返。test_preflight_mount_filter 用合成数据核对精确挂载 ID、设备号、NFS 和本地类型、缺项、异常字段、截断及读取上限。
- 本机 WSL1 在沙箱外获准离线测试。通过 `wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 /usr/bin/python3 -I -S -B -` 运行标准库夹具。为普通用户分配本机临时空 HOME，将 [A 的精确命令](gates.md)交给本机 /bin/sh -c，关闭 stdin，等待上限 20 秒。返回一行 JSON 共 832 字节，系统解释器 /usr/bin/python3.12 版本 3.12.3，空目录无新增对象。挂载类型为 unknown，按 A 应停在部署前。该环境未验证真实挂载匹配成功路径。
- 另用本机临时目录模拟既有根、目录与脚本，实际解释器和样本摘要匹配，探针前后夹具内容、模式和修改时间不变。多硬链接文件报告 unsafe，目录权限过宽时脚本为 unchecked。未执行样本。以上结果均不能代替 p10 证据。

本次改动为 FILES.md、docs/status.md、docs/03-protocol.md、docs/04-security.md、docs/16-existing-run.md、docs/adr 下的 README.md 与 0012-existing-run.md、docs/evidence/P02 下的 README.md、gates.md、preflight.py 与本文，以及 tests/test_execution.py。未推送、未操作研究主机、未进入 P03。提交 SHA 与提交后的 Git 状态见交接消息。
