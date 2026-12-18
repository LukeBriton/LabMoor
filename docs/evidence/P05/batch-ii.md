# P05 · Batch II 规划器复核与资格记录

## 受测基线

`git status --short --branch --untracked-files=all` 起始仅 `## main...origin/main`。本地 HEAD、origin/main 和 `git ls-remote --exit-code origin refs/heads/main` 一致，为 `9c74904ddc35e52f32cdafa5baef9ae1eb883435`。相对 `bf952ddb0b8709bab4294bc0e869ff36a8b13272` 只有六份 Markdown 差异，已发布基线无需回退。

- `de016e85947ab08fd2a797396b09754a156aad7b` 改 [手册](../../19-local-queue.md)、`scheduling/{planner,queue,spec,store}.py` 和 [test_queue.py](../../../tests/test_queue.py)。
- `d7bccac09e5632cad8425a457e6cd53d6b32754a` 单改 [test_residual.py](../../../tests/test_residual.py)。本次资格候选为这个提交，`src/labmoor` 树 `d02c73d0c2e45abc81a26d6e66c990c59ebd0ee9`，工作流 blob `880faee435ebfa0502cdc0f3ce9853e0034b1cc9`。

## 风险与修正

**R13、R14、R19、R23 / Q16、Q17、Q21、Q25。** 初版新增 5 项测试在原实现 4 失败、1 通过。`blocked_samples_advance_order` 复现可信换卡阻断后旧数据实际占用一次预算。`conflicting_same_second_needs_new_evidence` 复现同秒不同内容恢复资格。`enqueue_rechecks_order_across_confirmation` 复现确认时回退。`test_alias_capacity_and_reservation_sources` 复现同一合成 profile 重复计量。修正后队列 31 项、29 子用例通过。`untrusted_samples_cannot_advance_order` 和原缺测回归验证隔离、权限、时间、身份和非法记录不会污染可信顺序。

- 独立于资格结论判断来源、时间与原主机绑定。合法的设备变化、容量不足等也推进时间。相同时间和内容可复核，内容冲突后保持拒绝，直到严格更新的可信样本到达。拒绝入队也保留已核对的时间与摘要，批准和冻结另行提交。旧队项没有摘要时要求更新。
- 同来源按主机或规范地址共享 CPU、内存计量，合成夹具按 profile 归组，跨别名按 UUID 计卡。合成与缓存占用独立。保留同一 SQLite 写事务内的复检和预留。DNS 多地址、跨控制端、未纳入台账的其他使用者均不在保证内。
- **R19、R21、Q26 历史夹具。** [原失败记录](README.md)全部保留。按原标准库命令跨秒扫描，目录 stat 仅索引 7 变化，atime 增加 1 秒，文件不变。测试现比较根及每个相对路径的设备、inode、类型和权限、链接数、属主和组、大小、纳秒 mtime/ctime、普通文件 SHA-256、链接原文。单独访问时间不再充当写入证据。`SnapshotGuard` 覆盖同长度且恢复 mtime 的改写、改名、替换、权限、硬链接和链接改指。未改历史探针、清理脚本和 Runner。

## 本地回归与包

沿用[本机工具版本](README.md)。Windows 系统 10.0.19045，Python 3.13.7。下列命令退出 0。

```powershell
$dev = '.venv/p00q-dev/Scripts/python.exe'
& $dev -I -B -m pytest -q -o addopts= -p no:cacheprovider tests/test_queue.py --tb=short
& $dev -I -B -m pytest -q -o addopts= -p no:cacheprovider --tb=short -rs
& $dev -I -B -m build --no-isolation --outdir .venv/p05-batch2-dist
& $dev -I -B -m pip --isolated --disable-pip-version-check install --no-index --no-deps --no-compile --target .venv/p05-batch2-installed .venv/p05-batch2-dist/labmoor-0.1.0.dev0-py3-none-any.whl
```

