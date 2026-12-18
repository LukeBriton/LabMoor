# P05-B · 本地执行集成验证

**本地评审候选，未验收。** 基线为[资格与限定验收](batch-ii.md)文档提交 `5c64abe65fc4eb52287f0f7e907a6b56c26c8958`，工作树干净，领先已发布 `d7bccac09e5632cad8425a457e6cd53d6b32754a` 一笔。集成提交 `c60feb86c604eb5daea51a4af23557b9dc95a2c3`，`tests/test_dispatch.py` blob `5d6e83a0f6ca154fb666768de85fc6a6a11292b4`。没有新增托管、实机或实际 GPU 证据。

变更见 `git diff --name-only 5c64abe c60feb8`。核心为 `execution/{controller,ledger}.py`、`scheduling/{commands,dispatch,queue,store}.py` 和 `snapshot/results.py`。另含上述测试、`README.md`、`FILES.md`、队列手册、[本地执行说明](../../20-queue-execution.md)、ADR 索引和 [ADR-0016 提案](../../adr/0016-queue-execution.md)。复用原 Run 和预留的 Attempt，按同一批准和回执路径交叉核验。没有第二份可独立派发的 Run。旧版 SSH 操作拒绝夹具记录。

## 验证矩阵

以下均为 [test_dispatch.py](../../../tests/test_dispatch.py) 方法，省略 `test_`。除最后一行外，使用临时项目与 SQLite、替代终端批准和本地合成 v2 帧，覆盖 T0 与 T2 的指定故障。不会据此推断原生 SSH、真实资源或站点隔离能力。

| 需求和用例 | 实测判据与对应方法 |
|---|---|
| R23、R24 / Q21、Q22 | `distinct_approval_and_target`、`expired_approval_and_preview_replacement`、`immutable_inputs_and_legacy_isolation`、`changed_snapshot`。入队摘要不能执行，重做预览失效旧批准，换节点、UID 和解释器拒绝，删除工作区仍用冻结字节，快照损坏和旧 SSH 路径拒绝 |
| R04、R14、R21 / Q05、Q06、Q21 | `rollback_before_intent`、`crash_after_intent_before_transport`、`abort_fences_late_sender`、`ambiguous_after_submit_fence`、`concurrent_apply`。事务回滚无发送，准备期可撤销并挡住迟到提交，跨过发送边界绝不臆测未发送，同一执行批准并发最多一次提交调用 |
| R07、R14、R28 / Q05、Q17、Q25 | `lost_ack_replay_and_recovery`、`concurrent_terminal_reconciliation`、`reconcile_rejects_boot_and_torn_history`、`missing_proof_never_releases`。原身份对账，确认丢失保持占用，相同终态幂等。拒绝 boot 变化、截短事件及无证明成功 |
| R13、R14、R25 / Q16、Q23、Q25 | `resource_drift_before_and_after_intent`、`drift_during_transfer`、`gpu_environment_and_mapping`。意图前和传送后分别复检，资源下降或缺测不提交。即使合成条件满足，也不允许 GPU、环境或逻辑资源要求进入 v2 |
| R04、R14、R21 / Q17、Q25 | `history_and_retry_limit`、`retry_cannot_change_fixture_or_artifacts`、`missing_execution_row_and_queue_corruption`、`missing_queue_row_blocks_new_claim`、`state_corruption_detected_by_both_readers`。失败重试须用新尝试和批准，历史保留。旧事件、异目标、预算耗尽、跨表缺失与内容漂移均拒绝 |
| R05、R08、R10、R24 / Q04、Q09、Q10、Q12、Q22 | `conflicting_seal_blocks_artifact_publication` 拒绝末次独立复读时世代变化。T1 `v2_lost_ack_restart_and_artifact` 在普通 Linux 用户的临时 HOME 中经本地管道启动冻结 p03.1 与真实单 CPU 子进程。删除原入口和声明，提交成功响应在测试端被丢弃，另启隔离控制器进程核验原回执与启动证明、复读并发布 `result.txt`。实际内容为 `approved a;b`。再次 apply 未重发 |

## 实测与复现

