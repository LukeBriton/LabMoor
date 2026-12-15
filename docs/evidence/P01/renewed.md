# P01 续验与受管连接交接 · 2026-12-15

**awaiting real-host qualification**。P00 保持 accepted。未进入 P02。

## 普通 SSH 对照与续验

维护者提供的对照表明，外部 EasyTier 网络启动前 TCP 已建立，客户端发送了版本信息，但未收到远端协议横幅，尚未验钥及认证。网络启动后密钥交换、已有 ED25519 信任记录匹配、指定身份文件公钥认证和交互登录均成功，无需 Agent。客户端为 Windows OpenSSH 9.5p1，维护者报告远端为 Ubuntu 26.04 LTS、OpenSSH 10.2p1。外部路径很可能是此部署的必要条件。未重复普通 SSH 试验。[前次 255](qualification-a1.md) 没有保留原始诊断，原因仍不明。

维护者重新确认既有外部网络就绪、目标身份、账户权限和确认后 30 分钟内单次授权。起始提交 `0d51165e58c8150c9db52334c54bd99754339b8c`，在任何本次源码修改前完成真实检查。原 profile、同名配置、账户、身份文件引用、已核实的本地公钥库内容摘要、策略 p01-direct-2 与范围绑定均复核一致。严格验钥，非交互指定公钥，禁用 Agent、复用和转发。只准 system、gpu，环境目录数为 0。

通过受控本地包装调用 CLI 入口，审计限制仅允许本次固定参数的一次 SSH 进程。全局使用仓库外的同一私有根目录。顺序如下，私有参数只用占位符。

```text
hosts authorize --host <A1> --known-hosts <trusted-reference> --system --gpu --json
hosts authorize --host <A1> --known-hosts <trusted-reference> --system --gpu --confirm <binding> --json
doctor --host <A1> --refresh --json
doctor --host <A1> --cached --json
gpu list --host <A1> --json
hosts revoke --host <A1> --json
```

| 项目 | 实际值 |
|---|---|
| 开始 / 观测 / 撤权 UTC | 2026-12-15T06:59:16Z / 06:59:17Z / 06:59:17Z |
| 传输 | 既有 external-overlay，一次，无重试。连接 5 秒、进程等待 20 秒、远端 12 秒 |
| CLI | 刷新和两种离线读取均为 6，fresh，failure 为空。撤权返回 0，许可文件已不存在 |
| 系统 | Linux x86_64，40 个逻辑 CPU，253215 MiB 内存 |
| 设备 | gpus 为 null，gpus:query_unavailable。数量、UUID、逐卡显存、利用率和驱动版本均未知 |
| CUDA | driver_cuda:no_metadata、toolkit:no_metadata，运行可用性 unverified。未授权环境或框架探测 |
| 缓存 | 逐项校验通过，离线复读与实时读数除 cached 标志外一致。设备投影复现相同缺失。历史身份隔离已由成功响应解除，缓存与输出未发现核对的连接私值 |

系统探测和离线访问成功，GPU 资格尚缺。基线仅调用固定路径的系统工具，缺工具、权限问题、非零退出、超时、编码异常或无有效行都可能导致设备缺失。无设备行时不再查询驱动 CUDA 报告。工具链只看固定版本文件并拒绝链接。没有证据判定零设备、未安装驱动或特定失败原因。此次未追加命令，后续如需明确 GPU 原因须先批准新的只读范围、目标和时间窗。

## Gate A2 条件式方案

本次单机为部分成功。暂不以此启动 A2。先补齐单机 GPU 证据或由维护者明确认可缺项，再私下逐台指定剩余目标、网络现状、独立公钥来源、账户、权限、范围、一次尝试与时间窗。任何未指定主机排除。禁止自动发现或借用 A1 许可。

每台独立确认摘要，逐台只刷新一次。比较各自 UTC、绑定、逐卡 UUID 和显存 MiB、利用率。核对离线合并投影及 300 秒过期标记，不合计显存。按批准范围在撤权前复读，保留成功结果，不可达主机不能覆盖其他记录。失败即停止受影响检查，不重试或改路。对故障和混合结果优先使用模拟，逐台撤权。当前没有 A2 真实结果。

