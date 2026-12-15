# P01-G/B 交接和工程验证 · 2026-12-15

起始 main 干净。HEAD 和本地 origin/main 均为 2748b54d8cf7b8213f8e4bc24a62e4fe40fdc1cb，保留原提交、署名、[普通 SSH 和 A1 续验](renewed.md)及[早期失败](qualification-a1.md)。本次工作树未提交，无新运行依赖。见[实施边界](gb-plan.md)。P00 已接受，P01 暂记 awaiting cross-platform qualification，未接受，未进入 P02。

| 工作项 | 本轮证据和限制 |
|---|---|
| Core · R02/R03/R19/R20/R25、Q01–Q03、Q26、Q30 子集 | test_hosts、test_inspection、test_manifest 覆盖导入、验证、隔离、超时、跨主机部分结果、身份与缓存恢复。旧 GPU 许可须重批，见[契约](../../14-host-inspection.md) |
| 正常 GPU · Q14 前置 | [单机 A-G](gpu-gate.md)一次真实连接成功，两卡均有逐卡值，默认 Toolkit 缺失导致部分成功。A2 已备申请，未执行。未验证实际 CUDA 运行 |
| 基础设施故障 | [维护者实测](nvidia-incident.md)确认 NVML 错配。原软件缺少分类和非默认编译器发现。test_gpu、test_hosts 验证合成错配、异常输出、可选元数据、退出 6 和无身份隔离。未复测故障机，未作服务器变更 |
| P01-N · R01/R02/R19/R20 | test_managed、test_observer 用模拟进程、二进制表、JSON、受控 Python 子进程验证批准、观察、转发、清理和失效。移除队列就绪判据。真实 Windows API、官方程序、版本输出、混合网络与路由均未实测 |
| Gate B | [运行申请及风险](../../15-managed-connectivity.md)待本地文件与逐项批准。未调用供应商程序、绑定监听、加入网络或执行受管 SSH。不能宣布免 GUI 日常可用。独立于通用 Core 验收 |
| 跨平台 | 本机 Windows 10 / Python 3.13.7 通过。Linux 仅静态检查及远端一次固定探针。四组 Actions 均未执行，跨平台证据待补 |

## 工程结果

基线 177 项通过，3 子测试通过，跳过 1 项。开发中修正列表缺类型、过长行及一个误把空驱动列视为缺列的测试样本。最终工作树和解包后各 244 项通过，3 子测试通过，0 失败，Windows 均跳过 Linux 管道选择器和目录描述符两项。原生与 Linux 目标 strict mypy 各 16 个源文件，Ruff 检查及格式通过。以下在仓库根执行，分段执行时沿用首段的解释器路径及进程内 pip 设置。构建路径首次运行前不存在，复核请更换新目录。


```powershell
$dev='.\.venv\p00q-dev\Scripts\python.exe'
$clean='.\.venv\p01-gb-wheel\Scripts\python.exe'
$env:PIP_CONFIG_FILE='nul'
& $dev -I -m ruff format src tests
& $dev -I -VV
& $dev -I -c "import platform; print(platform.system(), platform.release(), platform.version(), platform.machine())"
& $dev -I -m pip --isolated --disable-pip-version-check list --format=freeze
& $dev -I -m pip --isolated --disable-pip-version-check check
& $dev -I -m pytest -q
& $dev -I -m ruff check .
& $dev -I -m ruff format --check .
& $dev -I -m mypy --strict src
& $dev -I -m mypy --strict --platform linux src
```


```text
3 files reformatted, 20 files left unchanged
Python 3.13.7 (tags/v3.13.7:bcee1c3, Aug 14 2025, 14:15:11) [MSC v.1944 64 bit (AMD64)]
Windows 10 10.0.19045 AMD64
ast_serialize==0.13.1
build==1.6.1
colorama==0.4.6
iniconfig==2.3.1
labmoor==0.1.0.dev0
librt==0.17.0
mypy==2.4.1
mypy_extensions==1.2.0
packaging==26.4
pathspec==1.1.1
pip==25.2
pluggy==1.7.0
Pygments==2.21.0
pyproject_hooks==1.3.3
pytest==9.2.0
ruff==0.17.7
setuptools==84.2.1
typing_extensions==4.16.0
wheel==0.48.0
No broken requirements found.
.................................s................................... [ 28%]
........................................................................ [ 57%]
....s................................................................... [ 86%]
.................................                                        [100%]
=========================== short test summary info ===========================
SKIPPED [1] tests\test_gpu.py:140: Linux pipe selectors
SKIPPED [1] tests\test_inspection.py:210: Linux directory descriptors
244 passed, 2 skipped, 3 subtests passed in 4.08s
All checks passed!
78 files already formatted
Success: no issues found in 16 source files
Success: no issues found in 16 source files
```

