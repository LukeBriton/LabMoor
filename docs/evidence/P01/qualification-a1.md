# P01 连接兼容性与 Gate A1 复核 · 2026-12-15

**awaiting real-host qualification**。P00 已接受。P01 本地实现、回归和打包通过，托管资格尚缺。Gate A1 在一次真实调用后停止，未取得有效观测，未进入 A2。受管网络未执行，不阻塞核心。原[工程复核](verification.md)、[首次交接](README.md)和[授权方案](gates.md)保留原始上下文。未进入 P02。

## A1 真实检查

维护者私下确认了单台主机、既有外部网络、主机信任记录此前已核验、巡检权限、配置与授权摘要，以及确认后 30 分钟内一次只读操作。仅使用既有 SSH 配置中选中的同名直连条目。静态预览重验身份文件引用存在，默认本地信任库有三个目标匹配条目。该匹配计数不证明当前在线身份。未读取私钥内容或改动既有 SSH 配置。未启动、接管或检查覆盖网邻居。

- 客户端为系统 OpenSSH_for_Windows_9.5p1、LibreSSL 3.8.2。配置和绑定摘要经重新比对，授权限 system 与 gpu，环境目录数量为 0。策略固定一次尝试、连接 5 秒、进程等待 20 秒、远端闹钟 12 秒。范围和副作用见[巡检指南](../../14-host-inspection.md)。
- 首次本地调用在进程创建前因审计检查误把 Windows 命令行字符串与参数列表比较而中止。SSH 启动数 0，已撤权。用本地 Python 测试进程复现并按 list2cmdline 核对，随后在同一批准窗口内重新验证原绑定。此修正只涉及临时核验脚本。
- 实际 SSH 调用共 1 次。脱敏操作为 `labmoor --home <private> doctor --host <approved-id> --refresh --json`。OpenSSH 退出 255，CLI 退出 3，逐机错误为 `SSH_TRUST_AUTH_OR_CONNECTION_FAILED`。未保留原始诊断。约五秒的时长不足以断定连接超时，无法区分连通性、主机密钥、认证或其他 SSH 客户端错误。未重试、未切换端点、未批量刷新。
- 已执行 hosts revoke。随后仅在本地离线检查失败记录字段、时间与隔离标记，确认临时许可不存在。私有清单、失败记录及隔离标记留在已批准的仓库外目录。没有可供复读的成功快照。撤权后未重新授权或连接。未证明远端脚本开始执行或目标主机状态。

| 脱敏记录 | 实际值 |
|---|---|
| 代号 / 路径 | A1 / external-overlay |
| 开始 / 结束 UTC | 2026-12-14T21:21:54Z / 2026-12-14T21:21:59Z |
| 缓存 | identity_unverified，data 和 observed_at 均为空，失败 UTC 与结束时间一致 |
| 系统、CPU、内存、逐卡、驱动、toolkit | 均未取得，GPU 数量未知 |
| 环境、框架、运行可用性 | 本次未授权环境发现，实际可用性 unverified |

下一次须由维护者独立确认网络路径、目标身份和非交互认证条件，再批准具体范围与时间窗。若需区分原因，应事先约定允许保留的脱敏诊断类别。A1 成功前不发起 A2 审批。未测试其他主机。

## 兼容性修正与证据

| 需求和用例 | 复现与修正 | 回归证据 |
|---|---|---|
| R01、R02、R20 / Q01、Q03 | 基线对三项保活参数分别返回 UNSUPPORTED_SSH_CONFIG。现按首值优先识别标量，预览明确报告统一覆盖值。拒绝无效值和任何块内的行为指令 | test_import_keepalive_policy、test_reject_unsafe_defaults_in_other_block |
| R01、R02 / Q01、Q26 | 反斜线绝对路径原先被全行拒绝，其他块含点的字面名触发 INVALID_PROFILE。仅放行两个文件引用的受限盘符形式及其他字面名。选中别名、主机参数和信任限制不放宽 | test_windows_literal_key_paths、test_windows_defaults_import、test_import_keepalive_policy |
| R02、R19 / Q02、Q03 | Windows 原精简环境下，合成目标的 -G -F none 离线解析返回 255，无诊断。单独补入 ProgramData 后为 0。在 [transport](../../../src/labmoor/transport.py) 只扩充 Windows 白名单这一项。新增显式保活参数，策略升至 p01-direct-2，旧许可及缓存必须重新绑定 | test_client_environment_allowlist、test_fixed_invocation、test_previous_connection_policy_requires_reapproval |
| R02、R03、R21 / Q02、Q03、Q30 子集 | 模拟首次 SSH 失败后无观测，验证无重试、撤权和缓存访问拒绝。真实操作仅核实失败记录和撤权 | test_single_ssh_failure_no_retry_and_revoke、既有缓存恢复及身份隔离测试 |

