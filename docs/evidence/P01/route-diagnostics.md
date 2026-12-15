# P01-N-R · 受管路由诊断 · 2026-12-16

**本次诊断观察到两跳，但没有可核验的下一跳 IPv4。** Gate B 仍待运行验证。开始时 main、origin/main 与 HEAD 均为 `5f81e34073d6cf34a88484a0a60927e4585b60fd`，工作树干净，既有 Assisted-by 署名完整。[P01 Core 验收](acceptance.md)和[首次运行](gate-b-operation.md)保留原状。首次运行没有保留跳数或下一跳，本次证据仅适用于这次独立会话。

## 实测

维护者说明现有 GUI 启动后 SSH 可用。没有提供该路径的逐跳证据，未查询 GUI 数据库。经单独批准，从 Windows 10 19045 x64 已提升宿主读取当前令牌及操作员绑定，核对[官方三件套](gate-b-resolution.md)、私有目录和指北来源、本地 p10 引用、代码与计划摘要、无冲突条件。该配置与 GUI 配置的等价性未核实。

2026-12-15 UTC 18:33:09 启动准备，许可截止 19:01:36。只调用一次 managed.diagnose。采用 no-tun-paired-tcp，三个已批准 TCP 对端，省略三个成对 UDP 对端。允许独立实例、动态地址、必要加密和控制通信。1292 字节诊断配置移除转发及出站 SSH 例外，三条数据链默认丢弃。单独批准一个回环管理端口 50223。没有申请或授予 SSH 权限。

| 受限操作 | 证据 |
|---|---|
| Core 和 CLI 各一次 --version，各限 2 秒 | 通过常规预检。启动一个自有 Core |
| 30 秒内最多 30 组非详细 JSON route list 和 port-forward list，每组共 2 秒 | 各执行 2 次。核对管理口归属及空转发表。第一次 local-pending，第二次 indirect、path_len=2、has_next_hop=false、direct_neighbor 未知、NEXT_HOP_UNAVAILABLE |
| 取得目标行后停止 | 诊断共 4662 ms。无应用转发、无 SSH、无额外探测或重试。未更换对端政策 |
| 只终止自建句柄，最多等 10 秒 | 收尾确认。已知实例及管理端口监听归零，锁和临时配置清除，组件复查通过。保留一次性消费标记。因无具体下一跳且无系统差异，未创建私有差异文件 |

### Windows 活动路由

取 [GetIpForwardTable2](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/nf-netioapi-getipforwardtable2) 双栈表并释放原缓冲区。按 [MIB_IPFORWARD_ROW2](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/ns-netioapi-mib_ipforward_row2) 记录地址族、接口 LUID 与索引、前缀、下一跳及作用域、路由度量、协议、来源、年龄和寿命。Metric 是路由偏移量，未观测接口度量。完整快照只在内存短暂保留。单次上限 4096 行，超过 2 秒拒绝结果，系统同步调用本身不可抢占。

| 阶段 | UTC 2026-12-15 | 对上一份快照的增、删、改 |
|---|---|---|
| 基线 | 18:33:09.639970 | 起点 |
| 启动前 | 18:33:10.837742 | 0、0、0 |
| 运行中 | 18:33:13.249208 | 0、0、0 |
| 清理确认后 | 18:33:13.263575 | 0、0、0 |
| 稳定期 | 18:33:14.264947 | 0、0、0 |

先匹配同族、前缀、接口和下一跳，忽略年龄与剩余寿命自然变化。剩余同前缀仅一进一出时分类为变化，多路径有歧义时分别保留增删。区分默认、目标主机或覆盖前缀、链路本地、接口、下一跳、度量及协议来源变化。每次差异最多 256 项。无变化仅适用于采样时刻，不能证明整个系统隔离，也不能解释或撤销首次运行的快照差异。未修改 Windows 路由。

## 拓扑与决策

