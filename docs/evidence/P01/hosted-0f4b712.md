# P01 Core · 修正版本验收材料 · 2026-12-15

**review-ready，待维护者验收。** 起始 main 干净，HEAD、origin/main 及远端 main 均为 `0f4b712b28dd736f2aaa1b870dcc3675502f4b78`，父提交 `8b577a459afa5fbf8da9bf61569371d0baad728f` 已包含采样绑定修正。历史记录和 Assisted-by 署名保留。P00 已接受，P02 未开始。

## 修正版本的四组实测

[Local scaffold checks · 49504831778](https://github.com/LukeBriton/LabMoor/actions/runs/49504831778) 首次运行成功。UTC 09:10:30 至 09:11:17。workflow_dispatch，运行 head_sha、四个作业 head_sha 与检出日志均对应上述完整提交。[旧版本失败](hosted-91cacde.md)单独保留。

| 作业与链接 | 运行环境 | pytest | 唯一跳过的类型 |
|---|---|---|---|
| [Windows 3.11](https://github.com/LukeBriton/LabMoor/actions/runs/49504831778/job/152404206723) | Server 2025，3.11.9 | 245 通过，2 跳过，4.59 s | Linux 管道选择器、目录描述符 |
| [Windows 3.13](https://github.com/LukeBriton/LabMoor/actions/runs/49504831778/job/152404206621) | Server 2025，3.13.17 | 245 通过，2 跳过，4.25 s | 同上 |
| [Ubuntu 3.11](https://github.com/LukeBriton/LabMoor/actions/runs/49504831778/job/152404205805) | Ubuntu 26.04.1，3.11.18 | 246 通过，1 跳过，3.09 s | Windows 盘符 |
| [Ubuntu 3.13](https://github.com/LukeBriton/LabMoor/actions/runs/49504831778/job/152404206438) | Ubuntu 26.04.1，3.13.18 | 246 通过，1 跳过，2.61 s | Windows 盘符 |

四组均收集 247 项，零失败。Windows 镜像 20261207.335.1，Ubuntu 镜像 20261129.15.1。pytest 9.2.0、Ruff 0.17.7、mypy 2.4.1。四组 lint、格式检查、16 个源文件类型检查及 CLI 示例均成功，JSON 为 ok=true、schema_version=1、execution=not_submitted。

- 运行日志为 pytest 默认进度输出。与该 SHA 的测试定义及完整跳过清单交叉核对，四组 test_managed.py 均全通过，包含 test_no_stale_readiness 和 test_distinct_samples_on_same_tick。两个用例分别验证同刻度旧证据被拒和新采样可用。没有用旧版重跑代替。
- 两组 Ubuntu 的 test_gpu.py 和 test_inspection.py 均全通过，包含 test_concurrent_pipe_limits 和 test_linux_metadata_links。唯一跳过的是 test_hosts.py 中的 test_windows_defaults_import。
- 本次工作流覆盖可编辑安装与源码测试。四平台的分发包安装未重复验证。既有 [Windows 打包证据](gb-verification.md)限于当时版本。没有修改工作流或触发策略。

## 核心验收边界

| 要求 | 证据和判断 |
|---|---|
| R01、R02、R19、R20，Q01–Q03、Q26、Q30 的 P01 子集 | [原有接入与巡检](../../14-host-inspection.md)、[既有工程验证](gb-verification.md)及本次四组源码测试覆盖清单、隔离、超时、失败、离线读取、授权和缓存恢复。新修正消除了跨平台复核阻塞 |
| R03、R25 | [真实逐卡检查](gpu-gate.md)取得两张卡的独立观测。退出 6 只缺默认 Toolkit 元数据。另有[真实基础设施故障](nvidia-incident.md)，分类器仅有合成回归。没有重新连接或运行 CUDA 工作负载 |
| 可选能力 | A2 未执行，真实多机仍需独立许可。[受管网络](../../15-managed-connectivity.md)停在预检。两者均不阻塞 Core 验收 |

## 核验方式和工作树

使用既有认证，在内存发起下列仓库 API 请求。两次按 SHA 查询均未发现现成运行，确认工作流 active 及远端 main 后只发出一次 POST，HTTP 204。结束后只提取限定的测试计数、状态、版本和检出标识。未持久化原始日志或认证信息。

```text
GET actions/workflows/ci.yml/runs?head_sha=0f4b712b28dd736f2aaa1b870dcc3675502f4b78&event=workflow_dispatch&per_page=10
GET actions/workflows/ci.yml
GET git/ref/heads/main
GET actions/workflows/ci.yml/runs?head_sha=0f4b712b28dd736f2aaa1b870dcc3675502f4b78&event=workflow_dispatch&per_page=10
POST actions/workflows/ci.yml/dispatches {"ref":"main"}
GET actions/workflows/ci.yml/runs?head_sha=0f4b712b28dd736f2aaa1b870dcc3675502f4b78&event=workflow_dispatch&per_page=10
GET actions/runs/49504831778/jobs
GET actions/runs/49504831778/logs
```

本轮只更新台账、索引和两份证据。对照[工程验证的文件及 Git 核对段](gb-verification.md)检查文件和链接，94 个文件、31 项需求、32 个用例和 21 个固定上游版本通过。下列本机定向用例均通过，git diff --check 和暂存区检查通过。未提交、推送或发布。

```powershell
git rev-parse HEAD origin/main
git rev-parse HEAD^
git log -3 --format='%h %s%n%(trailers:key=Assisted-by)'
& .\.venv\p00q-dev\Scripts\python.exe -I -m pytest -q tests/test_managed.py::test_no_stale_readiness tests/test_managed.py::test_distinct_samples_on_same_tick
git diff --check
git diff --cached --exit-code
git status --short --branch --untracked-files=all
```

```text
## main...origin/main
 M FILES.md
 M docs/status.md
?? docs/evidence/P01/gate-b-diagnostic.md
?? docs/evidence/P01/hosted-0f4b712.md
```