## 修改与测试映射

- R02/R19/R20、Q02/Q03/Q26。新增[有限诊断提示](../../14-host-inspection.md)，即时响应只返回枚举，原始 stderr 不进入缓存、日志或 CLI。test_bounded_ssh_diagnostic、test_remote_command_hint、test_hint_is_transient_and_never_authorizes、test_untrusted_response 覆盖八类提示、冲突、截断和非可信数据。所有 255 仍隔离。新提示未经真实失败验证。
- R01/R03/R21、Q02/Q26/Q30 子集。真实单机验证离线复读、权限及范围。test_multi_host_and_trust_failure、test_approval_refresh_cache_recovery 等提供模拟部分成功、过期、恢复及隔离证据。未实测多主机。
- R02/R19/R20、P01-N。见[受管连接与 Gate B 审批单](../../15-managed-connectivity.md)、[合成测试](../../../tests/test_managed.py)。覆盖完整性、选择性转换、拒绝未知行为、版本与时限、外部复用、无自动换路、独占锁、回环映射、独立 SSH 授权、未就绪、进程丢失与清理超时。Windows 启动使用假进程。网络事实与外部进程冲突由可信调用方提供，真实观察者未接入。未调用真实 EasyTier，未绑定端口、加入网络或通过受管端点连接 SSH。

## 本地工程与制品

Windows 10 10.0.19045 AMD64，CPython 3.13.7。复用 [P01 工程复核脚本](verification.md)及原版本清单。开发和干净环境均通过 pip check，无新增运行依赖。pytest 9.2.0、Ruff 0.17.7、mypy 2.4.1、build 1.6.1、setuptools 84.2.1、wheel 0.48.0、pip 25.2。运行原文中的环境、打包、解包、干净安装和 CLI 检查，将所有 p01-final- 路径替换为 p01-renew-，其余脚本不变。

```powershell
$dev='.\.venv\p00q-dev\Scripts\python.exe'
& $dev -I -m pytest -q
& $dev -I -m ruff check .
& $dev -I -m ruff format --check .
& $dev -I -m mypy --strict src
& $dev -I -m mypy --strict --platform linux src
```

基线 127 通过。工作树及解包各 177 通过、3 子测试通过、1 跳过、0 失败。仅 test_linux_metadata_links 依赖 Linux。解包核实 13 个已加载 LabMoor 模块和 4 份样例。Ruff lint、格式和两个 mypy 严格目标均通过。Linux 静态检查不能证明 Linux 实际行为。干净环境仅含 pip 与 LabMoor 0.1.0.dev0。CLI 基础回归、脱敏、离线恢复、合成配置计划与状态均通过。

| .venv/p01-renew-dist | SHA-256 |
|---|---|
| labmoor-0.1.0.dev0.tar.gz | `B7E03AE44527D987621208B2AD2FC00836EA7772F46A3297F320906CFE62EDDF` |
| labmoor-0.1.0.dev0-py3-none-any.whl | `2F7D279D8E1AD6BB7F140AB846D2B251378A21B10481F3A503F9A30AEA7493D1` |

额外安装后命令如下。合成 -G 检查两个端口的原始主机身份映射与七项有效参数，无真实连接，不能代替 Gate B 验钥。

