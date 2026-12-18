# P04 环境与逻辑资源 · 资格证据

**当前状态**　[Batch V 现场核查](batch-v.md)在物理基目录检测到其他用户写位，首步拒绝，未到达环境目录。未取得 E0 或静态指纹。[新诊断实现与权限矩阵](batch-v-review.md)仅供资格取证。P04 开放，[ADR-0014](../../adr/0014-local-environments.md)仍为提案。

[Core 限定验收建议](core-proposal.md)将本地生产能力、现场兼容扩展与高级能力分列，等待维护者裁决。阶段依赖不变。

维护者已认可 [Batch I](batch-i.md) 的候选证据、[II](batch-ii.md) 未识别与停止、[III](batch-iii.md) 链接定位，以及 [IV](batch-iv.md) 的链接识别、目标授权和停止处理。保留[离线原型](physical-prefix.md)及 [IV 评审](batch-iv-review.md)。P04 已用 SSH 5 次，无剩余授权。[现场资格边界](qualification.md)与[执行设计](next.md)独立。

## 首版记录 · 以下为 Batch I 之前的本地结果

**2026-12-18 UTC，review-ready 限本地实现。** [操作手册](../../18-environments.md) · [ADR-0014 提案](../../adr/0014-local-environments.md) · [现场计划（已更新）](qualification.md)。当时尚无 P04 托管、真实研究节点、跨节点或 GPU 资格。维护者尚未验收 P04，P05 未开始。

## 基线和候选

- 开始时 `git status --short --branch --untracked-files=all` 只有 `## main...origin/main`。`git rev-parse HEAD origin/main` 和 `git ls-remote --exit-code origin refs/heads/main` 核实已推送基线 `1e2a548722855adcd63ae87b16ddae91ab29f244`。沙箱中的首次远端查询因 Schannel 凭据不可用而失败，获准的只读查询返回上述 SHA。
- `ffc1abfa5cc54656bbf8af885451c7d053bb8648` 为独立的 [P03 验收](../P03/acceptance.md)文档提交。维护者接受限定范围和 ADR-0013，冻结 [p03.1 协议 v2](../P03/protocol-v2.md)。保障 [P02 历史限制](../P02/acceptance.md)与 [P03 Q2 原失败](../P03/q3.md)。两笔 SSH 台账分别为 38/38 和 32/32。没有复用旧许可或读取私有试验台账。
- 受测实现 `f0502c8f39bfa610abfce2c4ca6249d2b1c809eb`。`src/labmoor/environments` 的 Git 树为 `7ffa4d5b5b5fb83884f6349536f6b78ca98efea9`，测试文件 blob 为 `7af57994ac13e0f8e763a0b540a2874cb9452b0c`。CLI 增加独立 env 分支。现有实验构包、执行、传输和协议实现均未修改，无新增依赖或 CI 改动。后续证据提交仅更新文档。
- 设计沿用[已有上游审查](../P00/upstream.md)中的平台锁、缓存边界与输入散列思路。现场审批与外部环境验证互不继承。当前工具不能让冻结 Runner 执行新环境，`ready` 也不授予实验执行权。

## 需求与可观察结果

[30 个新用例](../../../tests/test_environments.py)通过生产 CLI 及核心接口检查以下行为。涉及写入的终端批准由夹具替代，未在真实交互终端完成审批。系统与 Conda 布局、P01 缓存、版本和数据文件使用合成输入。解释器、临时 venv、文件系统、模块加载及子进程为实物。

