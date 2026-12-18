# P04 · Batch I 审查与托管验证

2026-12-18 UTC。维护者认可[首版本地实现](README.md)作为资格候选。P04 仍开放，[ADR-0014](../../adr/0014-local-environments.md)仍为提案。研究节点 SSH 0 次，传包 0 B。下一步见[合并现场申请](qualification.md)。

## 范围与可复核基线

- 初始 `git status --short --branch --untracked-files=all` 仅 `## main...origin/main`。`git rev-parse HEAD origin/main` 和 `git ls-remote --exit-code origin refs/heads/main` 三者均为 `2f5b829efe2c3490754ccaf1029ced325a19dbc4`。首次沙箱查询因 Schannel 凭据不可用而停止，获准只读查询核实。与 `f0502c8f39bfa610abfce2c4ca6249d2b1c809eb` 的差异仅为文档。
- 受测修正 `be380e7ed35d5c9db0229fc46bf7cfe0f7fe1d8e`，环境模块树 `e893863113d90133617922eb81e42499a9fe80f2`，[测试](../../../tests/test_environments.py) blob `78447bc7c8dda671f9b7a9b777f1d38a9eebb784`。只改 `src/labmoor/environments/` 下 builder、checks、observe、spec、workflow 五个模块，测试、[操作契约](../../18-environments.md)和 ADR-0014 共八个文件。自动审批最初未识别附件的推送许可而拦截，维护者直接确认后一次普通快进。推后本地、跟踪引用、实际远端 main 与上述受测 SHA 一致，工作树干净。随后的取证文档独立提交在本机。
- 未改依赖、打包定义、CI、协议或历史材料。[P02](../P02/acceptance.md)、[P03](../P03/acceptance.md)限定验收及 [P03 Q2 失败](../P03/q3.md)保留。按文档复算两份冻结归档、三个固定脚本、协议示例及六组传输总量。未使用旧 SSH 额度。

## 审查结论与回归

[首版需求矩阵](README.md)继续适用。本次在 `Review` 增加 8 项，无新增跳过。修正前首轮 6 项中有 4 个用例主体和 4 个子用例失败，保留以下复现和处理。超时回收及复建差异注入随后加入。用例覆盖 Windows、Linux 上的临时目录，真实 Conda 现场与人工终端审批仍未验证。

| 需求和风险 | 结果、处置与对应 test 方法（省略 test_） |
|---|---|
| R03、R25 / Q24、Q26 分发身份 | `name_alias_and_conflict` 和 `duplicate_conda_builds` 复现大小写、连续分隔符别名及同版本多构建的漏报。使用统一比较键，声明及同来源重复均拒绝。跨来源只允许相同版本。保留元数据原文摘要检测其他变化，不能证明两个来源的二进制等价 |
| R03 / Q24 外部布局 | `unverified_conda_layout` 确认原有硬链接拒绝与仅 .so 入口未知，保留限制。只有 Linux venv 可再批准直达绝对解释器链接。外部 Conda 可能依赖共享硬链接、软链、非标准布局、原生库或激活变量。仅允许显式根、解释器和 site，不加载 .pth 或执行 activate。不能为通过验证改动既有环境 |
| R11、R26 / Q13、Q24 构建与复用 | `independent_module_substitution` 在安装返回后替换模块，原实现会接受新基线。现另读锁定 wheel 对照 site 内容与成员集合，失败前缀不复用。`reconstruction_requires_same_validation` 注入不一致验证值，拒绝 E3。原 `real_venv_rebuild_validation_and_reuse` 实际重建和复验仍须通过 |
| R11、R25 / Q13、Q24 CPU 验证 | `validation_output_limits_and_noisy_imports` 覆盖原 stderr 噪声漏检、两路超限误判和导入 SystemExit(10) 误报解释器。现分路各限 4096 B，严格校验预期 stdout、空 stderr 和真实退出码，仅给分类诊断。`direct_validation_timeout_is_reaped` 将 10 秒等待缩至 0.5 秒，确认带休眠模块的真实子进程已退出且双管道关闭。回收等待有独立时限，不能保证收回后代进程。Python 审计钩子不提供沙箱 |
| R03、R11、R12、R21、R23 / Q15、Q23、Q24 就绪含义 | `smoke_scope` 覆盖空导入。`ready_scope` 区分解释器与附加指定导入，固定摘要只能验证已知计算。`project_compatibility=unverified`，`execution_authorized=false`。沿用 Resources、drift、审批和失效回归。资源版本清单仅证明清单。未运行项目、读取实际训练数据、加载模型或把环境绑定加入远端 Attempt |

