# P01 · 跨平台验收记录 · 2026-12-15

起点 main 干净。HEAD 和本地 origin/main 均为 `91cacde1a6c13728c429d1522182baad3fb6838f`，最近四个提交均保留维护者指定的 Assisted-by 署名。P00 已接受。P01 Core 冻结功能范围，等待修正版本的跨平台复核。可选的 [Gate B](gate-b-preflight.md) 单独评估。未进入 P02。

## 已提交基线的真实 Actions 结果

[Local scaffold checks · 49497253658](https://github.com/LukeBriton/LabMoor/actions/runs/49497253658) 第一次运行，UTC 08:25:48 至 08:26:44，结论 failure。运行、四个 job 及 checkout 日志均核对到上述完整 SHA。未改动 workflow、权限或密钥。

| 作业 | 真实环境 | pytest 9.2.0，收集 246 项 | 后续步骤 |
|---|---|---|---|
| [Windows 3.11](https://github.com/LukeBriton/LabMoor/actions/runs/49497253658/job/152378353664) | Server 2025，Python 3.11.9 | 243 通过，2 跳过，1 失败，3.75 s | lint、格式、mypy、示例验证跳过 |
| [Windows 3.13](https://github.com/LukeBriton/LabMoor/actions/runs/49497253658/job/152378352745) | Server 2025，Python 3.13.17 | 244 通过，2 跳过，4.30 s | 全通过 |
| [Ubuntu 3.11](https://github.com/LukeBriton/LabMoor/actions/runs/49497253658/job/152378353342) | Ubuntu 26.04.1，Python 3.11.18 | 245 通过，1 跳过，2.04 s | 全通过 |
| [Ubuntu 3.13](https://github.com/LukeBriton/LabMoor/actions/runs/49497253658/job/152378353453) | Ubuntu 26.04.1，Python 3.13.18 | 245 通过，1 跳过，2.09 s | 全通过 |

Windows 镜像 20261207.335.1，Ubuntu 镜像 20261129.15.1。四组均安装 Ruff 0.17.7、mypy 2.4.1、LabMoor 0.1.0.dev0。Windows 跳过 Linux 管道选择器和目录描述符。Ubuntu 两组的 test_gpu.py 30 项、test_inspection.py 31 项均显示全部通过，包含 test_concurrent_pipe_limits 和 test_linux_metadata_links。唯一跳过位置为 test_hosts.py 第 561 行的 Windows 盘符语法。工作流检查 editable 源码，不覆盖四平台打包或实际 SSH。

未找到 gh。通过仓库已有认证在内存调用 GitHub API。以下为请求顺序，路径相对该仓库 API。首次匹配运行数为零，核对远端 main 及工作流启用状态后仅触发一次，HTTP 204。下载日志时 Python HTTPS 遇到 SSLEOFError，改用系统 curl 校验证书并在内存解包，未向存储服务转发 GitHub 凭据。未保存原始日志。

```text
GET actions/workflows/ci.yml/runs?head_sha=91cacde1a6c13728c429d1522182baad3fb6838f&event=workflow_dispatch&per_page=10
GET git/ref/heads/main
GET actions/workflows/ci.yml
GET actions/workflows/ci.yml/runs?head_sha=91cacde1a6c13728c429d1522182baad3fb6838f&event=workflow_dispatch&per_page=10
POST actions/workflows/ci.yml/dispatches {"ref":"main"}
GET actions/workflows/ci.yml/runs?head_sha=91cacde1a6c13728c429d1522182baad3fb6838f&event=workflow_dispatch&per_page=10
GET actions/runs/49497253658/jobs
GET check-runs/152378353664/annotations
GET actions/runs/49497253658/logs
```

## 可复现缺陷和最小修正

Windows 3.11 的 test_no_stale_readiness 在模拟的进程禁止钩子处失败。旧规则接受起点与采样时间相等，两个调用若落在同一时钟刻度，上一轮的证据可通过新一轮的时间检查。固定 monotonic 为 50.0 后，在未修改的实现上复现同一调用路径。测试钩子在启动进程前已拦截，没有实际 SSH。日志没有记录该托管机器的具体时钟读数。

现在由 Session 为每次同步调用创建独立对象，Observer 将它绑定到本轮结果。验收时检查对象身份，并保留 PID、计划、时限、存活与地址检查。这个进程内校验不防恶意观察器。两个固定时钟用例分别证明旧证据在尝试 SSH 前被拒、同一时钟刻度的新样本仍被接受。没有扩大 Core、修改对外许可或切换传输。

## 工作树复核

本机 Windows 10 10.0.19045 AMD64，Python 3.13.7，pytest 9.2.0，Ruff 0.17.7，mypy 2.4.1。修复前单项复现失败，新增正向测试最初有局部变量引用错误，已纠正并恢复两个用例各自的清理断言。最终定向 2 项通过，全套 245 项通过、2 项 Linux 专用跳过、3 个子测试通过。lint、格式、原生和 Linux 目标严格类型检查各 16 个源文件、示例 JSON 及 Git 空白检查通过。无本机 Python 3.11 运行证据。

```powershell
git status --short --branch --untracked-files=all
git rev-parse HEAD origin/main
git log -4 --format='%h %s%n%(trailers:key=Assisted-by)'
$dev = '.\.venv\p00q-dev\Scripts\python.exe'
& $dev -I -m pytest -q tests/test_managed.py::test_no_stale_readiness --tb=short
& $dev -I -m ruff format tests/test_managed.py
& $dev -I -m pytest -q tests/test_managed.py::test_no_stale_readiness tests/test_managed.py::test_distinct_samples_on_same_tick
& $dev -I -m pytest -q
& $dev -I -m ruff check .
& $dev -I -m ruff format --check .
& $dev -I -m mypy --strict src
& $dev -I -m mypy --strict --platform linux src
& $dev -I -m labmoor validate examples/experiment.toml --json
git diff --check
```

R01、R02、R19、R20 对应本次观察器与受控子进程验证。R03、R25 及 Q01–Q03、Q26、Q30 子集沿用[既有工程验证](gb-verification.md)。[A-G](gpu-gate.md)逐卡证据有效，退出 6 仅缺默认 Toolkit 元数据。实际 CUDA 运行能力未验证。[故障机](nvidia-incident.md)的 NVML 错配有人工对照，新增分类器仅有合成回归。没有复查两台主机、修复驱动或执行 A2。A2 可另批，非强制退出条件。

## 下一门槛

当前修改尚未提交或推送。需另获批准后对包含修正的实际新 SHA 运行原四组矩阵。进入 [ci.yml](https://github.com/LukeBriton/LabMoor/actions/workflows/ci.yml)，核对 main 指向新 SHA，选择 Run workflow、main、Run workflow。比对 head_sha 和每组 checkout，重点确认 Windows 3.11 两项同刻度测试及两组 Ubuntu 专项。旧 SHA 重跑无法验证新代码。全部通过且无实质缺陷后可提请 Core 评审。无需等待 Gate B。

变更为 src/labmoor/managed.py、src/labmoor/observer.py、tests/test_managed.py、docs/status.md、FILES.md、本记录及 gate-b-preflight.md。历史证据未改写。

按[前轮验证](gb-verification.md)文件及 Git 核对段复查，92 个文件、31 项需求、32 个用例及 21 个固定上游版本均通过，git diff --check 与 git diff --cached --exit-code 均通过。结束时 git status --short --branch --untracked-files=all 如下。

```text
## main...origin/main
 M FILES.md
 M docs/status.md
 M src/labmoor/managed.py
 M src/labmoor/observer.py
 M tests/test_managed.py
?? docs/evidence/P01/gate-b-preflight.md
?? docs/evidence/P01/hosted-91cacde.md
```