| 需求与层级 | 用例和实际证据 | 边界 |
|---|---|---|
| R03、R25 · Q24、Q26 · T0/T1 | External 的 system_association、cached_host_authorization、conda_records、missing_and_inaccessible 与 external_venv_drift。显式元数据读取、按批准路径选缓存、拒绝过期、解析失败和匿名替代。实测 .pth 未执行，验证前后外部目录指纹一致，改动模块后拒绝 | 未扫描环境列表或连接现场。合成 Conda 元数据不证明真实 Conda 可用。外部指纹限所查文件 |
| R03 · Q14 · T0 | accelerator_compatibility 分开比较驱动能力、工具链、运行库、框架与 CUDA 构建值。缺失、差异均有诊断。模拟完全相同仍 GPU_UNVERIFIED | 无 GPU 命令、框架安装或执行 |
| R11 · Q13 · T1/T2 | Managed 的 failures_do_not_repair_or_reuse 在创建配置后注入 ENOSPC、KeyboardInterrupt 及构建失败。新前缀均不可用，先前已验证前缀仍可读。failed_import、installed_drift 检查失败未发布就绪，额外文件令复用失效 | 没有耗尽真实磁盘、切断电源或攻击同 UID。失败残件只在测试临时目录 |
| R11、R26 · Q24 · T0/T1 | missing_wheels、incompatible_interpreter、corrupt_locked_wheel、wheel_structure、paths_and_sizes、hardlink_cache、cache_component_symlink。缺锁与缺包同时列出。错误 ABI、平台、来源变更、哈希、RECORD、依赖、越界路径和硬链接均阻止构建 | 首版仅无依赖的纯 Python 单模块 wheel。真实 POSIX 链接只在 WSL 测试 |
| R11、R25、R26 · Q13、Q24 · T1 | real_venv_rebuild_validation_and_reuse 在禁止构建启动子进程及网络连接的夹具下建首份 venv。独立 CPU 验证 E2，复验，同一输入另建独立前缀并验证 E3。同前缀冒充重建被拒。import_network_guard 以构造套接字触发拒绝，不发起外部连接 | E3 仅同机合成包。无 E4、环境迁移、研究项目或敌对代码隔离结论 |
| R12 · Q15 · T0/T1 | Resources 的 absent_version_and_conflicts、binding_and_change、no_fallback。缺失、版本差异、冲突、主机不匹配与内容变化均有诊断。核验后模型字节变化使原绑定失效，文件保留 | 只读指定本机文件。大型数据的外置清单证据不延伸到数据全体 |
| R11、R12、R21、R23 · Q23 · T0–T2 | readiness_observed_binding、expiry_and_changed、changed_test_and_approval 和资源测试核对源码、参数、测试、环境及权重绑定，过期或审批期间修改阻断，旧记录篡改被拒。保留 [v1 提交内容测试](../../../tests/test_execution.py)、[Linux 同 Attempt 冲突](../../../tests/test_runner_linux.py)和[快照输入证明](../../../tests/test_snapshot_linux.py) | P04 只验证本机绑定冲突和就绪前复核。尚未把环境和权重加入真实远端 Attempt，拟议 v3 须另批 |

## 实际回归与修正

Windows 使用已有 Python 3.13.7，pytest 9.2.0、Ruff 0.17.7、mypy 2.4.1。WSL Ubuntu 24.04 使用普通用户及 /usr/bin/python3 3.12.3。下列命令在仓库根执行。

```powershell
$dev = '.venv/p00q-dev/Scripts/python.exe'
& $dev -I -B -m pytest -q -o addopts= -p no:cacheprovider --tb=short
& $dev -I -B -m ruff check .
& $dev -I -B -m ruff format --check .
& $dev -I -B -m mypy --strict src
& $dev -I -B -m mypy --platform linux --strict src
& $dev -I -B -m labmoor validate examples/experiment.toml --json
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 PYTHONPATH=src /usr/bin/python3 -B -c "import sys,unittest;sys.path.insert(0,'tests');unittest.main(module=None,argv=['local','test_environments','test_snapshot','test_snapshot_budget','test_snapshot_linux','test_snapshot_install','test_runner_linux'])"
```

