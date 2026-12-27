# P08 · research-3.3 状态查询与回执替换

2026-12-27 UTC，独立本机合成复核。起点 `78cc453`，`git status --short --branch`
仅显示 `## slice/audit19`。范围见[协议 v3](../../03-protocol.md#v3-研究候选)和
[ADR-0043](../../adr/0043-research-runtime.md)。本次只增加
[回归测试](../../../tests/test_research_receipt_race.py)和本文。未改生产模块、
Runner 归档或原用例，未接入站点、SSH、GPU、真实数据与控制根。

## 原始证据与归因边界

dev17 的本地 WSL 日志 `nix-run2.log` 第 49–60 行显示
`test_multicore_worker_contract[research-3.3]` 在第 204 行等待终态。
`until` 中的 `status` 收到错误帧，客户端 `wire.response` 报
`RUNNER_INPUT_CHANGED`。这段记录没有文件名、文件身份、事件序号或读写交错时刻，
也没有该次 Attempt 的终态。不能从此推出任务失败或确认该次唯一原因。

对 `0083213` 与 `78cc453` 执行下列比对，无输出，退出 0。

```text
git diff --exit-code 0083213 78cc453 -- src/labmoor/research src/labmoor/private.py src/labmoor/execution src/labmoor/snapshot/policy.py tests/test_research_worker.py
```

- [worker.dispatch](../../../src/labmoor/research/worker.py) 在 `status` 路径读取
  原 Attempt。[Receipt.load](../../../src/labmoor/research/receipts.py) 对
  `receipt.json` 调用 [policy.stable](../../../src/labmoor/snapshot/policy.py)。
  有取消标记时 `pending` 还会检查该标记。原用例未请求取消。
  源码解包另有同名错误，只在 `submit` 时执行。引导失败走独立的 `BOOT_` 错误路径。
- [回执写入](../../../src/labmoor/private.py)在同目录同步临时文件后执行
  `os.replace`。一次路径查询可读到完整文件，但两次查询可能看到不同文件。
  `stable` 比对读前路径、字节数、打开的文件及读后路径。主体完整仍可能因
  文件身份变化而拒绝这次读取。以下实验验证了这个充分条件。原日志没有排除
  其他引起同一路径身份或长度变化的原因。

## 实测

| 需求 | 实验 | 观察 |
|---|---|---|
| R19、R20 | `test_atomic_replacement_during_stable_read` 在读前检查之后、打开之前，以及读完关闭之后、再次检查路径之前，分别用原写入函数替换简化 JSON 夹具 | 两个平台各 4 项。追加事件和字节完全相同的替换均得到 `INPUT_CHANGED`。文件身份确实变化，下一次稳定读取内容正确 |
| R04、R07、R14、R20、R28 | `test_one_frozen_33_status_rejected_then_same_attempt_reconciles` 通过本地管道执行原冻结包、监督者和一个限时合成 CPU 子进程。先核实 RUNNING，再以测试侧 `sys.setprofile` 仅暂停一个状态读者 | 读者已读完整旧文件且文件描述符身份相同。此时放行脚本自然退出，等监督者替换路径再继续。该帧严格报 `RUNNER_INPUT_CHANGED`，没有取消标记。新请求使用原 Run、Attempt 和提交摘要，重放原前缀后仅增加 `exited`，退出码 0，SUCCEEDED |
| R04、R14 | 统计本地管道帧和脚本实际入口次数 | 握手后正好一次 `submit`、三次独立 `status`，请求 ID 各不相同。脚本实际进入一次，未重投 |

冻结归档共 123737 字节，SHA-256 为
`1e5b2924cc9cbe518a9c86bc1b2295fbd481d762bae535aa6499593da8a146cf`。
沿用 [Worker](../../../tests/test_research_worker.py) 的本地管道和 `wslfs`
夹具例外。暂停由测试侧加入单次本地引导进程，未替换读取结果、应答或错误码。
仅监督者发布终态。脚本申请 1 核、64 MiB，未复跑原来的四核执行分支。
这也不验证站点文件系统资格、SSH、传输许可或真实控制器的资源核销。

## 可重复命令

在独立工作树根目录运行。Windows Python 3.13.7、pytest 9.2.0，4 通过，
1 项仅非 root Linux 可运行。Ruff 检查和格式复核通过。

```powershell
$py = 'D:/LabMoor/.venv/p00q-dev/Scripts/python.exe'
$env:TEMP = (New-Item -ItemType Directory -Path 'dist/temp' -Force).FullName
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$env:RUFF_NUM_THREADS = '1'
& $py -I -B -X utf8 -m pytest -q --tb=short --maxfail=8 -p no:cacheprovider tests/test_research_receipt_race.py
& $py -I -B -X utf8 -m ruff check --no-cache tests/test_research_receipt_race.py
& $py -I -B -X utf8 -m ruff format --check --no-cache tests/test_research_receipt_race.py
```

WSL Ubuntu-24.04，非 root，Python 3.12.3、pytest 9.2.0，5 通过。
下列命令仅在本次进程中引用现有测试依赖，使用私有临时目录和单核亲和性。

```powershell
$script = @'
import os, resource, sys, tempfile
assert os.getuid() != 0
os.umask(0o077)
os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
limit = 112 * 1024**2
resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
with tempfile.TemporaryDirectory(prefix="lm-receipts-", dir="/tmp") as tmp:
    os.environ.clear()
    os.environ.update(PATH="/usr/bin:/bin", HOME=tmp, LC_ALL="C.UTF-8", TMPDIR=tmp,
                      PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", OMP_NUM_THREADS="1")
    sys.path.insert(0, "/mnt/d/LabMoor/.venv/p00q-dev/Lib/site-packages")
    import pytest
    raise SystemExit(pytest.main(["-q", "--tb=short", "-p", "no:cacheprovider",
        "--basetemp", tmp + "/tests", "tests/test_research_receipt_race.py"]))
'@
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/python3.12 -I -B -S -X utf8 -c $script
```

## 后续建议

原多核用例只需判断 CPU 契约和最终成功。可在独立测试目录中以有界等待观察
`exited` 已发布，再发一次正常 `status`，严格核对原 `accepted` 前缀和终态。
等待超时、意外拒绝和任何状态错误都应直接失败。不要在通用轮询器或产品里
捕获并忽略 `INPUT_CHANGED`，也不能用同步用的本地文件代替协议证据。
实际运行中的不确定结果仍须按原权限另行核对原 Attempt。