- Windows 全量 553 通过、65 跳过、118 子用例通过，114.96 秒。相对原 610 项新增 5 个队列、3 个清点用例，其中 1 项限 POSIX。
- WSL Ubuntu 24.04 普通用户，系统 Python 3.12.3。沿用[上次两组命令](README.md)的临时纯 Python pytest 9.2.0 和禁用自动插件方式。除 Gate E/F 外，609 通过、1 跳过（Windows 盘符语法）、129 子用例通过，230.42 秒。另在隔离解释器实际运行 Gate E/F、队列及清点 49 通过，29 子用例通过，31.13 秒。重叠的 41 项不重复累计。Gate E/F 的 `-I` 子进程会忽略 PYTHONPATH，使用仅含标准库、动态库及安装目标的临时路径清单。父进程也关闭 pytest 源码路径注入。队列重启子例显式指定仓库 src。
- `ruff check .`、`ruff format --check .`、`mypy --strict src`、`mypy --platform linux --strict src` 均通过，245 个格式目标，两个类型目标各 54 个模块。`labmoor validate examples/experiment.toml --json` 返回 `not_submitted`。原文档校验 264 项、31 需求、32 用例、21 固定版本，`git diff --check` 通过。
- wheel 实际离线安装到独立目录。核对 54 模块的源文件、sdist、wheel、安装文件与导入来源、入口 `labmoor.cli:main`，示例与测试清单、P04 合成锁、`env target`、`validate`、`queue plan/explain`、非交互入队拒绝和空队列。重算 7 个冻结向量或身份、3 份脚本及 6 组历史计量一致。

| 实物 | 字节 | SHA-256 |
|---|---:|---|
| sdist | 194778 | `5ede86a61373a02bf1a4faedb92c810c51bd1dbc5c6016059a3470bca8b3ec61` |
| wheel | 133141 | `5692838b44730d8262dd8cbc4b27a17a72d02d60400e087919ad7882ecfce7e2` |
| p02.1 / v1 | 34612 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |
| p03.1 / v2 | 57461 | `aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604` |

## 独立托管验证与限定验收

已一次普通快进 main，推后 HEAD、跟踪引用与实际 main 一致。精确 SHA 查询无现有运行，核对远端后只派发一次现有 ci.yml。[50359329225](https://github.com/LukeBriton/LabMoor/actions/runs/50359329225)，2026-12-18 18:20:31–18:23:22 UTC，workflow_dispatch，attempt 1，success。工作流及全部作业 `head_sha` 和各自 checkout 末尾 `git log -1 --format=%H` 的结果均逐字等于 `d7bccac09e5632cad8425a457e6cd53d6b32754a`。四格各 12 步成功。

| 系统 / setup-python 与 pytest CPython | 作业 | UTC | 收集 / 通过 / 跳过 | pytest 秒 |
|---|---|---|---|---:|
| Ubuntu 3.11.18 | [155356956588](https://github.com/LukeBriton/LabMoor/actions/runs/50359329225/job/155356956588) | 18:20:38–18:21:51 | 618 / 579 / 39 | 58.82 |
| Ubuntu 3.13.18 | [155356957124](https://github.com/LukeBriton/LabMoor/actions/runs/50359329225/job/155356957124) | 18:20:39–18:21:56 | 618 / 579 / 39 | 61.93 |
| Windows 3.11.9 | [155356957271](https://github.com/LukeBriton/LabMoor/actions/runs/50359329225/job/155356957271) | 18:20:35–18:23:22 | 618 / 553 / 65 | 126.72 |
| Windows 3.13.17 | [155356957152](https://github.com/LukeBriton/LabMoor/actions/runs/50359329225/job/155356957152) | 18:20:35–18:22:44 | 618 / 553 / 65 | 93.34 |

- Actions runner 2.338.2。Ubuntu 26.04.1 LTS，ubuntu-26.04 20261214.36.1。Windows Server 2025 Datacenter 10.0.26100，windows-2025-vs2026 20261213.340.1。四格 pytest 9.2.0、pluggy 1.7.0、Ruff 0.17.8、mypy 2.5.0。lint、format（245）、类型检查（54）及示例均成功，示例 `not_submitted`。Linux Runner 使用 `/usr/bin/python3`，日志没有证明该系统解释器的具体版本。
- 实际逐文件核对。四格队列 31、Gate E 6、Gate F 2 全部通过。Ubuntu 两格各运行真实进程 9、快照 17、预算 3、安装 7、Linux 快照 8，均通过。清点文件 Ubuntu 各 4 通过、6 跳过，Windows 各 3 通过、7 跳过。
- 跳过按日志归类。各格历史非特权 Linux 3.12 条件共 38（cleanup 10、Gate B 8、Gate C 14、residual 6）。Ubuntu 另 1 项 Windows 盘符。Windows 另有环境链接 2、管道 1、目录描述符 1、新增 POSIX 权限和链接 1、真实 Linux 进程 9、快照安装及 Linux 流程 13。没有意外跳过。

按维护者本批条件裁决，P05-A 及 [ADR-0015](../../adr/0015-local-queue.md) 在上述本地规划、不可变队列和协作预留范围通过。保留[首轮矩阵](README.md)的边界。未验证实时 GPU、现场主机、远端提交资格、跨控制端互斥或环境感知执行。P04 Core 限定通过，Field 继续阻断，Advanced 延期。此运行不覆盖任何后续集成。
