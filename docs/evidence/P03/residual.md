# P03 · 最终只读残留清点申请

**未授权，未执行。** [现场验证](field-matrix.md)已用 30/32 次 SSH。只请求另批一次检查。即使成功也须停止，最后一次清理须基于实际清单另审，当前没有删除授权。

## 拟议范围

原 Windows 控制端上，按 Q5、Q6、[首批交接](field-a.md)、第二批汇总及独立试验台账逐项复核。已离线保存三份私有材料，分别为规范 stdin、完整命令和 `review.json`。复核清单 SHA-256 为 **`cb15c8c153cd6f585161f66ed2344e4e189d6c310f4296bc0d0372448b0e70b3`**。它绑定本次两项 Run、Attempt、提交、审批、输入证明、历史进程身份、原控制端、台账摘要、SSH 参数、相对路径集合及下列材料。未写入原 P02 库存或台账。

| 材料 | 字节 | SHA-256 |
|---|---:|---|
| [residual.py](residual.py) 原始 ASCII，LF 含末尾换行 | 12064 | `0127e13b9657cfcb0fd72f94dd96ba657c5811b9ba30c56bcc26a611631dd517` |
| 完整远端命令 | 12165 | `3e4f1de6b89a76b0442e94797b561b5199b16f02c7a8696c53b759941699b161` |
| 单行规范 JSON 输入含末尾 LF | 883 | 摘要与内容只在私有目录 |

命令取固定前缀 `exec /usr/bin/python3 -I -S -B -c `、完整脚本的 `shlex.quote`、一个 ASCII 空格和原始输入的 64 字符小写 SHA-256。已核对拆词往返与 Windows 命令行长度。不得另拼接脚本、阶段参数或备用命令。

### 请求重建

所有摘要均为 SHA-256。JSON 使用 ASCII 转义、键排序、紧凑分隔符、禁用非有限数。下表的内部摘要不带换行，最外层 stdin 恰加一个 LF。脚本最多读 2049 B 检测越界，在解析前验证完整输入摘要。派发前必须从原始记录重算并逐字节比对。

| 字段 | 唯一批准候选 |
|---|---|
| account | [Q6 安装](q6.md)前后使用的 13 项身份绑定，含原账户、boot、HOME 和解释器 |
| created | 按顺序对 Q6 原始响应的根和归档四项身份数组分别规范编码并散列 |
| directory_links | 固定 `[6,3,3,2,2]`，依次用于根、job、work、out、Attempt。依据 Q5 的 ext4 和预期子目录数推导，现场未证实，差异即停 |
| cases | A、B 顺序各一个五元素数组。依次为原 Attempt UUIDv4、context 摘要、剔除 claim 的终态回执摘要、verified 摘要、已取回产物的 generation |

context 为原 put 请求的 submission 与 descriptor，去除传输块。回执只用原 submission 与已持久化的四个 events 重建。远端只核对 claim 的十六进制格式，不回传内容。verified 使用已核验的子进程证明。产物 generation 用[生产公式](../../../src/labmoor/snapshot/worker.py)绑定设备、inode、大小、mtime、ctime 和内容摘要。原始双流、产物字节和输入证明已与两批证据及 SQLite 交叉核对。

## 预期对象与停止条件

仅进入原 HOME 下固定 Runner 根。以下名称由程序常量、原包及快照摘要、两个已验证的 Attempt 派生。**33 项是待验证的预期值**，含 9 个目录、24 个普通文件。

| 分组 | 目录 | 文件 | 范围 |
|---|---:|---:|---|
| 公共 | 1 | 2 | 根、p03.1 摘要命名归档、快照命名的共享 source |
| 每份 job 树，共两份 | 3 | 7 | job、work、out，context.json、incoming、launch.py、三份工作副本文件、out/report.txt |
| 每份 Attempt 树，共两份 | 1 | 4 | Attempt、receipt.json、verified.json、stdout、stderr |

