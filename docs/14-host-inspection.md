# P01 主机接入与巡检

本地命令已实现，[正常 GPU 路径](evidence/P01/gpu-gate.md)已取得一次真实证据。后续每次真实巡检仍需[独立授权](evidence/P01/gates.md)。无需 Agent、VS Code、EasyTier 或手工编辑 SSH Config。只允许 `doctor --refresh` 发起主机连接。以下均为合成示例，不包含可用凭证。

## 私有位置与登记

默认根目录为 `~/.labmoor`。全局 `--home` 须放在子命令前。只选本人控制、仓库外、非同步的本地私有目录。Windows 继承目录 ACL，操作者须保证访问限制。Linux 新文件经私有临时文件发布。禁止把下载来的整个目录作为可信根。清单不授予连接权，state 下的授权记录必须由本人控制。固定一个写入者，避免并发更新。路径仅限可信本地盘，拒绝显式 UNC。操作者需排除映射的网络盘、重解析点和不可信链接。

```powershell
$store = Join-Path $HOME 'LabMoor Private'
$keys = Join-Path $HOME '.ssh/known_hosts'
$key = Join-Path $HOME '.ssh/demo-key'
$manual = @('hosts','add','--id','lab1','--name','实验一','--alias','campus-a',
            '--address','gpu.example.invalid','--port','22','--user','demo',
            '--identity-file',$key,'--known-hosts',$keys)
labmoor --home $store @manual --json
```

输出仅含可展示的代号、名称、别名、端口、网络模式与 profile 摘要。请选择不含秘密的名称。审核自己提供的目标和本地凭证引用，确认后再将实际预览摘要填入下一条命令。摘要是内容变化检测，不能代替核查来源。

```powershell
labmoor --home $store @manual --confirm '<profile>' --json
labmoor --home $store hosts validate
labmoor --home $store hosts list --json
```

inventory.json 格式为 `{"version":1,"hosts":[...]}`。每项严格包含 id、name、alias、address、port、user、identity_file、known_hosts、mode。ID 与别名各自忽略大小写去重，命令使用原 ID。最多 32 台，每个逻辑 ID 一个独立端点。登记时不查询网络或读取私钥。地址及本地引用仅保存在私有清单，禁止将命令历史、库存或真实诊断原样公开。旧 hosts.toml.example 是远期资源草案，不作为输入。

## 导入已有别名与外部组网

```powershell
$pick = @('hosts','import-ssh','--file','examples/ssh.synthetic.conf',
          '--alias','demo-gpu','--id','lab2','--mode','external-overlay')
labmoor --home $store @pick --json
labmoor --home $store @pick --confirm '<profile>' --json
```

用本人核准的配置替换示例文件。已通过 EasyTier 或其他 VPN 获得路径时可选 external-overlay，仍使用系统 SSH。native 是默认值。两者均不管理路由、不检测或启动 VPN，也不扫描邻居。标签不能强制实际路由，连接前须确认当前系统路径符合批准条件。

- 输入为 UTF-8，最多 256 KiB。支持空行、整行注释、每行单个 Host 字面名、Host *、HostName、User、Port、IdentityFile、UserKnownHostsFile 和下述三项保活指令。未选中的字面名可含点，选中别名仍限短代号。按文件顺序采用第一个匹配标量，包含全局默认值。必须显式匹配选中别名且包含目标、用户、单个身份文件。端口默认 22，信任文件默认 ~/.ssh/known_hosts。带空格路径加双引号，Windows 可用正斜线。IdentityFile 和 UserKnownHostsFile 也可用单一盘符开头的绝对反斜线路径。导入时转换为正斜线，拒绝 UNC、混合分隔符和转义空格。
- 全文件拒绝未知行为指令、内联注释、其他反斜线用法、多个别名、复杂通配、Include、Match、代理、命令、转发、复用和主机密钥策略。多个匹配 IdentityFile 会被拒绝。出现 UNSUPPORTED_SSH_CONFIG 时检查原始文件。仅当已获准直接访问同一目标时才可改用手动登记，不能借此绕过跳板策略。
- 预览和确认分别重新解析，保存时核对生效配置摘要。原文件改动不传播。修改私有库存的绑定字段会使已有授权失效。独立参数在刷新时生成，忽略现有 SSH Config，不调用 ssh -G，不写通用配置或 VS Code。

