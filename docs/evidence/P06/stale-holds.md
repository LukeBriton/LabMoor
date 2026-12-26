# 同机入口在调查过期后的预留显示

2026-12-26 UTC，基线 `fe8d803`。依据
[ADR-0042](../../adr/0042-resource-capacity.md) 中按主机、容量组或启动身份
合并计算预留的规则，核对 P05 放置计划和 P06 工作台。此次只处理本机预览，
未改变 Runner、存储计费、审批权限或协议。

## 复现

在临时控制根给同一合成节点建立 A、B 两个已核验入口。它们的逻辑名和地址都不同，
部署证明中的启动身份相同。A 预留 2 核、8192 MiB。B 最新系统观测为 4 核、
12288 MiB，调查恰好达到 3600 秒有效期。通过 B 预览另一项 3 核、8192 MiB 的任务。

| A 的状态 | 节点页的预留数 | 修正前 B 显示的预留数和余额 | 修正后 B 显示的预留数和余额 |
|---|---:|---|---|
| 已确认运行 | 1 | 0，4 核、12288 MiB | 1，2 核、4096 MiB |
| 提交应答丢失 | 1 | 0，4 核、12288 MiB | 1，2 核、4096 MiB |
| 请求取消，等待确认 | 1 | 0，4 核、12288 MiB | 1，2 核、4096 MiB |
| 已明确拒绝启动 | 0 | 0，4 核、12288 MiB | 0，4 核、12288 MiB |
| 独立机器对照，提交应答丢失 | 0 | 0，4 核、12288 MiB | 0，4 核、12288 MiB |

修正前，遇到过期调查会在填写启动身份前结束检查。同机但不同地址的预留因此
没有计入该候选。修正后，前三项同时列出 `CPU_RESERVED` 和 `MEMORY_RESERVED`。
五项仍全部为 `BLOCKED`、`SURVEY_STALE`，无目标、无合同、不能提交。
刷新调查后分别得到相同的预留与余额。提交未确认的原尝试只发出过一次提交。

## 适用范围与保留边界

- 只在没有可执行候选的预览里，对因 `SURVEY_STALE` 阻塞的入口重算预留。
  要求系统观测新鲜，原调查的绑定、范围、启动身份、存储证明与已核验部署相符。
  同一读取快照内的历史身份仅用于扣减，未写入该候选的观测、目标或放置授权。
  未核实身份仍不提供可调度数值。未来时间、过期系统观测、冲突的启动或存储身份
  不能据此建立关联。
- **混合计划如有可执行候选，仍保留原字节。** 审批时会逐字节核对所有候选，
  更改其中的阻塞备选会让原来有效的审批失效。这类备选的余额仍可能漏计同机预留。
  需查看对应节点页或按原授权刷新调查后重新评估。没有重写旧计划或放宽原审批核验。
- 在独立合成夹具内加载 `fe8d803` 的旧 `planning.py`，生成包含可执行候选的混合计划
  和完全阻塞的计划。当前源码重新读取两份历史记录，编码逐字节一致。旧混合计划的
  摘要通过原 `planning.verify`。固定输入和时间，另比对混合可执行计划、离线草稿、
  CPU 等待和可执行、调查与系统观测均过期、首项 GPU、共用 GPU、GPU 忙共 8 组，
  新旧计划编码相同。

## 回归命令和结果

```sh
python -I -B -m pytest -q -p no:cacheprovider tests/test_research_stale_holds.py tests/test_research_budget.py tests/test_research_reservation_view.py tests/test_research_plan_replay.py tests/test_research_local_drafts.py tests/test_research_runtime.py tests/test_research_offline_history.py tests/test_research_backup.py
ruff check src/labmoor/research/planning.py tests/test_research_stale_holds.py
ruff format --check src/labmoor/research/planning.py tests/test_research_stale_holds.py
python -I -B -m mypy --strict src/labmoor/research/planning.py
```

[新增 12 项测试](../../../tests/test_research_stale_holds.py)覆盖在途、失联、取消、
明确拒绝、独立机器、证明变化、等待与可执行混合候选及离线草稿。
上述 8 组文件在 Windows Python 3.13.7 上通过 62 项，跳过 1 项 POSIX 目录权限测试。
非 root WSL Ubuntu 24.04、Python 3.12 使用现有测试路径和 `-B` 运行，通过 63 项。
Ruff 检查和格式检查、严格 mypy 通过。全部使用本机临时账本和合成传输，
未连接真实研究节点，未验证真实硬件或跨控制器调度。
