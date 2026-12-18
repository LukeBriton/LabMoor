# P04 · Batch II 只读核查工具审查

基线 `b51d2017486fee2a4310bd3ea16b2bd2c1b227f2`。维护者接受 [Batch I](batch-i.md) 为资格证据。按[合并提案](qualification.md)选一处 HOME 下的现有前缀，以下是有条件的现场材料，**本页不授予连接权**。本次不改产品实现、冻结协议或历史 Runner。工具只供本批取证，不随 wheel 分发。

## 两步，最多两次连接

1. 只用[原 P01 程序](../../../src/labmoor/_probe.py)和原参数。输入恰为单一路径，禁用可选系统与 GPU 查询。只接受原架构、Linux、一个 Conda 标记和符合原模式的元数据提示。独立私有目录中按最新授权和原绑定保存一次观察，原库存与两类隔离状态仍须逐次复核。P01 缓存有效期 300 秒，越期停止。仅以 [observe.cache](../../../src/labmoor/environments/observe.py)核对该唯一 ID 与授权路径，保留观测时间。没有已核实的项目声明，不伪造项目计划或代答 CLI 审批。
2. 首步通过后才可用 [conda_read.py](conda_read.py)。标准输入只接受不带 LF 的规范 ASCII JSON，两个字段为同一 HOME 相对路径 `prefix` 和 `system`。后者对私有旧证据中 UID、HOME 路径与设备、inode、权限、系统解释器版本、实际路径、SHA-256、设备、inode、大小、权限和架构按序编码并散列。在读取目标前与本次实测相等。旧记录仅作预期值。把本次前缀路径、逐级目录身份、包记录和文件观测另作独立指纹，不将历史事实冒充当前状态。

| ASCII/LF 源文与远端命令 | 字节 | SHA-256 |
|---|---:|---|
| P01 源文 | 11607 | `96515264a1104fe8059094d431f06900982c0cf77e58855af78372fa64648c07` |
| P01 命令 | 11643 | `9f8a4569560815b2441e36e28ba2b728804012c76dd19e75609b0f915b2a0856` |
| 第二步源文 | 12099 | `c8ab2f6ecfcf11d3a5ca36493cae2bdaa98c3711b7b73cceab3bea935693ed34` |
| 第二步命令 | 12135 | `1ccfe12dd28d2ee09ff408063a1c08b401a4e8e285aed6fa0a9b6be2638fe78b` |

两条命令均由固定前缀 `exec /usr/bin/python3 -I -S -B -c ` 和完整源文的 `shlex.quote` 构成。路径和请求只经 stdin，绝不插入命令。实值、输入摘要、主机及账户、profile、私钥引用的文件标识、系统客户端、完整信任文件与固定密钥、参数、时限和预算只绑定到私有清单。原 Windows 控制端，原 external-overlay 已存在才可使用，不改网络。每步前复核绑定、隔离、路由及清单。原 SSH 策略，连接 5 秒、客户端 20 秒，进程启动即计次，无重试。

## 可读集合与拒绝边界

- 仅单一指定前缀。逐段目录描述符、禁止跟随链接。目录名不作命令参数。深检只查 history 文件状态、conda-meta 下直接 JSON、由唯一 Python 记录确定的一个 site-packages 下直接 dist-info/METADATA、bin/python、torch、numpy、packaging 三个可选 __init__.py 和对应版本 libpython.so 的文件状态。禁止激活、运行前缀 Python、执行 .pth、导入环境包、加载环境原生库、读取项目文件、使用 GPU 工具或回显包源 URL。
- 仅对所选前缀内用户拥有的已列普通文件接受多链接。限制权限、设备和大小，核对具名路径及打开文件的设备、inode、权限、链接数、大小和变更时间，逐件散列。不解析硬链接的其他名称。仅对 bin/python 允许最多两跳、同一 bin 内的裸文件名 python3 或匹配已读版本的 python3.x，核对链接文本和身份。libpython.so 的链接只记状态。其余被读取的链接、特殊文件、越界、切换及错误归属拒绝。此例外仅适用于本次只读观测。不能证明内容的来源、同 UID 排他性、间接依赖稳定性或全树原子一致性。不得据此放宽生产导入或受管安装限制。
- 两个元数据目录各最多 2048 项。单件 2 MiB、总 16 MiB，每个模块入口 4 MiB，解释器 128 MiB。第二步 12 秒闹钟、CPU 10 秒、地址空间 256 MiB、禁用 core。记录进程 CPU 时间和峰值 RSS。独立统计 Conda 与 Python 分发，分发名统一小写和分隔符。同来源重复、跨来源同名异版本、两步 Python 或 torch 线索不一致即停止。pytorch 与 torch 保留各自来源。命名一致不证明 ABI 或运行兼容。
- [双流取证](field_capture.py)只接收已启动的子进程。stdout/stderr 各限 65536/8192 B，超出即终止，分开记录时长、退出、发送和捕获完整性。[响应检查](field_check.py)要求退出 0、空 stderr 后才核验单行 JSON，第二步至多 8192 B，复核请求摘要、时钟、字段、资源上限、指纹和已有线索。任一异常封存证据即停，不自动修复。无远程文件写入或清理设计。
- 当前没有授权的数据或模型路径。普通 WSL 1 的本机探测不支持 Landlock（查询返回 ENOSYS），本机也无可供验证的隔离运行器。这不能判断 p10 的内核。未具备经实测的只读文件系统、设备与网络隔离、单核和内存限制组合，不能依靠环境变量和审计钩子批准环境 Python。CPU 验证与合成构建不纳入此次申请。HOME 外的机制未启用。

## 离线复验

```powershell
& '.venv/p00q-dev/Scripts/python.exe' -I -B docs/evidence/P04/check_capture.py -v
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 /usr/bin/python3 -I -S -B docs/evidence/P04/check_conda_read.py -v
```

[Windows 3 项](check_capture.py)覆盖独立双流、退出、噪声、边界与溢出、超时和直接进程回收。[WSL 10 项](check_conda_read.py)覆盖合成 Conda、解释器及库链接、硬链接与替换、目录和文件上限、冲突、错误类型、权限、Shell 引号、恶意输入、响应格式和过期。实际执行固定命令及临时夹具，不连接 SSH。首次夹具跨目录重命名遇 WSL 权限错误，改用同目录新链接直接测试拒绝。最终两套均通过。
