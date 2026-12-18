# P05-A · 多节点离线规划与本地队列验证

后续 [P05-B 本地集成](local.md)与[独立资格申请](qualification.md)另列，尚未托管或现场验证。

此页保留首轮候选及失败。最终裁决与修正见 [Batch II 资格记录](batch-ii.md)。

2026-12-18 UTC。**仅本地评审。** [P04 Core](../P04/acceptance.md) 已按维护者决定关闭。Field 仍因 `other_write` 阻断，Advanced 暂缓。没有重新访问该路径。P05-A 未验收，[ADR-0015](../../adr/0015-local-queue.md) 待审。[操作手册](../../19-local-queue.md)含可运行示例与边界。

## 基线与范围

- 起点 `git status --short --branch --untracked-files=all` 仅有 `## main...origin/main`。`git rev-parse HEAD origin/main` 与 `git ls-remote --exit-code origin refs/heads/main` 均为 `ca62efbcf0b46411c5a85fb51588b0dfc37f1bc6`。Core 裁决和路线图提交 `51660f839c0d287ee871ddff80148940ab0e5f85`。
- 实现 `6bccada954c57c941cbdc4b8936a97dfa7013893`，`src/labmoor` 树 `33b0e0c0b888aabc0dfeada4b57b3069d810e662`。受测工作树另含[队列测试](../../../tests/test_queue.py) blob `3558421b12c3f24c9cfa1ac0eefc631bd49f7312`，随本证据提交。产品变更限 `src/labmoor/{cli,commands}.py`、`scheduling/` 六模块、`examples/queue.toml`、`examples/queue.synthetic.json` 和 `MANIFEST.in` 的两条示例收录。完整路径见 `git diff --name-only ca62efb HEAD` 和 [FILES](../../../FILES.md)。
- 既有 P01 直接连接缓存只读。显式合成来源单独标识。预览和队项写入同一私有 SQLite 台账的附加表，审计沿用原表。单控制端，交互入队批准窗口自预览起 300 秒。只允许逐次手工预留已批准的同一目标和输入。`execution=not_submitted`，`dispatch_eligible=false`。没有协议 v3、远端申请、派发器或后台任务。

## 需求与实测判据

以下方法均在 `tests/test_queue.py`，省略 `test_`。主机、可达性、显存、权限、环境与资源信息为合成数据。时钟、人工同意与拒绝由测试注入。缓存测试写入临时库存、许可和缓存，替代 SSH 客户端定位，经过真实许可和信任复核代码。队列测试拦截传输和巡检入口，未使用生产库存。

| 需求 / 用例 | 测试与已验证边界 |
|---|---|
| R13 / Q16 | `order_and_ties`、`pinned_set_and_best_effort`、`waiting_reasons`、`blocked_reasons` 验证硬条件优先、偏好与余量排序、主机及 UUID 平局、容量不足、过期或缺值、显存不足和不可达。`concurrent_cooperative_claims` 验证同卡竞争只产生一个预留。真实 fresh probe、设备锁及跨控制端竞争未验证 |
| R14 / Q17、Q25 | `wait_recovers_no_reroute`、`budget_and_late_attempt` 验证等待不计次、释放不退额、重放幂等、旧号不能释放新预留。`unknown_never_moves_or_releases` 注入歧义，过期仍固定原机、原 Attempt 和占用，拒绝取消、释放和重试。没有真实分区或远端回执 |
| R19、R25 / Q16、Q25 | `bounds`、`reject_cache_impersonation_and_no_candidate`、`real_cache_adapter_offline_and_quarantine`、`changed_gpu_or_profile` 覆盖来源冒充、隔离、信任漂移、授权和 UUID 变化。`env_and_resources_do_not_unlock_frozen_runners`、`explicit_unverified_environment_is_rejected` 验证指纹、兼容性、数据和模型缺失或错版。即使匹配也分别报告缺失的 Runner 能力 |
| R20、R21 / Q17、Q21 | `cli_and_restart`、`cli_budget_and_plain_text`、`duplicate_and_concurrent_approval`、`reject_approval_and_state_tampering` 验证机器输出、退出码、重启读回、重复批准仅一个 Run、同号仅一个 Attempt、审计及损坏拒绝。取消未发送队项不创建旧执行记录。备份恢复演练和自动回收未覆盖 |
| R23 / Q21、Q25 | `tty_and_digest`、`host_change_during_confirmation_requires_new_plan`、`stale_and_expired`、`no_observation_rollback_after_missing_or_newer_check` 验证拒批、摘要错误、过期、换机、时序回退。重读时只检查已批准主机及设备，不能因另一主机转优自动改派 |
| R24 / Q22 | `edit_during_approval`、`mutated_manifest_and_argv`、`failed_freeze_does_not_consume_approval`、`freeze_survives_edit_delete_and_detects_corruption` 验证确认时漂移、发布失败回滚、工作区删除后快照仍可复核、损坏不预留。仅覆盖本地冻结，未通过队列启动程序或证明远端并行工作区隔离 |
| R22 | P09 远期选项。未实现或验证 Slurm、broker、可移植恢复或迁移 |