保活输入的有效范围、覆盖值、专用配置及手动登记示例见[指南](../../14-host-inspection.md)。本机实际配置的静态兼容问题涉及路径写法和其他字面名。连接指北只检查预设公开字段标记，出现 TCPKeepAlive 字样。未提取凭据或将文档步骤视为授权。

## 环境范围评估

当前可信系统解释器固定为 /usr/bin/python3，使用 -I -S -B。探测代码依赖延期注解语法及 Linux 目录描述符、信号等能力。需另行确认解释器及系统库兼容性。不得从已发现的环境选择解释器。当前能力足以描述部分静态信息，不能完整还原研究环境。

- 最多八个已批准的本人主目录相对前缀。Conda 只检查历史文件标记，不读取历史内容。venv 使用 pyvenv.cfg。仅识别固定 Python 目录中的部分 torch 与 CUDA 运行库 dist-info 名称，缺失构建标签不能推断 CPU 或 GPU 构建。包元数据不证明导入或 GPU 可用。
- 默认只读单个 CUDA 版本文件。软链接、其他前缀、多版本并存和仅有 Conda 包记录的情况可能缺失。不执行发现的程序，不遍历任意文件系统。实际可用性保持未验证。
- 如需扩展，另批每个具体的规范目录、用途和归属，单独绑定范围和缓存。多套 toolkit 逐前缀记录来源及版本。优先直接批准实际目录，保留逐级拒绝符号链接。本次不修改探测范围。

## 本地验证与复现

Windows 10 AMD64，Python 3.13.7。复用[原开发环境和版本清单](verification.md)，pip 25.2、build 1.6.1、setuptools 84.2.1、wheel 0.48.0、pytest 9.2.0、Ruff 0.17.7、mypy 2.4.1。无依赖范围或运行依赖变化。

```powershell
$dev='.\.venv\p00q-dev\Scripts\python.exe'
$clean='.\.venv\p01-a1-wheel\Scripts\python.exe'
$env:PIP_CONFIG_FILE='nul'
& $dev -I -VV
& $dev -I -c "import platform; print(platform.system(), platform.release(), platform.version(), platform.machine())"
& $dev -I -m pip --isolated --disable-pip-version-check list --format=freeze
& $dev -I -m pip --isolated --disable-pip-version-check check
& $dev -I -m pytest -q
& $dev -I -m ruff check .
& $dev -I -m ruff format --check .
& $dev -I -m mypy --strict src
& $dev -I -m mypy --strict --platform linux src
& $dev -I -m venv .venv\p01-a1-wheel
& $dev -I -m build --no-isolation --outdir .venv\p01-a1-dist
Get-FileHash -Algorithm SHA256 -Path .venv\p01-a1-dist\* | Format-Table -HideTableHeaders Hash
New-Item -ItemType Directory -Path .venv\p01-a1-unpack | Out-Null
& $dev -I -m tarfile -e .venv\p01-a1-dist\labmoor-0.1.0.dev0.tar.gz .venv\p01-a1-unpack --filter data
Get-FileHash -Algorithm SHA256 -Path .venv\p01-a1-dist\* | Format-List Hash,Path
```

解包测试、pip 安装与 CLI 验证复用[工程复核](verification.md)中的同名步骤和脚本，仅将路径前缀 p01-final- 换为 p01-a1-。基线 103 项通过。最终源码树和解包各 127 项、3 子测试通过，0 失败，1 项 test_linux_metadata_links 仅 Linux 适用。解包核对 4 个样例及 11 个实际模块位置。Ruff 和两个 mypy 目标通过。干净 wheel 仅含 pip 25.2 和 LabMoor 0.1.0.dev0，pip check、入口、离线操作和新增的 Windows 合成导入检查均通过。