[固定版 CLI](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/easytier-cli.rs#L1742-L1782)在无法关联下一跳记录时跳过目标行。cost 为 1 显示 DIRECT，其他情形取关联行的虚拟 IPv4，未分配时返回空串。故本次有目标行且下一跳地址为空，无法以地址验证直邻。该结果不能区分暂时未分配和长期无地址。没有证据说明必须启用 UDP、打洞或其他加速能力，也未测试 SSH 身份或认证。

初始 TCP 对端只用于建立连接，不能据此推断最终服务或下一跳。[按跳数和代价选路](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/peers/peer_manager.rs#L1443-L1450)与初始对端选择独立。当前 latency_first=false，按普通路径字段判定。[禁止为他人中继数据](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/peers/peer_manager.rs#L986-L1015)仍允许自身流量经其他节点，并保留必要控制面。禁常规 P2P 和打洞可能减少直达机会，[特定对端例外](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/connector/mod.rs#L24-L52)也使应用开关不能保证严格出站范围。

继续只允许直达或独立批准的 Runtime.via。下一跳为空时拒绝填入猜测地址或按名称自动信任。[受信覆盖网动态选路](../../adr/0010-route-evidence.md)仅为提案。无论路径如何，唯一 SSH 服务仍需独立批准和严格 HostKeyAlias 校验。

### 下一道决策

优先由网络负责人确认该拓扑是否存在可绑定的稳定直邻 IPv4。若需区分地址尚未收敛与固定无地址，可另审一次延时观察。沿用相同无转发、无 SSH、仅回环管理策略，在 30 秒总预算内对同一目标进行至多 3 组间隔采样，比较下一跳有无、跳数和邻接关系，沿用五次 Windows 观察和清理约束。当前实现取得目标即停，延时观察需先评审实现与新许可。避免使用可能包含 NodeInfo 的[详细路由输出](https://github.com/EasyTier/EasyTier/blob/8428a89d2dabc94c97d370ec607c6ca142473626/easytier/src/easytier-cli.rs#L1814-L1827)。若确认没有稳定地址，应先独立评审可验证的中继标识，不能用空字段替代许可。

只有获得可核验直达证据或明确批准的直邻，才按[完整清单](../../15-managed-connectivity.md)重建含唯一转发的普通计划，重新绑定策略、运行组件、实际令牌、两个监听、主机信任、Windows 采样及新时窗。另批一次 system=true、gpu=false、envs=[] 巡检。上次和本次许可均已消费。即使 SSH 成功，出现无法解释的系统差异仍仅报告部分成功。未执行新 Gate B，未进入 P02。

## 工程验证与交接

Windows 10，Python 3.13.7。R01、R02、R19、R20、R21 和 Q02、Q03、Q30 的相关子集由 test_route_reasons_and_private_addresses、test_unaddressed_intermediate_cannot_match_via、test_route_only_and_rejection、test_system_route_review_before_or_after_ssh、原有过期及清理回归和 test_winroutes.py 覆盖。含超限、歧义、错误跳数、隐私、拒绝后零 SSH、背景变化及私有留存。没有新增生产依赖。

```powershell
$dev = '.\.venv\p00q-dev\Scripts\python.exe'
$wheel = '.\.venv\p01-r-final-wheel\Scripts\python.exe'
& $dev -I -B -m pytest -q -rs
& $dev -I -B -m ruff check .
& $dev -I -B -m ruff format --check .
& $dev -I -B -m mypy --strict src
& $dev -I -B -m mypy --strict --platform linux src
& $dev -I -B -m labmoor validate examples/experiment.toml --json
& $dev -I -B -m build --no-isolation --outdir .venv\p01-r-final-dist
& $dev -I -B -m venv .venv\p01-r-final-wheel
& $wheel -I -B -m pip --isolated --disable-pip-version-check install --no-index .venv\p01-r-final-dist\labmoor-0.1.0.dev0-py3-none-any.whl
& $wheel -I -B -m pip --isolated --disable-pip-version-check check
& $dev -I -B -m tarfile -e .venv\p01-r-final-dist\labmoor-0.1.0.dev0.tar.gz .venv\p01-r-final-unpack --filter data
```

按[安装和解包检查](gb-verification.md)改用 p01-r-final 目录。源码和解包各 303 通过、3 子测试通过，Linux 专用两项跳过。Ruff、两种平台配置的严格 mypy（20 文件）、清单验证、包来源及四个示例、pip check、安装后 CLI 和合成缓存均通过。Linux 未实跑。最终 wheel SHA-256 为 `8de3096ea44dcbbf3f8e65da65c89ce331c206db69dc45843af7333886ab408b`，sdist 为 `3394e8ef65ac6a2c35db9a97d41937f921c361ab11799581b57db6e254c3a132`。

托管矩阵未调度。当前已推送 SHA 仅可验证本轮修改前的源码。另批提交和推送后，核对预期完整 SHA 与 main 一致，再经授权从 Actions 手动触发 [Local scaffold checks](../../../.github/workflows/ci.yml) 一次，核查运行、四个作业及检出 SHA。Windows 和 Ubuntu 各跑 Python 3.11、3.13，逐项保留 pytest、Ruff、mypy 和清单结果。托管模拟不能替代真实会话。

结束时 git status --short --branch --untracked-files=all 如下。未暂存、提交或推送。

```text
## main...origin/main
 M FILES.md
 M docs/15-managed-connectivity.md
 M docs/adr/README.md
 M docs/status.md
 M src/labmoor/easytier.py
 M src/labmoor/managed.py
 M src/labmoor/observer.py
 M tests/test_managed.py
?? docs/adr/0010-route-evidence.md
?? docs/evidence/P01/route-diagnostics.md
?? src/labmoor/_winroutes.py
?? src/labmoor/route_audit.py
?? src/labmoor/routes.py
?? tests/test_winroutes.py
```