### 保活参数与旧许可

按 [OpenSSH 首值优先规则](https://man.openbsd.org/ssh_config)匹配各标量。全文件检查语法，包含未选中块。巡检用固定策略覆盖三项保活值，预览与保存均返回 `keepalive_policy_override`，不会把导入值写入清单或传给 SSH。只改这些被覆盖的值不会改变生效配置摘要。

| 识别的选项 | 支持的输入 | 实际参数 |
|---|---|---|
| TCPKeepAlive | yes 或 no，忽略大小写 | yes |
| ServerAliveInterval | 0 或十进制正整数秒 | 0 |
| ServerAliveCountMax | 0 或十进制正整数 | 3 |

整数上限 2147483647，不接受前导零、多单位或时间后缀。短巡检禁用 SSH 协议级定期保活，保留 TCP 保活和独立的 5 秒连接、20 秒进程等待上限。Windows 子进程白名单补入 ProgramData，仍不继承用户凭证和代理变量。连接策略版本已更新到 `p01-direct-2`。旧许可和缓存绑定失效，须按下节重新批准，换绑后只能经另批刷新取得新数据。

如原文件含其他不支持的块，可在确认目标获准直连后，按上文手动登记，或在私有目录创建仅含下列字段的专用导入文件。不能借此省略必要的跳板、主机身份策略或网络限制。原文件保持不变。

```text
Host demo-gpu
    HostName gpu.example.invalid
    User demo
    IdentityFile "~/.ssh/demo-key"
    UserKnownHostsFile "~/.ssh/known_hosts"
Host *
    Port 22
    TCPKeepAlive yes
```

## 授权、缓存与故障

审批须另行在私下核验端点、用户名、身份文件及已有的本地主机公钥。不得把私钥当作 known_hosts。显式传回同一个受信任文件，预览本地绑定。默认只读 Linux 和架构，附加范围须逐项选择。

信任文件须为独立的本机常规文件，目录链不能包含符号链接或重解析点。控制端在读取前先核对单链接、大小和打开的文件身份。直接巡检及研究操作还会与当前库存中所有已存在的身份文件逐一比对元数据。若误指同一文件，返回 `TRUST_UNAVAILABLE`，不会尝试读取凭证。普通文件的绑定摘要算法保持不变。此检查仍依赖可信的本机用户和私有目录，不能防御同一账号并发篡改文件。

```powershell
$grant = @('hosts','authorize','--host','lab1','--known-hosts',$keys,
           '--system','--gpu','--env','miniconda3/envs/paper')
labmoor --home $store @grant --json
labmoor --home $store @grant --confirm '<binding>' --json
```

在 Gate A 另获批准后才可使用 `labmoor --home $store doctor --host lab1 --refresh --json`。批量形式 `doctor --all --refresh` 需每台都在本次批准范围内，串行尝试已登记许可的主机，每台先重验授权，各自限时。无许可记录的主机跳过。未经许可不要执行以上两种刷新。

```powershell
labmoor --home $store doctor --host lab1 --cached --json
labmoor --home $store doctor --all
labmoor --home $store gpu list --host lab1
labmoor --home $store cache backup --host lab1
labmoor --home $store cache restore --host lab1
labmoor --home $store hosts revoke --host lab1
```

- 缓存命令默认离线，仅校验本地绑定和信任文件。state 下按 ID 存 permit、cache 和单份 backup。许可绑定库存全部字段、策略版本、范围及整个信任文件内容，文件上限 1 MiB。任何变化均须重新确认。失效后不读取旧绑定数据。撤销只移除许可。备份只存脱敏观测，恢复要有独立且匹配的许可，校验后原子替换当前缓存，不恢复授权。缓存与库存各限 256 KiB。
- fresh 只代表采样不满 300 秒。stale 包括过期和刷新失败后的历史值。unavailable 表示无数据，invalidated 表示许可或绑定不可用。SSH 退出 255 可能因信任、认证或网络问题，显示 identity_unverified 并隐藏旧数据；先核实原因，不自动重试。独立的 unverified 标记在恢复备份和再次超时后仍有效，只有同一逻辑主机另获准刷新成功才清除。缓存不证明当前在线或密钥仍有效。
- 主机 JSON 命令返回 schema_version、ok 和结果，错误含 code、message、retryable，逐机另有 state、failure 或 error。退出码 0 成功、2 输入、3 授权或信任、4 暂无可用结果、5 数据或本地错误、6 部分成功或过期。批量结果独立保留。帮助和版本为文本，原有 validate 接口独立。每卡分别显示，缺失用 null 和 missing，不合计空闲显存。
- 可用性字段 runtime_usability 永远为 unverified。环境按批准顺序返回，env0 为首项。仅接受用户主目录下最多 8 个明确相对前缀。用于查看现成的 Conda 或 venv 静态证据，不激活、不运行包管理器或第三方导入。支持的元数据有限，缺失时不推断环境不存在。

## 巡检的实际调用边界

只从 Windows 的 SystemRoot/System32/OpenSSH/ssh.exe 或 Linux 的 /usr/bin/ssh 调用受信任的客户端。确认系统目录和当前环境可信、客户端支持隔离选项，凭证适用于非交互公钥认证。实际参数见 [transport.py](../src/labmoor/transport.py)。`-F none -T` 隔离通用配置并禁用终端，明确指定目标、端口、用户、身份文件和唯一信任文件，关闭全局信任库、DNS 验钥、主机密钥更新、代理、身份代理、转发、隧道和连接复用。参数不兼容、未知密钥和认证失败均不降级。授权时只核对本地引用及内容摘要，目标密钥匹配由执行时的系统 SSH 严格检查。

本地不使用 shell。服务器仍会用登录 shell 解释固定命令。仅对随包 [探测代码](../src/labmoor/_probe.py) 使用 POSIX 引号，运行 `exec /usr/bin/python3 -I -S -B -c`。范围数据单独写入有界标准输入后关闭，绝不拼接到命令。要求可用的可信 Linux 系统 Python、POSIX shell 和经审核的登录策略。服务端强制命令、启动脚本、同账户用户及系统工具均可能影响结果。没有共享 UID 隔离或主机真实性证明之外的远程证明。输出只能作为观测证据。探测能力和超时详见[门槛](evidence/P01/gates.md)。

## 失败提示

即时刷新失败时，逐机结果可附 diagnostic_hint。客户端只在 8192 字节限制内匹配固定短语。提示不参与授权、身份认定、重试、换路或缓存写入。所有 SSH 退出 255 仍使用同一权威错误和身份隔离。缓存只保留原始错误类别和 UTC 时间，离线不会复原提示。未知语言、相互矛盾的提示或仅有普通断开提示时保留 UNKNOWN。

| 提示 | 复核方向 |
|---|---|
| NETWORK_TCP | 先核实获准的系统路径、外部组网、名称解析与 TCP 可达性 |
| PRE_BANNER_CLOSE | 建连后协议版本交换期间关闭，先确认路径与服务入口 |
| HANDSHAKE | 检查版本和算法协商条件，禁止为通过检查自动降级 |
| HOST_KEY | 暂停并带外核对信任记录，禁止自动录入 |
| PUBLIC_KEY | 核对批准的用户、身份文件引用及非交互公钥条件 |
| REMOTE_COMMAND | 检查远端命令限制、shell 及系统解释器条件 |
| OBSERVATION | 核查结构、缺损或输出上限，不输出原始响应 |
| UNKNOWN | 证据不足，结合权威失败类别处理 |

## 可选网络

```powershell
labmoor network import-easytier --file examples/easytier.synthetic.toml --core-version 2.4.3 --json
```

该命令仍为窄范围预览。新增 [network status 与 plan-easytier](15-managed-connectivity.md) 离线检查和受限变换。connect、disconnect 作为 CLI 操作仍关闭。默认 doctor 不会启动网络。仅单台 external-overlay 主机显式选择 `--via managed --refresh` 才进入[单次受管流程](15-managed-connectivity.md)。直接与受管身份隔离标记分别保存，任一未解决时两边均隐藏观测。

## GPU v2 · 观测、诊断和升级

在上面的授权预览和确认两步都明确加上 `--gpu --gpu-details` 才会同时读取 /proc/driver/nvidia/version 的模块版本，并执行 /usr/bin/nvcc --version。仅 --gpu 保持固定的 nvidia-smi CSV 查询、有卡时的 MEMORY 报告和 /usr/local/cuda/version.json。两种范围都不递归搜索、跟随元数据路径符号链接、激活环境、导入框架或执行负载。固定系统程序及其系统安装路径由管理员维护。每项工具限 2 秒，输出与错误流分别 32768 和 4096 字节，最小环境 PATH=/usr/bin:/bin、LC_ALL=C。远端总预算 12 秒，连接 5 秒，本机 SSH 等待 20 秒，不追加重试。

含 GPU 的 data.version 为 2。许可摘要加入 gpu-v2，扩展范围另含 gpu_details=true。旧 GPU 许可、缓存和备份不再匹配。保留历史证据，复核后重新授权并另批刷新，不改写、补猜或迁移旧值。非 GPU 记录继续使用 v1。外层 cache.version 仍为 1，TTL 300 秒。数据版本、字段集合、类型、类别与结果关系都要验证。未知版本或伪造结构触发 INVALID_OBSERVATION，不能作为有效新样本。

- tools 按 devices、可选 capability、可选 compiler 排列。每项含 operation、available、exit、duration_ms、category、nvml。可执行性、退出码或用户态版本无法确定时对应值为 null。TIMEOUT 和 OUTPUT_LIMIT 分别标记超时、超量。未启动、无法执行、输出不合法和未知故障分别报 NOT_FOUND、NOT_EXECUTABLE、INVALID_OUTPUT、UNKNOWN_FAILURE。只保留验证后的字段。
- [NVSMI 返回值](https://docs.nvidia.com/deploy/nvidia-smi/index.html)中 2、3、13 在固定查询下归入 SMI_UNSUPPORTED_QUERY 提示，4、9、12 分别归入 SMI_PERMISSION_DENIED、SMI_DRIVER_UNAVAILABLE、SMI_NVML_UNAVAILABLE。[NVML 定义](https://docs.nvidia.com/deploy/pdf/NVML_API_Reference_Guide.pdf#page=95)中 18 表示库与驱动版本不匹配。NVSMI 退出表未列出 18。仅退出 18 且明确出现已知初始化错误才标记 NVIDIA_DRIVER_LIBRARY_MISMATCH，按格式提取用户态版本。请联系管理员核查。未知语言保留 UNKNOWN_FAILURE。工具提示不参与 SSH 信任判断。
- gpus 为 null 代表未知或无法可靠解析。只有成功退出并显式报告无设备才返回空数组和 SMI_NO_DEVICES。空输出、损坏的行、重复或非法 UUID 使整次设备查询不可用，避免少计。最多 32 卡。缺失的数字或版本为 null，0 MiB 表示确实观测到零。空闲显存和利用率都是瞬时值，不授予分配资格。
- 每张卡的 driver、kernel_driver、工具 nvml、driver_cuda、[编译器版本](https://docs.nvidia.com/cuda/cuda-compiler-driver-nvcc/index.html) nvcc_release 和 nvcc、toolkit、授权环境中的 torch 和 torch_cuda 分开记录。实际运行能力始终为 unverified。默认 Toolkit 缺失时不推断未安装。多版本、非默认根和发行版包数据库留待按需另批，当前不遍历。
- 有效观测可含 missing 原因，如 gpus:query_unavailable、devices:NVIDIA_DRIVER_LIBRARY_MISMATCH 或 toolkit:no_metadata。CLI 退出 6、ok=false 时仍检查各主机的 data、state、missing 和 failure。CPU、内存和独立版本信息保留，GPU 工具故障不产生 SSH 隔离。gpu list 离线投影逐卡信息和工具摘要，完整静态信息见 doctor。
