# P03 实现与资格证据

**[P03 限定验收矩阵与 ADR-0013 处置建议](acceptance.md)待维护者裁决。** [协议 v2 冻结提案](protocol-v2.md)尚未生效。P04 未开始。

[只读清点](inspection.md)实测 33 项，四个历史进程身份均缺位。操作者另批[精确清理方案](cleanup.md)后，[同次移除及缺位核验](closeout.md)通过。累计 **32/32** 次 SSH，无剩余授权。原始[清点申请](residual.md)、[清点测试](residual_check.py)和[清理回归](cleanup_check.py)留存供审查。

**[两批现场验证矩阵](field-matrix.md)** · [Q7 协议 v2 握手](q7.md) · [A 执行与前缀](field-a.md) · [实际关机与恢复](field-recovery.md) · [B 与工作副本隔离](field-b.md)

维护者接受 [Q5 预检](q5.md)、[Q6 安装](q6.md)与 [A/B 两批现场试验](field-matrix.md)。两批分别使用 9、19 次 SSH，完成时累计 30/32。A 和 B 各启动一次、退出 0，完整日志和白名单产物均核验通过。P03 尚未验收。

[Q4 托管复验](q4.md)在 `851b08e` 四格全部通过，维护者已接受该复验结果。

[Q2 托管失败与 Q3 本地修正](q3.md)记录 Windows 上 CPython 3.11 的两次时间戳相等、Gate E 断言修正和回归结果。Q2 结论仍为失败。

以下为初版 `961685681fff09a5e4ea1140069b72e43656f22a` 的本地交接存档。当前候选、归档替换、维护者架构裁决与新增验证见 [P03-Q1](q1.md)，现场只按[更新后的计划](qualification.md)申请许可。

起点为 `04322372df25c9150219accb57979dd8dec1f6a9`，本地 HEAD 和 origin/main 相同。开始时 `git status --short --branch --untracked-files=all` 仅有 `## main...origin/main`。本次仅提交本地 P03。精确提交与父项由 `git log -1 --format='%H %P %s%n%(trailers:key=Assisted-by)'` 给出。未推送、派发 hosted CI、访问研究服务器或原 P02 私有台账，未实机关机。

[ADR-0013](../../adr/0013-snapshot-workflow.md) 当时为 proposed。选择独立 p03.1 和协议 2，使用原表及 v1 内层入口契约。无新依赖、表迁移或冻结向量改动。保留 [P02 限定验收](../P02/acceptance.md)及其源版本 `839083e18a087c396b56af5a3b63dc907f1ebf45` 的原 Runner 字节。P03 只到本地实现评审，尚未验收。

## 工作流与可复核证据

按[操作手册](../../17-snapshot-run.md)在私有目录用 plan --snapshot 预览本地 Git 工作树，确认后 apply 冻结并消费一次批准。核对部署、逐块传输、原子发布和独立工作副本。离线 runs list 和 status 找回 Run，显式 reconcile 补回远端历史及输入证明。sync 按游标取回双流，artifacts 限定终态与精确路径，summary 复核本地摘要。重复 apply 不开新连接或新 Attempt。每次上传、执行、取回均有明确预算和操作者确认。部署和清理没有自动入口。

| 需求与资格 | 测试与观测 |
|---|---|
| R08、R24 · Q09、Q10、Q22 | [Selection](../../../tests/test_snapshot.py) 检查已跟踪编辑、显式未跟踪、忽略、删除、原始字节、索引不变、批准时漂移、冻结磁盘满、审批消费及原 Run。Windows 与 Linux 相同 CRLF/UTF-8 向量 `f8db8a073f3f58657d5aa386434e0b69c0ca6e90257ec554477aa4af3cd285ee` |
| R08、R10 · Q09、Q11 | 路径别名、重解析标记模拟、真实硬链接、秘密和凭据引用、文件与帧上限。[Linux Workflow](../../../tests/test_snapshot_linux.py) 另测真实软链接、FIFO、错误拼接、半传无法提交、已有同址内容损坏、工作目录漂移、目标凭据变化 |
| R24、R31 · Q04、Q10、Q22 | test_cli_restart_and_two_private_work_copies 用多个独立 Python 进程调用生产 CLI，固定安装命令及归档在临时 HOME 执行。多文件导入、相对资源、两份输出、修改工作树后继续运行、两次独立副本、重连和重复 apply 均有断言。一次启动按事件计数 |
| R09 · Q12、Q31 | Durable 注入 fsync 的 ENOSPC、游标事务失败、部分尾块、重复块、偏移、校验、缺段和终态截断。test_lost_ack_incremental_recovery 在真实提交后抛弃答复，校对同一 Attempt，跨进程续读拆开的 UTF-8，再验证实际截短和同权限替换 |
| R10 · Q11、Q31 | test_artifact_mutation_and_limits、test_artifact_seal_and_offline_integrity 及 test_artifact_policy_and_mutation 覆盖越界、路径、特殊文件、传输中变动、末尾复核、重复取回和本地证据损坏 |
| R28 · Q04、Q27 | 原[事件及台账测试](../../../tests/test_execution.py)、[监督回归](../../../tests/test_runner_linux.py)及合成历史用例覆盖 v1 向量、原终态与未知状态、已消费批准、未来 schema 拒绝。取回失败不改执行事实，摘要不联网 |

## 实际命令和结果

Windows 使用已有 `.venv/p00q-dev/Scripts/python.exe`，Python 3.13.7。下列 `$dev` 指该解释器。

