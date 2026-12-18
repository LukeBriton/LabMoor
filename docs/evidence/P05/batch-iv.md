# P05-C · Batch IV 生产 CPU 适配器复核

## 基线与受测范围

启动时 `git status --short --branch --untracked-files=all` 仅 `## main...origin/main`。HEAD、跟踪引用、`git ls-remote --exit-code origin refs/heads/main` 均为 `9d88cff37c0441676bcb65a83e0ed090b17415be`。确认包含 `6ced3c1ad3915eb1a7e873fcbf8771bab5e214c2`，后续仅 7 份文档，保留已发布历史。受测修正 `b35d8043060cf16ae7faa783d569ad553059a489`，源码树 `292cf1a3ad529942462de645b95869433d19a2ed`，工作流 blob `880faee435ebfa0502cdc0f3ce9853e0034b1cc9`。

| 复核项 | 实现与回归 |
|---|---|
| R02、R19、R20、R21 / Q02、Q03 | 原 `transport.bounded` 对 exit 0 且 stderr 含额外文字的本地子进程只返回 stdout。新增 [Capture 与私有取证](../../../src/labmoor/transport.py)，沿用原系统 OpenSSH 参数和身份验证，连接前再比对库存。CPU 全程自动记录，独立 v2 握手和单机系统巡检显式选择。逐次保存进程、退出码、限定双流、溢出、耗时、命令与输入摘要。缺流、零退出带噪声、超限、超时、记录失败均拒绝。仅保留私有文件，不能从 CLI 错误读出原始 stderr |
| R13、R14、R23、R24 / Q16、Q21–Q23、Q25 | [原 32 项](../../../tests/test_production.py)和 31 项队列回归复核 P01、库存身份、凭据文件、隔离与时效，续批不改合同或恢复预算，生效时复核快照、资源和协作占用。准备意图与批准原子写入，每块及最终提交前重查。已放行的传输可能留残，过期或撤销不能收回它。没有 OS 资源强制隔离 |
| R04–R07、R14、R28 / Q04–Q08、Q17 | [19 项新增](../../../tests/test_transport_evidence.py)联合原回归覆盖 PREPARING 阻止、IN_FLIGHT 丢确认与格式损坏、重启、原主机重查、撤销和取消。传输 OK 与协议有效分开。短作业在 submit 时已终结，旧入口拒绝再次校对。现仅允许原已核实回执精确比对，矛盾拒绝，不能重复释放或重投 |
| R08–R10、R21、R31 / Q09、Q10、Q12、Q22 | [原结果路径](../../../src/labmoor/snapshot/results.py)保持世代、前缀、游标、终长、路径、总量、末端复读和本地复核。取回错误独立于退出。新增普通 Linux 测试以临时 HOME 与固定 p03.1 实际运行 81 B，生产命令走真实有界管道，以本机启动替代 SSH，模拟交互批准。验证唯一 submit、日志、产物及逐次记录。非研究节点或真实 SSH 证据 |

每项恢复动作先核足整项上限，再按每次放行预扣，操作中断可能多计。测试中 11 格恰好用完可完成全链，剩 1 格不足 2 格恢复时零新增连接且持有占用。原批准记录保留。没有增额、跨机转单或旁路重试。用尽或无法判定先保全原账、快照和传输证据，停在[人工复核边界](../../21-queue-cpu.md)。

## 本地实测与先前失败

- 初次 Windows 定向组的 pytest 临时目录收尾遇 WinError 5，无通过结论。在原用户上下文加新组后 191 通过、2 跳过，40.55 秒。新文件初次静态检查有导入排序与长行问题，已修正。新增真实 CLI 管道后，WSL 定向 19 通过，8.924 秒。
- **第一轮不合格。** Windows 全套 8 失败、621 通过、68 跳过、118 子用例通过，139.22 秒。WSL 安装包组 8 失败、110 通过、29 子用例通过，46.02 秒。Gate E 六项、F 两项均受影响。最初抽出管道采集后，两个历史工具从原 `bounded` 调用帧审计子进程时缺 `proc`，触发 KeyError。保留 [Gate E](../P02/lost_ack.py)、[Gate F](../P02/cancel_trial.py) 及其测试原文。共用一次启动与采集，`bounded` 保留本次真实 Popen 实例并记录客户端 PID，未合成退出证据。早期 WSL 非 Gate 组与修正时间重叠，单列为开发记录，不作为最终资格。
- 工具和命令沿用[上批本地方法](cpu.md)，构建与离线安装目录改为 `.venv/p05-iv-fix-dist` 和 `.venv/p05-iv-fix-installed`。安装组增加 `tests/test_transport_evidence.py` 和 `tests/test_queue.py`。Windows Python 3.13.7、WSL Ubuntu 24.04 普通用户系统 Python 3.12.3，pytest 9.2.0。保持测试跨平台约束，未使用真实主机。