## 构建与安装

sdist 和由它构建的 wheel 均成功。15 个已载入 LabMoor 模块来源均属于解包目录，源文件、测试和 4 个示例逐字节一致。安装到新环境后只有 pip 25.2 和 labmoor 0.1.0.dev0，pip check、入口、有效和无效清单、GPU v2 合成缓存、备份恢复和离线组网计划通过。系统 ssh -G 对合成地址 22 和 2222 的 HostKeyAlias、严格验钥及隔离选项均符合预期，未发起连接。

| 产物 | SHA-256 |
|---|---|
| labmoor-0.1.0.dev0.tar.gz | 376bb9eba42435ada13f0defbbaa85acdfc8156db3c04a4c178298b1da7095fa |
| labmoor-0.1.0.dev0-py3-none-any.whl | 68548de7aa1198ea29167d8395b08a28c99e42b72d0a7dc74bb6e5f090f73fcd |


```powershell
& $dev -I -m venv .venv\p01-gb-wheel
& $dev -I -m build --no-isolation --outdir .venv\p01-gb-dist
Get-FileHash -Algorithm SHA256 -Path .venv\p01-gb-dist\* | Format-Table -HideTableHeaders Hash
New-Item -ItemType Directory -Path .venv\p01-gb-unpack | Out-Null
& $dev -I -m tarfile -e .venv\p01-gb-dist\labmoor-0.1.0.dev0.tar.gz .venv\p01-gb-unpack --filter data
Get-FileHash -Algorithm SHA256 -Path .venv\p01-gb-dist\* | Format-List Hash,Path
@'
import os, sys, pytest
from pathlib import Path
root = Path(".venv/p01-gb-unpack/labmoor-0.1.0.dev0").resolve()
for f in ("experiment.toml", "experiment.target.toml.example",
          "ssh.synthetic.conf", "easytier.synthetic.toml"):
    assert (root / "examples" / f).read_bytes() == (Path("examples") / f).read_bytes()
for p in [*Path("tests").glob("test_*.py"), *Path("src/labmoor").glob("*.py")]:
    assert (root / p).read_bytes() == p.read_bytes()
os.chdir(root)
sys.path.insert(0, str(root / "src"))
import labmoor
assert Path(labmoor.__file__).resolve().is_relative_to(root / "src")
result = pytest.main(["-q"])
used = [m for n,m in sys.modules.items() if n == "labmoor" or n.startswith("labmoor.")]
assert all(Path(m.__file__).resolve().is_relative_to(root / "src") for m in used)
print(len(used), "extracted LabMoor modules verified, 4 fixtures verified")
raise SystemExit(result)
'@ | & $dev -I -
```