沿用 [Batch II 本机命令、版本和分组](batch-ii.md)。Windows 使用既有 CPython 3.13.7。打包和安装命令将目录前缀 `p05-batch2-` 换为 `p05-b-local-`。不修改原开发环境。

- `python -I -B -m pytest -q -o addopts= -p no:cacheprovider --tb=short tests/test_dispatch.py` 首轮 17 通过、1 跳过。增加 5 个用例后过期测试失败，资格过期可能先报观测等待。现于确认前后检查执行期限，复测 22 通过、1 跳过，11.45 秒。仅真实 Linux 管道跳过。
- Windows 全套 `python -I -B -m pytest -q -o addopts= -p no:cacheprovider --tb=short -rs`，641 项，575 通过、66 跳过、118 子用例通过，184.57 秒。保留原平台限定的 65 个跳过，另 1 项为本次普通 Linux 用户管道测试。
- WSL 系统 Python 3.12.3 源码组除 Gate E/F，632 通过、1 跳过（Windows 盘符）、129 子用例通过，377.50 秒。实际离线安装版本另在临时隔离解释器运行 Gate E/F 和 23 项集成，31 全过，35.95 秒。两组重叠 23 项，不重复累计。独立安装组命令如下。
- Ruff lint、format 和 Windows/Linux 平台严格 mypy 均通过，集成提交 250 个格式目标、55 个源模块。示例 `not_submitted`，索引 269 项，31 需求、32 用例、21 固定版本，`git diff --check` 通过。文档代码示例初次格式检查要求空行，已修正。

```powershell
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /usr/bin/python3.12 -B -c "from pathlib import Path; import tempfile,sys; t=tempfile.TemporaryDirectory(); p=Path(t.name); src=Path('.venv/p00q-dev/Lib/site-packages').resolve(); [(p/x).symlink_to(src/x) for x in ['pytest','_pytest','py.py','pluggy','iniconfig','packaging','pygments','typing_extensions.py']]; import shutil,subprocess; exe=p/'controller'; shutil.copyfile(sys.executable,exe); exe.chmod(448); (p/'controller._pth').write_text(chr(10).join(['/usr/lib/python3.12','/usr/lib/python3.12/lib-dynload',str(Path('.venv/p05-b-local-installed').resolve())])+chr(10)); subprocess.run([str(exe),'-I','-B','-c','import pathlib,sys,labmoor; assert sys.flags.isolated and pathlib.Path(labmoor.__file__).parent==pathlib.Path(sys.argv[1]).resolve()','.venv/p05-b-local-installed/labmoor'],check=True); sys.exit(subprocess.call([str(exe),'-I','-B','-c','import sys;sys.path.insert(0,sys.argv.pop(1)); import pytest; sys.exit(pytest.main(sys.argv[1:]))',t.name,'-q','-o','addopts=','-o','pythonpath=','-p','no:cacheprovider','--tb=short','tests/test_gate_e.py','tests/test_gate_f.py','tests/test_dispatch.py']))"
```

实际离线 pip 目标安装。源树、sdist、wheel、安装目录 55 模块逐字节一致，检查已加载模块包括 dispatch 的来源、CLI 入口、环境目标、队列示例、非交互拒绝、合成锁、冻结身份与历史计量。分发包仅指本次构建。

| 实物 | 字节 | SHA-256 |
|---|---:|---|
| sdist | 204855 | `886bb8e63858cab3cf915de2f4b3054817c5e2dfe503ee65699d79b30dca8d5f` |
| wheel | 139132 | `3b36d61bbd1e7a0f93469a30b41f7012641627352588daa294b5ebcc4f1bb20e` |
| p02.1 / v1 | 34612 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |
| p03.1 / v2 | 57461 | `aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604` |

**边界。** 仅 Python 夹具接口，没有真实派发入口。新控制器从磁盘恢复，事务中断为异常注入，未实测掉电、真实断网、恶意同 UID、远端重启或跨控制端写入。不确定状态无回执可一直占位。原子消费与远端恰好一次启动是不同承诺。未实测人工终端批准。P04 Field 和 Advanced 缺口保持不变。后续见[独立资格申请](qualification.md)。