| 修正后运行 | 通过 / 跳过 | 另计通过的子用例 | 秒 |
|---|---:|---:|---:|
| Windows 全套 | 629 / 68 | 118 | 161.05 |
| WSL 源码排除 Gate E/F | 688 / 1（Windows 盘符语法） | 129 | 261.42 |
| WSL 独立 wheel，Gate E/F、队列、两组派发与新取证 | 118 / 0 | 29 | 64.81 |

WSL 两行有重叠，不能相加。Windows 跳过与下表同类。

`ruff check .` 与 `ruff format --check .`（262）、`mypy --strict src` 和 `mypy --platform linux --strict src`（各 58）、示例验证 `not_submitted`、`git diff --check`、文档检查（281 文件、31 需求、32 用例、21 固定版本）均通过。核对 sdist、wheel、安装目标 58 模块、README、测试、示例、入口、导入来源及非 TTY 批准拒绝。7 组协议向量或身份、3 份历史脚本、6 组计量一致。协议、Runner 源码、依赖、CI 及既有 P00–P04 证据均无差异。

| 实物 | 字节 | SHA-256 |
|---|---:|---|
| sdist | 224493 | `67d5343036eb83df84265f46c8e971a7385a76f378013eb72002013bc00056ef` |
| wheel | 152054 | `89af34ea05b23bb6a132dbb8eb04ea303759e4bf30beca1282a5d8cbf78bdb53` |
| p02.1 / v1 | 34612 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |
| p03.1 / v2 | 57461 | `aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604` |


## 托管四格

仅将上述修正普通快进到 main。远端、跟踪引用和本机相同，精确 SHA 无已有运行。派发一次 [ci.yml #50375587898](https://github.com/LukeBriton/LabMoor/actions/runs/50375587898)，`workflow_dispatch`、main、attempt 1。2026-12-18 UTC 19:50:29 启动，19:54:12 更新为成功。REST 核对工作流及各 job 的 head_sha。各格从 checkout 的 `git log -1 --format=%H` 实读，表中 H 均逐字匹配 `b35d8043060cf16ae7faa783d569ad553059a489`。无重跑。

| 作业 / setup-python | 检出 | UTC 起止 | 收集 | 通过 | 跳过 | pytest 秒 |
|---|---|---|---:|---:|---:|---:|
| [155413549566](https://github.com/LukeBriton/LabMoor/actions/runs/50375587898/job/155413549566) Ubuntu 3.11.18 | H | 19:50:38–19:52:27 | 697 | 658 | 39 | 87.94 |
| [155413549831](https://github.com/LukeBriton/LabMoor/actions/runs/50375587898/job/155413549831) Windows 3.11.9 | H | 19:50:34–19:53:45 | 697 | 629 | 68 | 158.68 |
| [155413549856](https://github.com/LukeBriton/LabMoor/actions/runs/50375587898/job/155413549856) Ubuntu 3.13.18 | H | 19:50:39–19:52:19 | 697 | 658 | 39 | 84.75 |
| [155413551651](https://github.com/LukeBriton/LabMoor/actions/runs/50375587898/job/155413551651) Windows 3.13.17 | H | 19:50:34–19:54:11 | 697 | 629 | 68 | 179.69 |

- Actions runner 2.338.2、provisioner 20261207.648。Ubuntu 26.04.1 LTS，ubuntu-26.04 20261214.36.1。Windows Server 2025 Datacenter 10.0.26100，windows-2025-vs2026 20261213.340.1。pytest 9.2.0、pluggy 1.7.0、Ruff 0.17.8、mypy 2.5.0。四格均执行原工作流中 editable 安装、pytest、Ruff lint 及格式 262 文件、mypy src 58 文件、示例 `not_submitted`，全步骤通过。
- 四格均实跑 Gate E 6、Gate F 2、队列 31、快照 17 与快照预算 3。Ubuntu 每格派发 28、生产 32、传输 19、Linux 进程 9、快照安装 7、Linux 快照 8，含三个真实管道用例。Windows 对应 27、31、18、0、2、0。按日志行的通过点、跳过标记和逐项原因核算。表中 Python 用于测试进程，冻结 Runner 通过 `/usr/bin/python3` 运行，未输出其精确版本。
- 共同跳过 38 项，要求 Linux 普通用户及系统 3.12 的历史资格夹具 10、Gate B 8、Gate C 14、清点 6。Ubuntu 另跳过 Windows 盘符 1。Windows 另跳过 POSIX 链接、解释器链接、管道选择、目录描述符、权限各 1，Linux 脱离进程 9、安装与快照 13、派发和 CPU 及新证据管道各 1。无意外跳过。

## 范围

此次托管未用真实 SSH。原 P05-A、P05-B Local 和 P04 Core 范围不变，P04 Field 仍阻塞、Advanced 仍延期。P05-C 和 ADR-0017 待审，现场另见[合并申请](field-iv.md)。不证明强制资源隔离、共享 UID 对抗、GPU、多机竞争、现场丢确认恢复或远端重启恢复。
