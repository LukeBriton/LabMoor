# P08 · 合成分类器的本机进程执行

2026-12-26 UTC，dev9 开发候选。[ADR-0061](../../adr/0061-local-executor.md)
仍为提议。使用独立临时控制根、合成数据和本机解释器，未连接实验室服务器。
Windows 3.13.7 与非 root WSL Ubuntu 24.04 的 Python 3.12.3 均通过。

## 复核结果

| 范围 | Windows | WSL |
|---|---:|---:|
| 执行器、续算和训练三个测试文件 | 127 通过，27.19 秒 | 127 通过，22.71 秒 |
| 四个直接子进程并发，含初始化、写入、停机、离线核验 | 3.587 秒 | 2.492 秒 |

127 项中有 85 项来自新文件。两端使用 pytest 9.2.0，无跳过。Windows 使用已有开发环境。
WSL 的系统 Python 没有 pytest。将已有环境中的 pytest、_pytest、pluggy、packaging、
iniconfig、pygments 和 py.py 的纯 Python 文件复制到一次性 Linux 目录，测试进程把
该目录加入自己的搜索路径。源码和测试也复制到临时目录，禁用字节码写入和测试缓存。
训练子进程不继承测试进程的搜索路径，无需安装测试依赖。两端执行相同的测试选择。

```sh
python -I -B -X utf8 -m pytest -p no:cacheprovider -q \
  tests/test_controller_executor.py --tb=short \
  tests/test_controller_continuation.py tests/test_controller_training.py
ruff check --no-cache src/labmoor/controller/executor.py tests/test_controller_executor.py
ruff format --check src/labmoor/controller/executor.py tests/test_controller_executor.py
MYPYPATH=src python -m mypy --strict src/labmoor/controller/executor.py
```

Windows 的 Ruff 和严格 mypy 检查均通过，mypy 缓存放在隔离开发目录。
训练源码与 dev8 相同，SHA-256 为
`b7ea17b89b17090114cfacc5c10ca2bb88653351087ee1ab983381fb22b8d929`。

## 需求与试验

| 需求子集 | 实际观察 |
|---|---|
| R04、R06、R17、R30 · 唯一写者与取消 | 真实 SQLite 批准并领取后才启动。第二轮请求取消时子进程仍在运行，`persist` 返回假，任务仍为 CANCEL_REQUESTED，只有第一轮入库。等到退出值为零、管道关闭、工作目录收回后才观察到 CANCELLED |
| R06、R14、R21 · 不明退出与恢复 | 在真实子进程已退出后，注入等待证据缺失、不能确认收回或读写线程未结束。返回 EXECUTOR_UNCONFIRMED，末轮不交付。工作线程的两项实测分别保留 RUNNING 和 CANCEL_REQUESTED，服务停止。重开保留原 Attempt、第一轮及检查点，转为 INTERRUPTED，没有重新领取 |
| R18、R24 · 续算与输入 | 对照训练逐点和逐个检查点的规范字节相同。子进程内观察绝对轮次，传入第 3 轮检查点后仅计算 4、5、6。程序或身份不符、用布尔值冒充轮次、摘要变化或参数越界均拒绝。独立测试副本中的失效字节码未替代已核验源码 |
| R20、R21 · 故障边界 | 实际子进程退出、阻塞、输出截断或过长、末轮后追加数据、输出末轮后非零退出均未发布虚假成功。确认失败时分别记录 EXECUTOR_TIMEOUT、EXECUTOR_INVALID、EXECUTOR_EXIT 或 INPUT_CHANGED。已核验的前缀可以保留 |
| R02、R06、R19 · 执行环境 | Windows 虚拟环境的启动器和真正运行 Python 的进程号不同。直接启动同一底层解释器后返回的身份与创建的子进程一致。测试核对固定参数、最小环境、空工作目录、含中文与空格的路径及错误脱敏 |

父进程崩溃试验用独立测试进程发出一次请求，收到第一轮后直接 `os._exit`。
子进程入口在固定程序返回后向测试目录写一个退出标记。两端都读到零，未用 PID
查找或清理其他进程。另有独立试验只发送一轮请求便关闭输入，仅收到该轮。
阻塞、格式错误、丢失退出证据等故障均由测试替换入口或观察函数触发。

## 并发检查

在两端复制同一份源码，构建摘要
`33e43754136a43fc8c8a7784a8812df29894879124546faf0d057184d69a0881`。
使用 `store.initialize` 新建容量 4 的临时根，登记一个项目，经操作层逐项起草、
批准和入队。下列各行依次为种子、以千分之一为单位的学习率、总轮次。

| 种子 | 学习率参数 | 轮次 |
|---:|---:|---:|
| 0 | 1 | 8 |
| 7 | 50 | 8 |
| 17 | 100 | 8 |
| 999999 | 1000 | 200 |

使用 `worker.running` 的四条真实服务线程。在每个管道打开后、首次请求前用测试
屏障同步，核对四个不同的直接子进程。操作层读到四项成功，SQLite 保存 224 个点，
退出值全部为零，四个工作目录均缺位。在线核验和停机后 `store.offline` 核验一致。
每个平台仅计一次，结果不用于推断相对性能、分配到的物理核心数或吞吐上限。

## 边界与变更

单项时限上限为 120 秒，计时使用单调时钟。管道读写交给独立线程。回收时关闭输入，
先等待 0.5 秒，必要时只通过自建直接子进程句柄终止，再等待最多 2 秒，线程回收
最多再等 1 秒。操作系统的解释器创建或磁盘调用卡死不具备硬实时保证。
父进程崩溃可能留下空目录。程序只尝试移除自己的空临时目录。
同账号、管理员、恶意本机代码和被替换的系统解释器不在防护范围。
本次没有通用用户程序、真实科研数据、网络、远端 Runner、GPU 或发行包资格结论。

开发起点为 `candidate/p08-local` 的 `cbab8b8` 与并行工作树，复核时分支到达
`95705cc`。本增量仅含以下文件，工作线程及调度集成由负责人另记。

```text
## candidate/p08-local
?? docs/adr/0061-local-executor.md
?? docs/evidence/P08/local-executor.md
?? src/labmoor/controller/executor.py
?? tests/test_controller_executor.py
```