```powershell
& $clean -I -m pip --isolated --disable-pip-version-check install --no-index .venv\p01-gb-dist\labmoor-0.1.0.dev0-py3-none-any.whl
& $clean -I -m pip --isolated --disable-pip-version-check check
& $clean -I -m pip --isolated --disable-pip-version-check list --format=freeze
@'
import json, os, subprocess, sys, sysconfig
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory
import labmoor

dist = distribution("labmoor")
assert dist.version == "0.1.0.dev0"
assert Path(labmoor.__file__).resolve().is_relative_to(Path(sysconfig.get_path("purelib")))
assert any(e.group == "console_scripts" and e.name == "labmoor" and
           e.value == "labmoor.cli:main" for e in dist.entry_points)
assert all('extra == "dev"' in req for req in dist.requires or [])
exe = Path(sys.executable).with_name("labmoor.exe")
examples = Path("examples").resolve()
env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
with TemporaryDirectory() as temp:
    wd = Path(temp)
    assert not wd.resolve().is_relative_to(Path.cwd().resolve())
    def run(args, code=0):
        p = subprocess.run(args, cwd=wd, env=env, capture_output=True, timeout=10)
        assert p.returncode == code and not p.stderr
        return p.stdout.decode("utf-8").strip()
    for cmd in ([exe], [sys.executable, "-I", "-m", "labmoor"]):
        assert run([*cmd, "--version"]) == dist.version
    assert "validate" in run([exe, "--help"])
    sample = wd / "\u5b9e\u9a8c 1.toml"
    sample.write_bytes((examples / "experiment.toml").read_bytes())
    expected = {"ok": True, "schema_version": 1, "execution": "not_submitted"}
    for path in (sample, examples / "experiment.toml"):
        assert json.loads(run([exe, "validate", path, "--json"])) == expected
    invalid = wd / "private-example.toml"
    invalid.write_bytes(b"\xff")
    for opts, error in [
        ([], "INVALID_ARGUMENTS"),
        (["--private-option"], "INVALID_ARGUMENTS"),
        ([invalid], "INVALID_MANIFEST"),
        ([wd / "private-missing.toml"], "INVALID_MANIFEST"),
        ([examples / "experiment.target.toml.example"], "INVALID_MANIFEST"),
    ]:
        raw = run([exe, "validate", "--json", *opts], 2)
        data = json.loads(raw)
        assert data["ok"] is False and data["error"]["code"] == error
        assert "private" not in raw and str(wd) not in raw
    assert set(wd.iterdir()) == {sample, invalid}
    assert Path(labmoor.__file__).with_name("_probe.py").is_file()
    home = wd / "\u79c1\u6709 store"
    def offline(*args, code=0):
        raw = run([exe, "--home", home, *args, "--json"], code)
        assert "example.invalid" not in raw and "synthetic_user" not in raw
        data = json.loads(raw)
        assert data["ok"] == (code == 0)
        return data
    assert offline("hosts", "list")["hosts"] == []
    pick = ["hosts", "import-ssh", "--file", examples / "ssh.synthetic.conf",
            "--alias", "demo-gpu", "--id", "demo"]
    plan = offline(*pick)
    assert not plan["saved"] and not home.exists()
    assert not offline(*pick, "--confirm", plan["profile"])["authorized"]
    assert offline("hosts", "validate")["count"] == 1
    assert offline("doctor", "--host", "demo", "--cached", code=3)["hosts"][0][
        "error"] == "NOT_AUTHORIZED"
    anchor = wd / "known hosts"
    anchor.write_text("synthetic test marker only")
    add = ["hosts", "add", "--id", "a", "--address", "example.invalid",
           "--user", "synthetic_user", "--identity-file", wd / "absent",
           "--known-hosts", anchor, "--mode", "external-overlay"]
    assert offline(*add, "--confirm", offline(*add)["profile"])["saved"]
    grant = ["hosts", "authorize", "--host", "a", "--gpu", "--known-hosts", anchor]
    binding = offline(*grant)["binding"]
    assert offline(*grant, "--confirm", binding)["authorized"]
    assert offline("doctor", "--host", "a", code=4)["hosts"][0]["state"] == "unavailable"
    from labmoor.state import now
    card = dict(uuid="GPU-12345678-0000-0000-0000-000000000000", model="Synthetic", total_mib=1000, free_mib=800,
                utilization=5, driver="555.1")
    data = dict(version=2, tools=[dict(operation=op,available=True,exit=0,duration_ms=7,
                category="OK",nvml=None) for op in ("devices","capability")], os="Linux", arch="x86_64", environments=[], gpus=[card],
                driver_cuda="12.5", toolkit="11.8")
    cache = home / "state/cache-a.json"
    cache.write_text(json.dumps(dict(version=1, host="a", binding=binding, ttl=300,
        scope=dict(system=False, gpu=True, env_count=0), observed_at=now().isoformat(),
        data=data, failure=None)))
    assert offline("doctor", "--host", "a", "--cached")["hosts"][0]["data"] == data
    assert offline("gpu", "list", "--host", "a")["hosts"][0]["data"]["gpus"] == [card]
    assert "MiB free" in run([exe, "--home", home, "gpu", "list", "--host", "a"])
    offline("cache", "backup", "--host", "a")
    cache.write_text("corrupt")
    offline("doctor", "--host", "a", code=5)
    assert offline("cache", "restore", "--host", "a")["restored"]
    assert offline("doctor", "--host", "a")["hosts"][0]["data"] == data
    offline("hosts", "revoke", "--host", "a")
    offline("cache", "restore", "--host", "a", code=3)
    assert offline("network", "import-easytier", "--file", examples / "easytier.synthetic.toml",
                   "--core-version", "2.4.3")["preview_only"]
    offline("network", "connect", "synthetic", code=2)
print("wheel OK: metadata, versions, help, manifests, offline CLI and synthetic cache")
'@ | & $clean -I -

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
'@ | & $clean -I -
@'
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
'@ | & $clean -I -
```

## Actions 待独立许可

仅核实本机未定位到 gh、两个默认安装路径不存在，两个令牌环境变量均未设置。没有发起远端操作。当前工作流仅 workflow_dispatch、contents read。当前可指定的已推送基线为 2748b54d8cf7b8213f8e4bc24a62e4fe40fdc1cb，不包含本轮修改。


```powershell
Get-Command gh,gh.exe -ErrorAction SilentlyContinue
Test-Path "$env:ProgramFiles\GitHub CLI\gh.exe"
Test-Path "$env:LOCALAPPDATA\Programs\GitHub CLI\gh.exe"
[bool]$env:GH_TOKEN
[bool]$env:GITHUB_TOKEN
git rev-parse HEAD origin/main
git show HEAD:.github/workflows/ci.yml
```

