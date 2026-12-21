# P05 · 节点重接入、同机双卡与训练追踪

2026-12-21 UTC。本地开发快照，按维护者要求保存后暂停。范围限研究执行和配套本机界面。
基线 `78796ec3f04a763a6abaaef1456d2863e6eb5efe`，开始时
`git status --short --branch --untracked-files=all` 仅有 `## main...origin/main`。
本次共 77 个文件，逐项路径由 `git diff --name-status 78796ec3 HEAD` 在本提交重建。
索引见 [FILES.md](../../../FILES.md)。无现场变更、安装切换或推送。

## 需求与验证

| 需求 | 变更与验证 |
|---|---|
| R02、R03、R04、R07、R19、R21、R23 | [ADR-0044](../../adr/0044-node-readmission.md)。`test_research_readmission.py` 和 `test_research_readmission_cli.py` 使用隔离的模拟端点。覆盖早期 3.1 容量组推导、调查过期、挂载编号、路径与身份漂移、在途预留、站点摘要、一次性消费、握手重查和安装答复丢失。 |
| R04、R06、R13、R14、R24 | [ADR-0045](../../adr/0045-dual-gpu.md)。`test_research_dual.py` 模拟两卡、顺序、缺卡、显存和利用率门槛、预留释放、未决状态和 CUDA 身份。 `test_research_multicore.py` 走 3.1、3.3、3.4 连续部署和原记录恢复。Linux `test_research_worker.py` 以独立进程验证各版 CPU 协议。 |
| R01、R09、R10、R12、R15、R28、R29、R31 | [ADR-0046](../../adr/0046-training-progress.md)。`test_research_training.py` 和 `test_research_reading.py` 覆盖本机说明、模板、日志半行、封存截断、来源隔离、指标及进度、过期与重放、超过 16 轮的跟踪和私有授权上限。浏览器夹具验证双卡预览、不同步数的训练与测试指标、按来源切换、曲线和平滑。 |
| R20、R21 | `installation.frozen()` 成功。与 `fcdfc51` 比较，五个冻结文件逐字节一致。保留旧部署与原恢复代码。更新共存检查工具，尚未运行新旧 wheel 互测。 |

## 本地检查

Python 测试均关闭外部 pytest 插件自动加载和字节码写入，使用合成库存和临时控制根。
Linux 从工作树导出受测源码和新测试，在 WSL Ubuntu 24.04 的非 root 账户独立运行。
三份进程夹具使用绝对路径的隔离解释器，路径文件只加入导出的 src 及现有测试依赖。

```text
# Windows, CPython 3.13.7
python -I -B -X utf8 -m pytest -q --tb=short --maxfail=8
python -I -B -m ruff check .
python -I -B -m ruff format --check .
python -I -B -m mypy src --cache-dir <local-cache>
npm.cmd run build
npm.cmd test

# WSL, CPython 3.12.3
/usr/bin/python3.12 -B -X utf8 -m pytest -q --tb=short --maxfail=8 --ignore=tests/test_gate_e.py --ignore=tests/test_gate_f.py --ignore=tests/test_snapshot_linux.py
"$tenv/bin/python" -I -B -X utf8 -m pytest -q --tb=short --maxfail=8 tests/test_gate_e.py tests/test_gate_f.py tests/test_snapshot_linux.py
```

- Windows 通过 1696 项，跳过 106 项，另有 118 个子测试通过，用时 576.64 秒。
- WSL 主组通过 1783 项，跳过 3 个 Windows 专项，另有 129 个子测试通过，
  用时 513.29 秒。独立解释器组 16 项全部通过，用时 88.94 秒。两组合计通过 1799 项。
- Ruff 检查和格式检查通过，mypy 核对 170 个源文件无错误。TypeScript 与 19 个本地
  界面资源检查通过。Chromium 141.0.7390.37 的桌面及移动宽度流程通过。
  合成日志从 64 条采样增至 65 条，单独显示测试集指标，停止跟踪未请求取消。
- [双卡示例](../../../examples/research/dual_train.py)用本机既有 CPU PyTorch、
  CPython 3.12.16、单线程和隔离输出目录运行 `--device cpu --steps 120`。
  41 条训练记录，交叉熵从 1.4155 降到 0.2030，合成测试准确率 0.9141。
  无可见设备时 `--device cuda --steps 2` 拒绝启动。此检查不证明 GPU 执行。

## 恢复材料

| Runner | 字节 | SHA-256 |
|---|---:|---|
| research-3.1 | 122037 | `98aa2571ad5a9acc7db073c0e70048e92b193968f031f05d5cedbd4d8f346547` |
| research-3.2 | 122095 | `528bf4659fd535300448768fc42a57aae10ec27924888f54fe6ba5cc351ded7e` |
| research-3.3 | 123737 | `1e5b2924cc9cbe518a9c86bc1b2295fbd481d762bae535aa6499593da8a146cf` |
| research-3.4 | 125403 | `405fe7cd8fe79c846361fc0926c6fd5393b44a0c73846ed5dfdebf0defa986fc` |

## 尚待复核

- 尚未构建并验证 dev6 安装包与并列版本。保留原控制器和安装，不能将候选源码
  直接作为生产写者。兼容边界见[版本说明](../../26-version-coexistence.md)。
- 站点核验、真实节点重接入、环境与数据复查、真实双卡训练和长窗口跟踪均未进行。
  同机单进程需要训练代码实际分配两张卡。显存预算无法消除 OOM、其他使用者和设备变化风险。
- 已同步日志只能展示明确上报且能识别的字段。历史报告和日志独立显示，未合并推算。
  静默训练需要作者增加定期刷新。操作见[工作台指南](../../23-research-workbench.md)。