## 本机执行与复核

Windows 10.0.19045，CPython 3.13.7，Git 2.50.1.windows.1，pytest 9.2.0，Ruff 0.17.7，mypy 2.4.1。使用已有开发工具。以下 Windows 命令退出 0。

```powershell
$dev = '.venv/p00q-dev/Scripts/python.exe'
& $dev -I -B -m pytest -q -o addopts= -p no:cacheprovider tests/test_queue.py --tb=short
& $dev -I -B -m pytest -q -o addopts= -p no:cacheprovider --tb=short
& $dev -I -B -m ruff check .
& $dev -I -B -m ruff format --check .
& $dev -I -B -m mypy --strict src
& $dev -I -B -m mypy --platform linux --strict src
& $dev -I -B -m labmoor validate examples/experiment.toml --json
& $dev -I -B -m build --no-isolation --outdir .venv/p05-a-dist
```

| 范围 | 结果 |
|---|---|
| Windows 队列 | 26 通过，29 子用例通过，12.03 秒 |
| Windows 全套 | 546 通过、64 跳过、118 子用例通过，116.27 秒。新增队列无跳过。保留平台限定的 Linux、POSIX、普通用户与系统解释器夹具 |
| WSL Ubuntu 24.04 普通用户，CPython 3.12.3 | 9 个指定 unittest 模块共 91 通过，59.883 秒。Gate E/F 隔离夹具另测 8 通过，20.89 秒。全套和分组结果见下 |
| 静态、文档和示例 | Ruff 检查通过，测试和证据提交 244 个文件格式合规，加入集成提案后 245 个。两个严格类型目标各 54 个文件通过。validate 返回 `not_submitted`。[文档校验](../P01/gb-verification.md)覆盖最终 264 项索引、语法、链接、31 项需求、32 个用例、21 个上游版本。`git diff --check` 通过 |

**WSL 运行记录。** 初次从无额外包的系统 `python3` 执行 `-B -m unittest discover -s tests -p 'test_*.py'`，169 项中报错 22 项。历史清理夹具要求账户摘要中的解释器为字面路径 `/usr/bin/python3.12`，别名使 10 项初始化失败。换用原路径后同一命令仍报 12 项模块导入错误，系统缺 pytest。两次退出均为 1，不计为通过。保留原测试与身份要求，临时目录仅链接已有开发工具的纯 Python 文件，禁用插件自动发现。完整命令如下。

```powershell
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=src /usr/bin/python3.12 -B -c "from pathlib import Path; import tempfile,sys; t=tempfile.TemporaryDirectory(); p=Path(t.name); src=Path('.venv/p00q-dev/Lib/site-packages').resolve(); [(p/x).symlink_to(src/x) for x in ['pytest','_pytest','py.py','pluggy','iniconfig','packaging','pygments','typing_extensions.py']]; sys.path.insert(0,t.name); import pytest; print(pytest.__version__,flush=True); sys.exit(pytest.main(['-q','-o','addopts=','-p','no:cacheprovider','--tb=short']))"
```

上述全套退出 1，226.88 秒，600 通过、1 跳过、9 失败，129 子用例通过。队列 26 项均通过。按实际依赖分开复核，未改历史测试、系统解释器或环境。

1. Gate E 六项与 F 两项在 `-I` 子进程中找不到未安装的 labmoor。使用一次性临时目录内的同版解释器副本，`controller._pth` 仅列标准库、动态模块目录和当前 `src`。预先断言隔离模式与源码路径，只有测试父进程显式加载 pytest，8 项通过，退出 0。
2. `test_residual.Inventory.test_exact` 比较本机临时目录扫描前后元数据，首个差异为 `st_atime` 增加 1 秒。保留按原断言比较的失败。含该用例的 91 项独立复测全部通过，退出 0。跨秒访问时间敏感性尚存，没有放宽断言、改挂载或据此推断现场行为。

```powershell
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 PYTHONPATH=src /usr/bin/python3.12 -B -c "import sys,unittest;sys.path.insert(0,'tests');unittest.main(module=None,argv=['local','test_queue','test_cli','test_cleanup','test_residual','test_snapshot','test_snapshot_budget','test_snapshot_linux','test_snapshot_install','test_runner_linux'])"
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=src /usr/bin/python3.12 -B -c "from pathlib import Path; import tempfile,sys; t=tempfile.TemporaryDirectory(); p=Path(t.name); src=Path('.venv/p00q-dev/Lib/site-packages').resolve(); [(p/x).symlink_to(src/x) for x in ['pytest','_pytest','py.py','pluggy','iniconfig','packaging','pygments','typing_extensions.py']]; import shutil,subprocess; exe=p/'controller'; shutil.copyfile(sys.executable,exe); exe.chmod(448); (p/'controller._pth').write_text(chr(10).join(['/usr/lib/python3.12','/usr/lib/python3.12/lib-dynload',str(Path('src').resolve())])+chr(10)); subprocess.run([str(exe),'-I','-B','-c','import pathlib,sys,labmoor; assert sys.flags.isolated and pathlib.Path(labmoor.__file__).parent==pathlib.Path(sys.argv[1]).resolve()','src/labmoor'],check=True); sys.exit(subprocess.call([str(exe),'-I','-B','-c','import sys;sys.path.insert(0,sys.argv.pop(1)); import pytest; sys.exit(pytest.main(sys.argv[1:]))',t.name,'-q','-o','addopts=','-p','no:cacheprovider','--tb=short','tests/test_gate_e.py','tests/test_gate_f.py']))"
```