```powershell
@'
from pathlib import Path
import tempfile,json,hashlib,sys,subprocess,os
from labmoor import easytier,managed,inventory
assert Path(managed.__file__).is_relative_to(sys.prefix)
with tempfile.TemporaryDirectory() as temp:
    wd=Path(temp)
    core=wd/"easytier-core.exe"
    core.write_bytes(b"inert test data")
    ref=hashlib.sha256(core.read_bytes()).hexdigest()
    trust=wd/"known hosts"
    trust.write_bytes(b"synthetic")
    host=inventory.Host("a","demo","demo","192.0.2.42",22,"demo",str(wd/"key"),str(trust),"external-overlay")
    inventory.save(wd,host,host.profile)
    cfg=wd/"sample.toml"
    cfg.write_text('[network_identity]\nnetwork_name="private"\nnetwork_secret="fixture-only"\n'
                   '[[peer]]\nuri="tcp://192.0.2.1:1234"\n')
    exe=Path(sys.executable).with_name("labmoor.exe")
    def run(action,*args):
        child=subprocess.run([exe,"--home",wd,"network",action,"--core",core,"--sha256",ref,*args,"--json"],
            env={k:v for k,v in os.environ.items() if not k.upper().startswith("PYTHON")},
            cwd=wd,timeout=10,capture_output=True)
        assert not child.stderr and not child.returncode
        assert all(x not in child.stdout for x in (b"private",b"fixture-only",b"192.0.2."))
        return json.loads(child.stdout)
    assert run("status")["process"]=="unknown"
    out=run("plan-easytier","--file",cfg,"--core-version","2.6.4","--host","a","--port","50222","--rpc-port","50223")
    assert not out["authorized"] and not out["saved"] and not out["runtime_validated"]
    print("installed managed module, offline status and plan OK")
from pathlib import Path
from tempfile import TemporaryDirectory
from labmoor.inventory import Host
from labmoor import transport
with TemporaryDirectory() as wd:
    for port,alias in ((22,"192.0.2.42"),(2222,"[192.0.2.42]:2222")):
        h=Host("demo","demo","demo","192.0.2.42",port,"demo",str(Path(wd)/"key"),
               str(Path(wd)/"trust"),"external-overlay")
        a=transport.invocation(h,loopback_port=50222)
        assert a[1:4]==["-F","none","-T"]
        opts=transport.bounded([a[0],"-G",*a[1:]],b"",5).decode().splitlines()
        assert all(o in opts for o in ("hostkeyalias "+alias,"hostname 127.0.0.1",
            "port 50222","stricthostkeychecking true","updatehostkeys false",
            "clearallforwardings yes","identityagent none"))
        print(port,"synthetic effective settings verified")
'@ | & .\.venv\p01-renew-wheel\Scripts\python.exe -I -B -
```

## 托管准备

已核实手动工作流及本地 origin/main。无 GitHub 连接工具、可用 gh 或会话令牌。未触发，故没有 run URL、实际 Python 补丁版本或作业结果。当前可供托管的基线只包含已提交内容，不含上述修正。

| 作业 | 状态 |
|---|---|
| Windows / 3.11 | 未运行 |
| Windows / 3.13 | 未运行 |
| Ubuntu / 3.11 | 未运行 |
| Ubuntu / 3.13 | 未运行 |

维护者核实 LukeBriton/LabMoor 远端 main 仍为 `0d51165e58c8150c9db52334c54bd99754339b8c` 且无并发更新，再按 [GitHub 手动调度说明](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)选择 Actions → Local scaffold checks → Run workflow → main → Run workflow。无法保证版本则停止。复核 run head SHA，不符则取消并排除结果。记录 URL、UTC、setup-python 实际版本、四个结论及失败项。检查 Ubuntu 的目录描述符测试和 Windows 的盘符测试分别实跑。新工作树需另行批准提交与上云。

## Git

起始为干净的 `## main...origin/main`，结束时 HEAD 仍是上述基线。未暂存、提交或推送。文档和文件索引检查沿用原脚本，git diff --check 和 git diff --cached --exit-code 均通过。下列为最终 git status --short --branch --untracked-files=all。

```text
## main...origin/main
 M FILES.md
 M README.md
 M docs/05-roadmap.md
 M docs/14-host-inspection.md
 M docs/adr/README.md
 M docs/status.md
 M src/labmoor/cli.py
 M src/labmoor/commands.py
 M src/labmoor/state.py
 M src/labmoor/transport.py
 M tests/test_hosts.py
 M tests/test_inspection.py
?? docs/15-managed-connectivity.md
?? docs/adr/0008-managed-easytier.md
?? docs/evidence/P01/renewed.md
?? src/labmoor/easytier.py
?? src/labmoor/managed.py
?? tests/test_managed.py
```