- 从 HOME 目录描述符打开。使用 O_RDONLY、O_NOFOLLOW、O_NOATIME 和非阻塞打开，目录加 O_DIRECTORY。限定同设备、原属主、目录 0700、文件 0600、文件单链接，拒绝 inode 别名和任何额外、缺失或替换项。目录逐层核对成员。逻辑尺寸和按 st_blocks 计算的分配量均不超过 4 MiB，不能据此证明用户配额。系统解释器单独限 128 MiB，按安装绑定前后各读一次。脚本不执行归档或项目。
- 验包、清单、源码、启动文件、工作和输出目录身份、双流、产物、终态事件和引用关系。22 项可事前计算文件摘要。两份完整 receipt 含不公开的 claim，先核对其规范结构和去掉 claim 后的绑定，仅在未来现场取得原始文件摘要。仅从已匹配的四个 supervisor、started 记录检查对应 procfs 身份，每份 stat 至多 4096 B 加越界检测。只接受已缺位或可证实的不同身份。任何仍匹配的进程、身份不清或竞争均停，不发信号。未扫描其他进程。
- 保持所有描述符到最终核对，逐项比对路径与打开对象的设备、inode、UID、类型及权限、链接数、大小、ctime、mtime。复验 HOME 和启动绑定。原始返回值仅存私有目录。同 UID 仍能在核验后改变对象。本次方案不证明整个节点无进程或无其他历史残件。

## 单独授权请求

请有权操作者在新的协作窗口核实站点允许上述只读检查、原共享账户其他使用者不干预、原控制端仍是唯一写者、节点本地存储及配额适用、登录初始化无额外输出或写入，接受同 UID 风险。仅批准上表材料和该私有清单的一次 SSH。检查前必须复核原端点、profile、凭据引用与文件标识、完整信任文件及固定公钥、两份库存和隔离状态、既有直达 external-overlay、原操作者、台账和全部材料。任一差异或路由不可用均不连接。

沿用 [Q7 严格策略](q7.md)，shell=False，ConnectionAttempts=1，连接 5 秒、进程 20 秒。stdin 发送后关闭。按启动计次，独立采集 stdout/stderr 与实际退出码，上限 65536/8192 B。只接受退出 0、空 stderr、唯一规范 ASCII JSON 行含 LF 不超过 8192 B、ok=true、stage=complete。控制端还须逐项复核对象、摘要、实际分配量、进程与私有绑定。任何结果均不追加连接、不重试、不清理。结果不明或失败只保留证据并停止。

## 离线验证

[合成检查](residual_check.py)只在本机 WSL Ubuntu 24.04、Python 3.12.3、普通用户的临时 HOME 中构造合成记录和惰性归档。使用命令拆词后的直接 argv，未运行 SSH、登录 shell、Runner 或现场输入。检查前后比较测试树的元数据、链接目标和文件内容。合成回执和证明只覆盖工具读取的字段，完整现场帧另见[证据矩阵](field-matrix.md)。

初版按 ext4 目录链接数检查时，合成正例停在 root。本机 WSL 的临时目录即使有子目录也报告 1。改为将五项精确计数绑定到命令所固定的请求。合成输入从临时树采样，真实提案仍固定上述 ext4 向量，不接受自动探测后放宽。未实测 p10 目录计数。

```powershell
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 /usr/bin/python3 -I -S -B docs/evidence/P03/residual_check.py -v
& '.venv/p00q-dev/Scripts/python.exe' -I -B -m ruff check docs/evidence/P03/residual.py docs/evidence/P03/residual_check.py
& '.venv/p00q-dev/Scripts/python.exe' -I -B -m ruff format --check docs/evidence/P03/residual.py docs/evidence/P03/residual_check.py
```

最终 1 个 unittest 方法含 18 个子场景，均通过。完整树成功，17 个拒收场景分别命中预期阶段，覆盖输入摘要、账户、重复 Attempt、根身份、目录链接数、额外或缺失成员、软硬链接、权限、归档、源码、日志、同内容替换产物、证明、回执和活进程。两文件 Ruff lint 与格式检查通过。

本组仅变更 FILES.md、docs/status.md、docs/evidence/P03 下的 README.md、qualification.md、residual.md、residual.py 和 residual_check.py。使用[文档检查](../P01/gb-verification.md)、Git 差异检查及私有记录独立复算，精确提交与状态见交接消息。
