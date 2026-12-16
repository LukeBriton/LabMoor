# P02-Q 本地工程记录 · 2026-12-16

基线、范围及门槛见[交接](README.md)。下列均在 D 盘工作树使用已有工具，无新增开发依赖或系统安装。构建和干净安装使用新的忽略目录。复验请换用新目录。按 src/labmoor 内相对 POSIX 路径排序，对 32 个 .py 的相对文件名与字节 SHA-256 二元列表取 private.digest，得到 `4db548c4b031489ad4837d524e62f7f7c1c7f9a6dbae89994bb82fdadbfb6c21`。

## Windows 10 AMD64 19045

CPython 3.13.7 MSC 1944，SQLite 3.50.4，pytest 9.2.0，Ruff 0.17.7，mypy 2.4.1，pip 25.2，build 1.6.1，setuptools 84.2.1，wheel 0.48.0。版本来自解释器、sqlite3.sqlite_version 及 pip list --disable-pip-version-check。首次静态检查发现 Windows 下三处 POSIX 类型错误，已加显式平台分支。开发中 65 项合成及首轮 435 项通过。新增四项合成和三项 Linux 用例后重新全量验证，以下为最终结果。

```powershell
$python = (Resolve-Path '.venv/p00q-dev/Scripts/python.exe').Path
& $python -I -VV
& $python -I -m pip --isolated --disable-pip-version-check check
& $python -I -B -m pytest -q --tb=short -rs
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $python -I -m ruff check .
& $python -I -m ruff format --check .
& $python -I -m mypy --strict src
& $python -I -m mypy --strict --platform linux src
& $python -I -B -m labmoor validate examples/experiment.toml --json
& $python -I -B -m labmoor runner bundle --json
& $python -I -m mypy --strict --platform linux --python-version 3.13 src
& $python -I -m mypy --strict --platform win32 --python-version 3.13 src
```

上述各项退出 0。工作树 439 passed，11 skipped，3 subtests passed，19.71 s。跳过 test_gpu 的 Linux 管道、test_inspection 的 Linux 目录描述符及 9 项 LinuxRunner。Ruff lint 通过，format 116 个文件合规。四组严格 mypy（配置默认 3.11，加 3.13，Windows 和 Linux 目标）各 32 个文件通过。清单返回 execution=not_submitted。Runner 摘要及大小见[申请](gates.md)。

## 已有本机 Linux · T1

沙箱内 WSL 列表初次拒绝访问，获准只读查询后确认 WSL1 Ubuntu-24.04。系统内核标识 4.4.0-19041-Microsoft，普通用户，Python 3.12.3，SQLite 3.45.1，有 procfs 启动计数和 boot ID，无 pytest，未安装依赖。使用标准库 unittest。通过 Python 子进程运行测试用本地 POSIX shell 和真实 zipapp，模拟 SSH 传输及交互确认。仅操作临时私有目录、短时自有 CPU 子进程。没有运行 Windows 跳过的两项 P01 Linux 用例或完整 Linux pytest。

```powershell
wsl.exe --list --verbose
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 PYTHONPATH=src /usr/bin/python3 -B -m unittest discover -s tests -p test_runner_linux.py -v
```

进程用例逐步增加，6 项、8 项、最终 9 项全部通过。最终 10.388 s，0 跳过，退出 0。覆盖私有安装、重复安装和篡改拒绝、正常与非零退出、启动端提前结束、字符与凭据隔离、超量输出、四个并发提交、程序身份变化、模拟丢失答复后由全新 CLI 读取同一 Run、直接子进程 TERM、TERM 后正常退出、到期升级 KILL。各已启动作业终态后核对记录的子进程与监督者已无活跃匹配。受控关闭无法覆盖真实 SSH、整机退出或管理员回收，boot 变化仅做合成测试。

## sdist 和干净安装

```powershell
$env:PIP_CONFIG_FILE='nul'
$env:PIP_NO_INDEX='1'
& $python -I -m build --no-isolation --outdir .venv/p02-dist | Select-Object -Last 4
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Get-FileHash -Algorithm SHA256 -Path .venv/p02-dist/* | Format-List Hash,Path
New-Item -ItemType Directory -Path .venv/p02-unpack -ErrorAction Stop | Out-Null
& $python -I -m tarfile -e .venv/p02-dist/labmoor-0.1.0.dev0.tar.gz .venv/p02-unpack --filter data
& $python -I -m venv .venv/p02-wheel
$clean='.venv/p02-wheel/Scripts/python.exe'
& $clean -I -m pip --isolated --disable-pip-version-check install --no-index .venv/p02-dist/labmoor-0.1.0.dev0-py3-none-any.whl
& $clean -I -m pip --isolated --disable-pip-version-check check
& $clean -I -m pip --isolated --disable-pip-version-check list --format=freeze
& $clean -I -B -m labmoor runner bundle --json
```

