# P01 本地工程复核 · 2026-12-15

从仓库根目录以 PowerShell 运行。源版本为 P00-Q `0e027fd1221a0f522587dba7f9fd614083515ae0` 加[交接文件清单](README.md)中的未提交修改。复用获批的隔离开发环境，未修改全局包、Conda 或依赖范围。最终构建用新的私有临时目录，以下命令记录首次创建过程，复验应使用空的新路径。早期 p01-dist 产物已被 p01-final-dist 证据取代。

## 环境和本地结果

Windows 10 10.0.19045 AMD64，CPython 3.13.7，bcee1c3，MSC v.1944 64 bit。开发环境 pip check 正常，版本清单如下。

```text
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
```

```powershell
$dev='.\.venv\p00q-dev\Scripts\python.exe'
$clean='.\.venv\p01-final-wheel\Scripts\python.exe'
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
```

- 修改前 19 项和 3 个子测试通过。最终 103 项、3 个子测试通过，失败 0，跳过 1。test_linux_metadata_links 依赖 Linux 目录描述符。未使用 WSL、研究服务器或在线 SSH。Ruff 检查和格式验证通过，两个 strict mypy 目标均通过 12 个源文件。Linux 静态检查不覆盖运行时。
- 开发期间纠正了 argparse 类型参数在运行时求值、Linux 专用接口在 Windows 的类型检查和合成路径规范化问题。进一步限制 UNC、非法时间戳和缓存字段，改为按目录描述符读取、只检查 Conda 历史文件存在性，管道并发收发，独立保留身份异常。最后一次变更后重新运行测试、构建和安装。
- 源码树、构建、解包测试、安装和安装后检查各自通过。所有最终本地验证命令退出 0。GitHub 工具探测与未执行项目单列。

## 打包与解包测试

```powershell
& $dev -I -m venv .venv\p01-final-wheel
& $dev -I -m build --no-isolation --outdir .venv\p01-final-dist
Get-FileHash -Algorithm SHA256 -Path .venv\p01-final-dist\* | Format-Table -HideTableHeaders Hash
New-Item -ItemType Directory -Path .venv\p01-final-unpack | Out-Null
& $dev -I -m tarfile -e .venv\p01-final-dist\labmoor-0.1.0.dev0.tar.gz .venv\p01-final-unpack --filter data
Get-FileHash -Algorithm SHA256 -Path .venv\p01-final-dist\* | Format-List Hash,Path
@'
import os, sys, pytest
from pathlib import Path
root = Path(".venv/p01-final-unpack/labmoor-0.1.0.dev0").resolve()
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

构建后端使用开发环境中已核对版本的 setuptools。先生成 sdist，再从 sdist 构建 wheel。解包测试核对四个 fixture、全部测试文件及包源码，切换工作目录、显式优先解包 src，前后验证实际导入路径。11 个已加载的 LabMoor 模块均来自解包树，结果同为 103 通过、3 子测试通过、1 Linux 专用跳过、0 失败。

| .venv/p01-final-dist 下的产物 | SHA-256 |
|---|---|
| labmoor-0.1.0.dev0.tar.gz | `74876AECD749E5E2780D3285A7043FBFF83D3F6707241317A355748475D08764` |
| labmoor-0.1.0.dev0-py3-none-any.whl | `A8F249DAC2C454DC623EC2D50F8FE17AAE12740E3055AF50BD6B7882F5119189` |

## 干净环境与已安装命令

```powershell
& $clean -I -m pip --isolated --disable-pip-version-check install --no-index .venv\p01-final-dist\labmoor-0.1.0.dev0-py3-none-any.whl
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
    card = dict(uuid="GPU-12345678", model="Synthetic", total_mib=1000, free_mib=800,
                utilization=5, driver="555.1")
    data = dict(version=1, os="Linux", arch="x86_64", environments=[], gpus=[card],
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
```

安装后仅有 pip 25.2 和 labmoor 0.1.0.dev0，pip check 通过。脚本在仓库外的临时工作目录运行控制台入口，检查模块来源、安装元数据、探测文件、两个版本入口、帮助、两种有效清单、五种失败、登记与授权、离线缓存、损坏恢复和合成 TOML。实际输出为 `wheel OK: metadata, versions, help, manifests, offline CLI and synthetic cache`。测试直接生成合成缓存，未使用远端刷新。

## 托管检查阻塞及手动步骤

```powershell
Get-Command gh,gh.exe -ErrorAction SilentlyContinue
Test-Path "$env:ProgramFiles\GitHub CLI\gh.exe"
Test-Path "$env:LOCALAPPDATA\Programs\GitHub CLI\gh.exe"
[bool]$env:GH_TOKEN
[bool]$env:GITHUB_TOKEN
git rev-parse HEAD origin/main
git show HEAD:.github/workflows/ci.yml
```

本机没有可用的 GitHub 连接工具或 gh，两个常见安装位置、两个令牌存在性检查均为 False。未读取或输出令牌值。HEAD 和本地 origin/main 同为指定 SHA，未在线核实远端。基线工作流为手动触发、contents read，四项独立执行。矩阵覆盖声明的 Python 3.11 下限和一个较新版本，分别在 Windows 与 Linux 检查。未触发工作流，无 run ID。

| P00-Q 作业 | 结果 |
|---|---|
| ubuntu-latest / 3.11 | 未运行 |
| ubuntu-latest / 3.13 | 未运行 |
| windows-latest / 3.11 | 未运行 |
| windows-latest / 3.13 | 未运行 |

1. 有写权限的维护者先在 LukeBriton/LabMoor 核准远端 main 最新提交完整 SHA 为 `0e027fd1221a0f522587dba7f9fd614083515ae0`。检查该提交的 .github/workflows/ci.yml 与本记录相符。确保没有并发推进分支或其他人已用掉本次授权。分支不符、不可控、工作流不可用或需要改设置则停止。
2. 按 [GitHub 手动运行说明](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)进入 Actions → Local scaffold checks → Run workflow，选择 Branch 为 main，再确认一次，限一次。界面选择分支，无法直接锁住提交。
3. 立即核对 run 的实际 head SHA。若不符则取消并排除结果，不重试。记录链接、run ID、UTC、四个作业的独立结论与失败步骤。范围仅为可编辑安装、pytest、Ruff、mypy 和示例验证。P01 上云、干净安装、SSH 和 EasyTier 均需各自证据。

## 文档、文件索引与 Git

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

本地链接、文本空白、Python 语法、TOML、JSON 代码块、文件索引、R01–R31、Q01–Q32 与 P00 的 21 个固定上游修订逐项核对。Git 空白及暂存区检查通过，变更文件和状态见[交接](README.md)。