另获执行许可后，在 LukeBriton/LabMoor 的 Commits 核对 main 最新完整 SHA 与预定值相同。进入 Actions → Local scaffold checks → Run workflow，选择 main 并运行一次。核对运行详情 head_sha，若有变化不得将该结果归于原定提交。分别保存 Windows 3.11、Windows 3.13、Ubuntu 3.11、Ubuntu 3.13 的运行链接、环境、结论和跳过项。Ubuntu 应执行目录描述符用例。本轮变更另批提交推送后，应改用实际新 SHA 再核实 Linux 管道选择器在两项 Ubuntu 作业均未跳过。无需改变触发条件。托管检查不覆盖真实 SSH 或组网。

## 文件及 Git 核对


```powershell
@'
import ast, json, re, tomllib, subprocess
from pathlib import Path

def read(p):
    return Path(p).read_text(encoding="utf-8")

files = re.findall(r"^- \x60(.+?)\x60$", read("FILES.md"), re.M)
git_files = subprocess.check_output(
    ["git", "ls-files", "--cached", "--others", "--exclude-standard"], text=True
).splitlines()
assert files == sorted(set(git_files))
for name in files:
    s = read(name)
    if name.endswith(".md"):
        assert not any(line.startswith(("<<<<<<", ">>>>>>")) for line in s.splitlines())
    assert s.endswith("\n") and not re.search(r"[ \t]+$", s, re.M), name
    if name.endswith(".py"):
        ast.parse(s, filename=name)
    if ".toml" in name:
        tomllib.loads(s)
    if name.endswith(".md"):
        assert s.count("\x60\x60\x60") % 2 == 0, name
        for obj in re.findall(r"\x60{3}json\n(.*?)\n\x60{3}", s, re.S):
            json.loads(obj)
        for link in re.findall(r"\]\(([^)]+)\)", s):
            if "://" not in link:
                assert (Path(name).parent / link.split("#")[0]).exists(), (name, link)

def rows(name, letter):
    return re.findall(r"^\| (" + letter + r"\d+) ", read(name), re.M)

matrix = "docs/evidence/P00/matrix.md"
assert rows("docs/01-requirements.md","R") == rows(matrix,"R") == [
    f"R{i:02}" for i in range(1,32)
]
cases = rows("docs/06-qualification.md","Q")
assert cases == [f"Q{i:02}" for i in range(1,33)]
assert set(cases) == set(re.findall(r"Q\d+",read(matrix)))
upstream = read("docs/evidence/P00/upstream.md")
assert len(set(re.findall(r"/commit/([0-9a-f]{40})",upstream))) == 21
print(len(files), "files, 31 requirements, 32 cases, 21 pinned revisions")
'@ | & $dev -I -B -
git diff --check
git diff --cached --exit-code
git log -3 --format='%H %P %s%n%(trailers:key=Assisted-by)'
git status --short --branch --untracked-files=all
```

文件索引及文档校验通过，共 90 个文件、31 项需求、32 项用例、21 个原始固定版本。git diff --check 及暂存区差异检查通过。结束时 17 个已修改文件，8 个未跟踪文件。

```text
## main...origin/main
 M FILES.md
 M README.md
 M docs/05-roadmap.md
 M docs/14-host-inspection.md
 M docs/15-managed-connectivity.md
 M docs/adr/0008-managed-easytier.md
 M docs/status.md
 M src/labmoor/_probe.py
 M src/labmoor/cli.py
 M src/labmoor/commands.py
 M src/labmoor/easytier.py
 M src/labmoor/managed.py
 M src/labmoor/observations.py
 M src/labmoor/state.py
 M tests/test_hosts.py
 M tests/test_inspection.py
 M tests/test_managed.py
?? docs/evidence/P01/gb-plan.md
?? docs/evidence/P01/gb-verification.md
?? docs/evidence/P01/gpu-gate.md
?? docs/evidence/P01/nvidia-incident.md
?? src/labmoor/_winstate.py
?? src/labmoor/observer.py
?? tests/test_gpu.py
?? tests/test_observer.py
```

## 建议提交

1. `docs(p01): record confirmed NVML driver and library mismatch`
2. `feat(inspect): validate GPU v2 reports and opt-in CUDA metadata`
3. `feat(network): observe Windows EasyTier and gate one managed SSH inspection`
4. `docs(p01): record healthy GPU qualification and remaining approval gates`

建议每条提交沿用维护者指定的 `Assisted-by: Codex:GPT-6.3 Astra`。当前未暂存、提交、推送或发布。