**解释等级时须带上测试范围。** 缓存或尚未验证的关联与构建最多 E0。本地 E1–E3 仅对声明绑定的解释器和实际导入检查成立，不能推导[目标设计](../../09-environment-management.md)中的完整项目兼容性。E2 另具受管锁、清单和运行时。E3 复核旧前缀，独立新前缀须具有同一配置、解析、包版本、解释器与导入入口摘要和验证结果。路径敏感的脚本与配置允许不同，每份受管树都要保存自己的基线。复用再核整树和测试，无需用缓存修补。外部指纹只覆盖批准文件和身份，不能发现全部间接依赖漂移。采样时刻单列，P01 缓存保留原观测时间。无 E4。

## 本机、安装版和冻结身份

沿用[本地命令与套件](README.md)。Windows 使用既有 CPython 3.13.7，WSL Ubuntu 24.04 以普通用户执行系统 Python 3.12.3。Windows 本机未验证 3.11，见下方独立托管记录。

| 操作 | 实测结果 |
|---|---|
| `python -I -B -m pytest -q -o addopts= -p no:cacheprovider tests/test_environments.py --tb=short -k Review` | Windows 8 通过、30 未选、4 子用例通过，12.83 秒 |
| `python -I -B -m pytest -q -o addopts= -p no:cacheprovider --tb=short` | Windows 520 通过、64 跳过、89 子用例通过，98.98 秒 |
| WSL unittest，test_environments、test_snapshot、test_snapshot_budget、test_snapshot_linux、test_snapshot_install、test_runner_linux | 38 + 35 + 9 共 82 通过，206.173 秒。仅所列套件 |
| `ruff check .`、`ruff format --check .`、`mypy --strict src` 及 `mypy --platform linux --strict src` | 通过，候选 201 个文件格式合规，加入取证文档后本地复查 202 个文件，两个类型检查目标各 48 个源文件 |
| `python -I -B -m labmoor validate examples/experiment.toml --json` 及手册 TOML、合成 wheel、预览命令 | 通过，not_submitted，预览不创建前缀 |
| 已安装 wheel 的 test_environments，隔离解释器显式优先加载安装目录及 tests | Windows 36 通过、2 跳过，43.696 秒。WSL 同一安装目录 38 通过，158.981 秒。逐模块断言导入来源 |

```powershell
$dev = '.venv/p00q-dev/Scripts/python.exe'
& $dev -I -B -m build --no-isolation --outdir .venv/p04-b1-dist
& $dev -I -B -m pip --isolated --disable-pip-version-check install --no-index --no-deps --no-compile --target .venv/p04-b1-installed .venv/p04-b1-dist/labmoor-0.1.0.dev0-py3-none-any.whl
```

从 sdist 构建 wheel，安装到全新忽略目录。tarfile、zipfile 核对清单、示例和测试，48 个模块在源码、sdist、wheel、安装目录中逐字节一致，私有目录及证据未打包。安装版 target 与示例验证成功，合成锁与夹具一致。源码与安装版分别在内存调用 `archive(snapshot=False)` 和 `archive(snapshot=True)` 核验。前两项为本次构建实物，未承诺普通分发包可逐字节复现。

| 产物 | 字节 | SHA-256 |
|---|---:|---|
| labmoor-0.1.0.dev0.tar.gz | 177232 | `86d67ec7b4c0f32155e06ca8280797bdf7dc8a6984882b1345b42bda5a3498a5` |
| labmoor-0.1.0.dev0-py3-none-any.whl | 119745 | `3605f0399f02d570863bd0876512466132f634050a7c4bfc2cffcd6e9259310e` |
| p02.1 / v1 | 34612 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |
| p03.1 / v2 | 57461 | `aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604` |

## GitHub Actions · 单次托管取证