**其余 Linux 用例复核。** 在全套命令的 `pytest.main` 参数末尾追加 `'-rs','--ignore=tests/test_gate_e.py','--ignore=tests/test_gate_f.py'`。217.68 秒，600 通过、1 跳过（Windows 盘符语法）、1 失败、129 子用例通过，退出 1。此次 `test_exact` 通过，`Inventory.test_link` 在同一 `tests/test_residual.py:144` 断言出现目录 `st_atime` 增加 1 秒。未将分次结果合并成一次全绿。

在同一系统临时目录独立复现。仅用标准库做两次跨秒 `rglob` 和 `lstat`，不加载 LabMoor、不执行探针。目录的 10 个 stat 值中仅索引 7 变化，访问时间增加 1 秒，普通文件状态不变。该行为足以触发原断言。保留这项 WSL 限制，建议另案审查 P02 夹具对读取引起的访问时间变更的判据，同时保留对象、权限、内容、修改及状态变更检查。未改变冻结材料。

```powershell
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 PYTHONPATH=src /usr/bin/python3.12 -B -c "import os,tempfile,time; from pathlib import Path; w=tempfile.TemporaryDirectory(); p=Path(w.name); d=p/'directory'; d.mkdir(); (d/'example').write_bytes(b'abc'); snap=lambda:[f.lstat() for f in sorted(p.rglob('*'))]; a=snap(); time.sleep(1.1); b=snap(); print('directory stat difference', [i for i in range(10) if a[0][i]!=b[0][i]], 'ATIME delta seconds',b[0][7]-a[0][7],'file intact',a[1]==b[1]); w.cleanup()"
```

**本地集成。** 实际使用临时 Git 项目、Unicode 与空格路径、快照发布和复读、SQLite 并发写事务及独立 CLI 子进程。旧 Runner 的 Linux 安装、进程与快照测试仅在临时夹具执行。未用真实终端批准任何生产操作。等待及预留为本地状态，重启、审批到期或断网都不代表已释放占用。

## 分发与冻结身份

build 1.6.1、setuptools 84.2.1、wheel 0.48.0。在忽略目录由 sdist 构建 wheel。`tarfile` 与 `zipfile` 逐字节比对源码、sdist、wheel 和临时解包目录的 54 个模块，核对 sdist 示例与测试清单、排除文档和私有目录。未安装分发包。临时解包路径优先，核对所有已加载 LabMoor 模块来源。`validate`、`env target`、P04 合成 wheel 锁及两份内存归档验证通过。临时 Git 项目中仅刷新[合成样例](../../../examples/queue.synthetic.json)副本的时间，`plan` 选 beta，alpha 有 `VRAM_LOW`，`explain` 与原 JSON 相同。无 TTY 的 `enqueue` 实测退出 3、`OPERATOR_REQUIRED`，`list` 仍为空。

| 本次实物 | 字节 | SHA-256 |
|---|---:|---|
| sdist | 192935 | `ba384c61aea8a03366448a0b1cabb225a171fefbd9784fbd6713d21738d7479e` |
| wheel | 132329 | `623cc7c95a184348e5c01c545a1ccc2102ea105f347c339f8df0fb5908ed111d` |
| p02.1 / v1 | 34612 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |
| p03.1 / v2 | 57461 | `aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604` |

分发包摘要仅指本次构建。按[冻结记录](../P03/protocol-v2.md)复算 7 个向量或身份，复核 3 份历史脚本及 [6 组计量](../P03/closeout.md)一致。协议、两份归档、P02 与 P03 验收和 P04 Batch II–V 失败记录保持不变。

## 独立证据与限制

P05 没有托管运行或现场证据。[50333298110](../P04/batch-i.md)仅适用于 P04 生产版本。未推送、发布、修改现有环境、访问研究节点、查询实卡、提交实验或改变网络配置。

[下一批授权草案与 P05-B 提案](p05-b.md)将本地队列的托管验证、集成开发和真实资源验证分开裁决。

本批只支持受信本地目录和单控制端。CPU、内存看容量，缓存不证明实时空闲。预留按观测来源分开，不能提供独占或抵御同账户篡改。`hold` 仅隔离，不能查证真实回执。更换目标需新计划与批准，现有预留须明确处理。实际提交前仍缺可信环境和资源绑定、远端审批与复检、进程及回执衔接、跨机和 GPU 资格。