| 产物 | SHA-256 |
|---|---|
| labmoor-0.1.0.dev0.tar.gz | `73B345F4BE70C9D8421D0995A2377E25700CB12BE82F7DCC5709F73FAE5E1375` |
| labmoor-0.1.0.dev0-py3-none-any.whl | `2215F76C5F05ECC4B2F1C94A54EF06DA9A62321311EABCF1B5AD9850D6072B8F` |

以下为附加的离线核对。系统 SSH 使用 [配置输出模式](https://man.openbsd.org/ssh#G) 和固定参数，合成目标从未实际连接。已安装程序的 21 个参数检查通过，未发现代理或端口转发规则。

```powershell
@'
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,os,json,subprocess
from labmoor import transport
assert Path(transport.__file__).is_relative_to(sys.prefix)
with TemporaryDirectory() as wd:
    path=Path(wd)/"input"
    path.write_text("Host other.invalid\n User other\nHost demo\n HostName example.invalid\n"
        " User synthetic\n Port 2201\nHost *\n IdentityFile C:\\synthetic\\key\n"
        " TCPKeepAlive yes\n ServerAliveInterval 15\n ServerAliveCountMax 2\n")
    env={k:v for k,v in os.environ.items() if not k.upper().startswith("PYTHON")}
    exe=Path(sys.executable).with_name("labmoor.exe")
    out=subprocess.run([exe,"--home","demo-store","hosts","import-ssh","--file",path,
        "--alias","demo","--id","demo","--json"],capture_output=True,env=env,cwd=wd,timeout=10)
    assert out.returncode==0 and not out.stderr and b"synthetic" not in out.stdout
    preview=json.loads(out.stdout)
    assert not preview["saved"] and not preview["authorized"] and preview["port"]==2201
    assert preview["keepalive_policy_override"]==list(transport.KEEPALIVE_POLICY)
    assert not (Path(wd)/"demo-store").exists()
    print("installed synthetic import and policy preview passed")
from pathlib import Path
import tempfile,os
from labmoor.inventory import Host
from labmoor import transport
h=Host("sample","demo","demo","192.0.2.1",2222,"sample","C:/synthetic/key file","C:/synthetic/known hosts","native")
a=transport.invocation(h)
assert a[1:4]==["-F","none","-T"]
settings=transport.bounded([a[0],"-G",*a[1:]],b"",5).decode().splitlines()
for value in ("tcpkeepalive yes","serveraliveinterval 0","serveralivecountmax 3","batchmode yes",
              "controlmaster false","clearallforwardings yes","forwardx11 no","forwardagent no",
              "identityagent none","identitiesonly yes","stricthostkeychecking true","updatehostkeys false",
              "tunnel false","requesttty false","connectionattempts 1","connecttimeout 5",
              "identityfile C:/synthetic/key file","userknownhostsfile C:/synthetic/known hosts",
              "globalknownhostsfile none","permitlocalcommand no","controlpersist no"):
    assert settings.count(value)==1, value.split()[0]
assert not any(l.startswith(("proxycommand ","proxyjump ","localforward ","remoteforward ")) for l in settings)
print("21 effective options checked, no proxy/forward rules, configuration dump only")
'@ | & .\.venv\p01-a1-wheel\Scripts\python.exe -I -B -
```

## 托管基线

没有 GitHub 连接工具、可用 gh 或会话令牌。仅核对本地 HEAD 与 origin/main 和已提交工作流。未调度，无 run URL、实际解释器补丁版本或作业结果。目标严格限于 `80b8e0d0b48e00791efce5ae7670a73f0cdb8f9b`，不含本次未提交修正。

| 作业 | 状态 |
|---|---|
| windows-latest / 3.11 | 未运行 |
| windows-latest / 3.13 | 未运行 |
| ubuntu-latest / 3.11 | 未运行 |
| ubuntu-latest / 3.13 | 未运行 |

维护者先在 LukeBriton/LabMoor 核实 main 指向上述完整 SHA，确认无人同时推进或重复调度。按 [GitHub 手动工作流说明](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow) 选择 Actions → Local scaffold checks → Run workflow → Branch main → Run workflow，仅一次。无法安全锁定版本或需改设置则停止。立即核实 run 的实际 head SHA，不符则取消并排除结果。记录 run URL、SHA、UTC、四项 setup-python 的完整版本和逐项结论。分别查看两项 Ubuntu 的 pytest 日志及跳过原因，确认 Linux 目录描述符用例实际执行。缺逐项证据时保留未核实。工作流不覆盖真实 SSH、受管网络和干净安装。

## Gate B 可选最小方案

保留原生与外部组网直连。复用[两个固定版本研究](easytier.md)与[Gate B 停止条件](gates.md)。本次仅检查 PATH 可见程序和常见 Windows 卸载登记项，未发现可确认的核心或 GUI 版本。便携安装及已运行实例状态未知。未启动 EasyTier、加入网络、触碰现有 GUI 或修改系统。

1. 候选为用户提供、已核验来源与散列的 Windows 10 x64 独立核心，先验证 v2.6.4，再单列现网版本。需私下提供已批准的程序和配置引用。普通用户运行，禁止提权。先另批离线版本检测和本地适配器模拟，验证构建支持 No-TUN、单映射和控制面限制。
2. GUI 导出仅作资料。预览仅识别合成 TOML 子集。按版本重新生成最小配置，加入凭据单独提供，拒绝继承 GUI 的监听、RPC、路由、转发和代理字段。按[官方配置项](https://easytier.cn/guide/network/configurations.html)核查默认发现、中继和额外通信。若无法将通信限制在审批范围则放弃。
3. 适配器只接收授权单目标、端点 ID、预期 SSH 身份、私有网络引用及时间窗。输出一个经确认的回环端点和所有权句柄。按[官方转发示例](https://easytier.cn/guide/network/port-forward.html)优先试验 No-TUN 和 127.0.0.1 的单一高端口 TCP 映射。回环可能被其他本机账户访问。核实无额外监听和路由变化。
4. 同网 GUI 在用则复用 external-overlay。归属不明、冲突或重复实例则停。仅管理本次进程句柄、启动时间、映像和配置摘要匹配的实例。30 秒内核实监听、所属进程、网络加入和获准目标映射。失败后仅对本次拥有的进程申请优雅退出，限 10 秒，复核端口释放和既有连接状态。
5. 必须单独批准网络、可联系的节点和中继、具体目标服务、端口、身份、公钥、程序、配置、权限、进程归属与清理。另批 SSH 后使用独立 [HostKeyAlias](https://man.openbsd.org/ssh_config#HostKeyAlias) 与严格验钥。本机合成 -G 检查保留别名、端口和验钥参数，未证实真实转发或主机身份。直连导入继续拒绝该指令。

```powershell
@'
from labmoor import transport
a=[str(transport.client()),"-G","-F","none","-T","-o","HostKeyAlias=synthetic-ssh-target",
   "-o","StrictHostKeyChecking=yes","-o","UpdateHostKeys=no","-p","50222","127.0.0.1"]
opts=transport.bounded(a,b"",5).decode().splitlines()
assert all(o in opts for o in ("hostkeyalias synthetic-ssh-target","port 50222",
    "stricthostkeychecking true","updatehostkeys false"))
print("offline only: HostKeyAlias option retained with synthetic loopback port")
'@ | & $dev -I -B -
```

## 交接与 Git

起始 `## main...origin/main`，无工作区变更。开始与结束的 HEAD 和本地 origin/main 均为 `80b8e0d0b48e00791efce5ae7670a73f0cdb8f9b`。未暂存、提交、推送或发布。历史证据与署名未改。最终 `git status --short --branch --untracked-files=all` 如下。

```text
## main...origin/main
 M FILES.md
 M docs/14-host-inspection.md
 M docs/status.md
 M src/labmoor/commands.py
 M src/labmoor/inventory.py
 M src/labmoor/transport.py
 M tests/test_hosts.py
 M tests/test_inspection.py
?? docs/evidence/P01/qualification-a1.md
```

建议分别提交 `fix(p01): support bounded SSH defaults and Windows OpenSSH startup` 和 `docs(p01): record Gate A1 failure and connectivity qualification gaps`。再次真实检查须另批。