先查候选的 workflow_dispatch 与全部事件，均无已有运行。复核 main 与 [ci.yml](../../../.github/workflows/ci.yml)（active，blob `880faee435ebfa0502cdc0f3ce9853e0034b1cc9`）后仅派发一次，HTTP 204。[运行 50333298110](https://github.com/LukeBriton/LabMoor/actions/runs/50333298110)，Local scaffold checks #8，attempt 1，main，16:02:22–16:05:10 UTC，success。无重跑、权限或配置变更。

工作流以及四个作业 API 的 `head_sha` 均为 `be380e7ed35d5c9db0229fc46bf7cfe0f7fe1d8e`。表中检出值来自各自 checkout 末尾 `git log -1 --format=%H` 的下一行，均完整比对一致。每格 12 个步骤全部成功。

| 镜像 / setup-python 与 pytest 实测 CPython | 作业 | 实际检出 | UTC 起止 | 收集 / 通过 / 跳过 | pytest 耗时 |
|---|---|---|---|---|---:|
| Windows / 3.11.9 | [155266378713](https://github.com/LukeBriton/LabMoor/actions/runs/50333298110/job/155266378713) | `be380e7ed35d5c9db0229fc46bf7cfe0f7fe1d8e` | 16:02:25–16:05:10 | 584 / 520 / 64 | 118.88 s |
| Windows / 3.13.17 | [155266378887](https://github.com/LukeBriton/LabMoor/actions/runs/50333298110/job/155266378887) | `be380e7ed35d5c9db0229fc46bf7cfe0f7fe1d8e` | 16:02:25–16:04:56 | 584 / 520 / 64 | 116.92 s |
| Ubuntu / 3.11.18 | [155266378828](https://github.com/LukeBriton/LabMoor/actions/runs/50333298110/job/155266378828) | `be380e7ed35d5c9db0229fc46bf7cfe0f7fe1d8e` | 16:02:29–16:03:46 | 584 / 545 / 39 | 58.36 s |
| Ubuntu / 3.13.18 | [155266378157](https://github.com/LukeBriton/LabMoor/actions/runs/50333298110/job/155266378157) | `be380e7ed35d5c9db0229fc46bf7cfe0f7fe1d8e` | 16:02:30–16:04:01 | 584 / 545 / 39 | 74.70 s |

- 四格 Actions runner 2.338.2。Windows Server 2025 10.0.26100，windows-2025-vs2026 20261213.340.1。Ubuntu 26.04.1 LTS，ubuntu-26.04 20261214.36.1。checkout@v4 `11d5960a326750d5838078e36cf38b85af677262`，setup-python@v5 `a26af69be951a213d495a4c3e4e4022e16d87065`。日志均提示两个 Action 声明 Node 20、实际强制 Node 24。后续维护事项，本批不改工作流。
- 逐格检查 `pip install -e ".[dev]"`、`python -m pytest` 和各步骤输出。labmoor 0.1.0.dev0、pytest 9.2.0、pluggy 1.7.0、Ruff 0.17.8、mypy 2.5.0。四格 `ruff check .` 通过，`ruff format --check .` 均 201 个文件，`mypy src` 均 48 个文件无错误，`labmoor validate examples/experiment.toml --json` 均 ok=true、schema_version=1、execution=not_submitted。未从日志确定 pip 精确版本。
- 原 576 项加 8 项回归，每格新增项全部通过。Windows 的 test_environments 行 36 个通过标记，2 个跳过为 POSIX 缓存路径链接和 Linux venv 解释器链接。Ubuntu 行 38 个通过标记。结合收集、逐文件标记及跳过原因，四格均执行真实 venv、安装、CPU 导入、独立重建、复用、超时回收与新增负例。Windows 两个 Python 版本均采用相同控制端/子进程 ABI 取值规则（SOABI 为空则取 cache_tag）。未从日志推断具体 ABI 值。
- 四格共有 38 个需要非特权 Linux 3.12 条件的历史夹具未运行，cleanup 10、gate_b_file 8、gate_c_install 14、residual 6。Ubuntu 另跳 Windows 盘符 1。Windows 另跳上述两项、Linux 管道选择器 1、目录描述符 1、LinuxRunner 9、快照安装 5 和 Linux 快照 8。逐项核对无额外跳过。未把子用例另计入收集数。
- 四格 Gate E 各 6 通过。Ubuntu 两格 [LinuxRunner](../../../tests/test_runner_linux.py) 各 9 通过，[安装](../../../tests/test_snapshot_install.py)各 7 通过（含 5 项普通 Linux 用户实测），[快照流程](../../../tests/test_snapshot_linux.py)各 8 通过，另有快照基础 17、预算 3。覆盖临时目录排他安装和读回、真实脱离进程、断联校对、取消与快照隔离。系统 Runner 入口使用 `/usr/bin/python3`，日志没有证明其具体版本。矩阵的 setup-python 版本只用于标注所见测试解释器。没有现场 SSH 或 GPU 实测。

## 现场准备与交接

离线复核[首检范围及合并上限](qualification.md)。在 WSL 临时合成 HOME 仅调用 P01 函数，核对 `scope_info` 拒绝绝对、上级、空段、单点与超长段，`inspect` 和 `observations.validate` 接受单个合成 Conda 标记及 dist-info 线索，同一包的两个不同版本导致未知，链接前缀未被跟随。复算探测器、命令和合成请求。没有可用的真实授权前缀，未凭示例选择。只读首检以外的适配器与材料仍待评审，不能用环境管理验证代替实际实验。

证据提交只涉及 FILES.md、docs/06-qualification.md、docs/09-environment-management.md、docs/status.md 及 docs/evidence/P04 下 README、batch-i、qualification。执行[文档检查](../P01/gb-verification.md)核对 219 个文件、31 条需求、32 个资格用例、21 个固定版本、相对链接、语法与行尾。另查 `git diff --check`、`git diff --cached --check` 和 `git show --format= --check HEAD`。本地证据提交不推送。P04 待现场验证及维护者裁决，P05 未开始。