- Windows 全量 **512 passed、64 skipped、85 subtests passed**，83.98 秒。原 62 个平台相关跳过外，新增 POSIX 缓存链接和 venv 解释器链接两项。P04 为 28 通过、2 跳过。WSL 运行 P04 30 项、快照 35 项、P02 LinuxRunner 9 项，**74 项全过**，157.544 秒。该 WSL 解释器没有 pytest，Linux 数字仅对应列出的 unittest 套件。
- 首次全量回归为 510 通过、64 跳过、1 失败。Resources 测试中 Windows 盘符被当成不合法的外部主机路径。修正为只校验非本机映射的盘符或 POSIX 语法，禁止解析或读取其他主机路径。分别加入两种格式和最小 CPU 检查，完成上述复验。开发期间还修复了 argparse 注解在运行时求值导致的导入错误和静态类型问题。
- 初次全仓格式检查发现 P03 协议文档中的合成向量代码需格式化。只调整该示例排版，与已推送基线的 Python AST 相同。重新执行四个向量、固定 RPC 命令和两份 Runner 身份核查，全部一致。最终 Ruff 两项、Windows 与 Linux 两个 mypy 目标各 48 个源文件、示例验证均通过，示例仍为 not_submitted。手册的合成轮包生成与计划预览另在临时目录验证，无前缀创建。

## 打包与离线安装

```powershell
& $dev -I -B -m build --no-isolation --outdir .venv/p04-local-dist
& $dev -I -B -m pip --isolated --disable-pip-version-check install --no-index --no-deps --no-compile --target .venv/p04-local-installed .venv/p04-local-dist/labmoor-0.1.0.dev0-py3-none-any.whl
```

build 1.6.1 从 sdist 构建 wheel，pip 25.2 安装到新的忽略目录。普通分发包可能受时间戳影响。以下哈希对应本次产物。

| 产物 | 字节 | SHA-256 |
|---|---:|---|
| labmoor-0.1.0.dev0.tar.gz | 175309 | `c7a63591199d2da97919e991cc64a590495f96733d1dd204bee86beda29b1550` |
| labmoor-0.1.0.dev0-py3-none-any.whl | 118867 | `a07c001ebc7e6dde8bd877a9a5f87fc49c2d4bb64929ae784283029ff2c75d41` |
| p02.1 冻结归档 | 34612 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |
| p03.1 冻结归档 | 57461 | `aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604` |
| 合成 moorprobe wheel | 924 | `f8755e74a91d65353dc38d161b797800475e76917650597d7ab720d7843a2f5e` |

- 用 tarfile 和 zipfile 将 48 个模块逐字节对照源码、sdist、wheel 与安装目录。核对 sdist 中的测试及 MANIFEST.in 指定示例、排除私有与证据目录。最初检查误以为所有仓库示例均属分发清单，遇到 hosts.toml.example 停止。按实际清单重核，历史的 hosts.toml.example 与 smoke.py 仍未打包。新增示例锁与合成 wheel 完全一致。安装版 target、validate 和两次内存构包通过。
- 两个解释器均以 `-I -B` 启动，显式将安装目录和 tests 置于 sys.path 首位，以 `unittest.defaultTestLoader.loadTestsFromName("test_environments")` 运行并逐一断言 labmoor 模块实际来自安装目录。Windows 30 项中通过 28、跳过 2，30.485 秒。WSL 同一份已安装代码 30 项全过，107.427 秒。未向系统或研究环境安装任何包。

## 变更范围与交接

- P03 独立验收涉及根 README、文档 02/03/05/06/17、ADR-0013 和索引、P03 的 README、acceptance、protocol-v2、qualification 与项目台账。
- P04 实现涉及 `src/labmoor/commands.py`、`src/labmoor/environments/` 下的 __init__、builder、checks、commands、observe、records、spec、wheels、workflow 九个模块，[测试](../../../tests/test_environments.py)、[示例](../../../examples/environment.toml)、MANIFEST.in、FILES.md、README.md、文档 04/05/09/18、ADR-0014 与索引、P03 向量排版和项目台账。
- 最终交接更新 FILES.md、docs/status.md、docs/06-qualification.md，新增本页及 qualification.md。运行 [Gate B 文档检查段](../P01/gb-verification.md)核对 218 个文件、31 条需求、32 个资格用例、21 个固定上游版本、相对链接、语法与行尾。另查 `git diff --check`、`git diff --cached --check`、`git show --format= --check HEAD` 和 `git diff --name-status 1e2a548722855adcd63ae87b16ddae91ab29f244 HEAD`。提交身份与最终精确状态见交接消息。该次本地交接未推送，未派发 CI。