均退出 0。labmoor 0.1.0.dev0 的 sdist SHA-256 为 `d8c4ecd8f807015bd1dbe641fcf15156ac02616aa00cf2398b28812cb2eed3d8`。由 sdist 构建的 wheel 为 `586205e2086a41f0b8d0dd4d07fe7949ff448ed87347471b5144f0a9454f4f45`。仅安装 labmoor 与环境自带 pip，pip check 通过，Runner 摘要相同。

```powershell
@'
import os,sys,pytest
from pathlib import Path
root=Path(".venv/p02-unpack/labmoor-0.1.0.dev0").resolve()
files=[*Path("tests").glob("test_*.py"),*Path("src/labmoor").rglob("*.py")]
for name in ("experiment.toml","existing-run.toml","experiment.target.toml.example",
             "ssh.synthetic.conf","easytier.synthetic.toml"):
    files.append(Path("examples")/name)
for p in files:
    assert (root/p).read_bytes()==p.read_bytes(), p
print(len(files),"files identical")
os.chdir(root)
sys.path.insert(0,str(root/"src"))
import labmoor
result=pytest.main(["-q","--tb=short","-rs"])
used=[m for n,m in sys.modules.items() if n=="labmoor" or n.startswith("labmoor.")]
assert all(Path(m.__file__).resolve().is_relative_to(root/"src") for m in used)
print(len(used),"modules from extracted source")
raise SystemExit(result)
'@ | & $python -I -B -
```

解包后的源码、测试、5 个示例共 48 个文件逐字节相同，31 个加载模块均来自解包目录。439 passed，11 skipped（同工作树），3 subtests passed，19.40 s，退出 0。

```powershell
$clean='.venv/p02-wheel/Scripts/python.exe'
@'
from pathlib import Path
import sys, subprocess, tempfile, json, sysconfig
from labmoor import inventory
import labmoor
assert Path(labmoor.__file__).resolve().is_relative_to(Path(sysconfig.get_path("purelib")))
exe=Path(sys.executable).with_name("labmoor.exe")
fixture=Path("examples/existing-run.toml").read_bytes()
with tempfile.TemporaryDirectory() as temp:
    home=Path(temp)/"\u79c1\u6709 plan"
    home.mkdir()
    key,trust=home/"key",home/"trust"
    key.touch()
    trust.write_bytes(b"synthetic")
    host=inventory.Host("demo","demo","demo","test.invalid",22,"demo",str(key),str(trust),"native")
    inventory.save(home,host,host.profile)
    source=home/"\u793a\u4f8b.toml"
    source.write_bytes(fixture)
    def run(*args,code=0):
        p=subprocess.run([exe,"--home",home,*args,"--json"],cwd=home,input=b"",
                         capture_output=True,timeout=8)
        assert p.returncode==code and not p.stderr,(p.returncode,args[0])
        return json.loads(p.stdout)
    plan=run("plan",source)
    assert plan["plan"]["runner"]==run("runner","bundle")["runner"]
    assert not run("runs","list")["runs"]
    args=["apply",plan["plan"]["plan_id"],"--confirm",plan["plan_digest"]]
    assert run(*args,code=3)["error"]["code"]=="OPERATOR_REQUIRED"
    assert not run("runs","list")["runs"]
    assert run("status","bogus",code=2)["error"]["code"]=="UNKNOWN_RUN"
    print("installed CLI offline checks passed")
'@ | & $clean -I -B -
if ($LASTEXITCODE) { exit $LASTEXITCODE }
@'
import sys,pytest
from pathlib import Path
site=Path(".venv/p02-wheel/Lib/site-packages").resolve()
sys.path.insert(0,str(site))
import labmoor
for p in Path("src/labmoor").rglob("*.py"):
    assert (site/p.relative_to("src")).read_bytes()==p.read_bytes()
result=pytest.main(["tests/test_execution.py","tests/test_provider.py","-q","-rs"])
used=[m for n,m in sys.modules.items() if n=="labmoor" or n.startswith("labmoor.")]
assert all(Path(m.__file__).resolve().is_relative_to(site) for m in used)
print(len(used),"modules from installed wheel")
raise SystemExit(result)
'@ | & $python -I -B -
```

干净环境中直接调用已安装 CLI 的 Unicode 预览、离线记录、非交互拒绝、未知 Run 错误通过。开发解释器加载该安装目录的 31 个模块，源文件逐字节一致。69 项 P02 及 40 项 P01 provider 回归共 109 passed，0 跳过，12.80 s，退出 0。

## 文档和版本边界

执行 [P01 的文件索引及文档脚本](../P01/gb-verification.md)，开发解释器相同。核对 FILES.md、UTF-8、无尾随空白、Python 和 TOML 语法、Markdown 围栏、JSON 片段及本地链接。核对 31 个 R、32 个 Q、21 个原始上游 SHA。另核对申请中 Python 代码块的 UTF-8 散列。执行 `git diff --exit-code a238f0b -- .github pyproject.toml docs/evidence/P01`、`git diff --check`、`git diff --cached --check`。最终 Git 状态与提交 SHA 通过交接消息记录，提交对象由该记录所在的 Git 历史定位。