```powershell
& $dev -I -B -m pytest -q -o addopts=
& $dev -I -B -m ruff check .
& $dev -I -B -m ruff format --check .
& $dev -I -B -m mypy --strict src
& $dev -I -B -m build --no-isolation --outdir .venv/p03-dist
& $dev -I -B -m pip --isolated install --no-index --no-deps --no-compile --target .venv/p03-installed .venv/p03-dist/labmoor-0.1.0.dev0-py3-none-any.whl
```

- 全量 pytest 有 477 passed、55 skipped、69 subtests passed。跳过 Linux 及平台专用项。单跑 test_snapshot.py 为 17 passed、28 subtests passed。Ruff 两项通过，严格 mypy 通过 39 个源文件。Windows 文件句柄与目录项 ctime 语义不一致曾导致误报，现核对两次路径元数据及句柄的设备、编号、大小和修改时间。
- 对已有 WSL Ubuntu-24.04 的普通 UID 运行以下两条命令。Python 3.12.3，P03 共 23 项通过，P02 LinuxRunner 9 项通过。初次替换日志时先触发权限拒绝，修正试验文件为 0600 后明确验证世代冲突。真实进程、管道和文件系统，模拟 SSH 与终端确认。没有运行 SSH 服务。

```powershell
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 PYTHONPATH=src /usr/bin/python3.12 -B -m unittest discover -s tests -p 'test_snapshot*.py' -v
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 PYTHONPATH=src /usr/bin/python3.12 -B -m unittest discover -s tests -p test_runner_linux.py -v
```

- 运行 [Gate B 文档检查段](../P01/gb-verification.md)的 Python 校验，确认 FILES.md 与 Git 文件集一致，179 个文件、31 条需求、32 个资格用例和 21 个固定上游版本。检查包含链接、代码块、JSON、TOML、Python 解析与行尾。`git diff --check` 通过。

### 分发与安装

| 本地构建物 | 字节 | SHA-256 |
|---|---:|---|
| labmoor-0.1.0.dev0.tar.gz | 146768 | `43a56369bd5844c7d6710ed6a91a9f2665dc565939154dc6a70984da7dfdc662` |
| labmoor-0.1.0.dev0-py3-none-any.whl | 99616 | `fd1024a3d2a7bce6a76a0adae83ab0e8eb3171ce0235c28982303c59c270520c` |
| p03.1 zipapp | 57108 | `d6051b70984efb1311a7675b4f7b3cd0069af39e03efab49ab0445dc23108abc` |
| p02.1 zipapp | 34612 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |

build 1.6.1 从 sdist 构建 wheel，pip 25.2 仅离线安装到独立忽略目录。对 sdist 检查示例、测试和排除目录，用 zipfile 比对 wheel、安装路径和 src 的 39 个 Python 模块，集合和字节一致。上述包摘要为本次产物，普通分发包可能含时间信息。安装后调用 cli.main 的 runner bundle --snapshot --json 和 validate examples/experiment.toml --json 均成功，后者为 not_submitted。

安装验证通过 unittest.TestLoader().discover("tests", pattern="test_snapshot*.py")，Windows 在隔离解释器中把安装目录置于 sys.path 首位并检查所有已载入 labmoor 模块来源，17 项通过、6 项 Linux 专用跳过。WSL 仅设置 PYTHONPATH=.venv/p03-installed，断言 labmoor.__file__ 在安装目录，再运行同一组发现测试，23 项全部通过，包括由新控制器进程装载的 CLI。

## 限制与下一步

- 仅小型可信 Git 项目，精确选择和 UTF-8 文本。不能识别一切敏感内容。每次审批前仍需人工复查。受控故障注入不证明真实断电、物理盘满、Windows 联接和所有文件系统的行为。
- 单写者与协作共享账户。设备、inode、完整摘要和前缀可发现常见替换，不能抵御恶意同 UID、相同标识复用或校验后的篡改。没有硬隔离、自动续投、热同步、自动删除和总盘配额。大日志逐块复验有重复读盘开销。审批过期或不确定时保留原件，需按原 Attempt 核查。
- [独立资格计划](qualification.md)涵盖 hosted 矩阵、p10 新部署、真实电脑关机或重启、两个工作目录及精确残留核查。仍需现场和维护者分别授权。P04 未开始。

## 提交范围

以下路径相对仓库根。核对命令为 `git diff --cached --name-only` 以及提交后 `git show --format= --name-only HEAD`。

- `FILES.md`
- `MANIFEST.in`
- `README.md`
- `docs/02-architecture.md`
- `docs/03-protocol.md`
- `docs/04-security.md`
- `docs/05-roadmap.md`
- `docs/06-qualification.md`
- `docs/10-file-lifecycle.md`
- `docs/17-snapshot-run.md`
- `docs/adr/0013-snapshot-workflow.md`
- `docs/adr/README.md`
- `docs/evidence/P03/README.md`
- `docs/evidence/P03/qualification.md`
- `docs/status.md`
- `examples/snapshot-project/helper.py`
- `examples/snapshot-project/main.py`
- `examples/snapshot-project/message.txt`
- `examples/snapshot.toml`
- `src/labmoor/execution/bundle.py`
- `src/labmoor/execution/commands.py`
- `src/labmoor/execution/controller.py`
- `src/labmoor/execution/ledger.py`
- `src/labmoor/snapshot/__init__.py`
- `src/labmoor/snapshot/planning.py`
- `src/labmoor/snapshot/policy.py`
- `src/labmoor/snapshot/results.py`
- `src/labmoor/snapshot/source.py`
- `src/labmoor/snapshot/wire.py`
- `src/labmoor/snapshot/worker.py`
- `tests/test_snapshot.py`
- `tests/test_snapshot_linux.py`
