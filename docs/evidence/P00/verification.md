# 本地复核 · 2026-12-15

Windows，CPython 3.13.7。提交 `58046e5` 上的未提交工作树，无安装。初始 Git 状态仅 `## main`。公开源码及发布页采用只读 HTTP 查询，未访问计算节点。上游检查详情见[固定版本表](upstream.md)。

## 实际命令和结果

在仓库根的 PowerShell 会话设置 `$env:PYTHONPATH='src'`。pytest 额外设置 `$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'`。各命令独立运行。

| 命令 | 结果 | 证据范围 |
|---|---|---|
| `git rev-parse HEAD` | 58046e5d616bb58af280d387f8122ca2eb5cc925 | 基线 39 文件 |
| `python -B -m labmoor --version` | 0，0.1.0.dev0 | 本地版本 |
| `python -B -m labmoor validate examples/experiment.toml --json` | 0，ok 与 not_submitted | Q01 正例 |
| `python -B -m labmoor validate examples/experiment.target.toml.example --json` | 2，INVALID_MANIFEST，符合预期 | Q01 拒绝草案 |
| `python -B -m labmoor validate --json` | 2，INVALID_ARGUMENTS，符合预期 | R20 参数错误 |
| `python -B -m unittest discover -s tests -p test_cli.py -v` | 0，4 项通过 | Q01、R20 的本地子集，含错误脱敏、帮助、草案拒绝、Unicode 路径与参数 |
| `python -B -m pytest -p no:cacheprovider -q` | 1，缺 pytest | 测试未收集 |
| `python -B -m ruff check . --no-cache` | 1，缺 ruff | 未运行 lint |
| `python -B -m ruff format --check . --no-cache` | 1，缺 ruff | 未运行格式检查 |
| `python -B -m mypy --no-incremental src` | 1，缺 mypy | 未运行类型检查 |
| `git diff --check` | 0 | 已跟踪文件 |

`pyproject.toml` 的 src 发现路径、入口与版本经静态检查一致。当前解释器未发现 setuptools 和 build。干净环境安装、构建、Linux 复验、托管 CI、SSH、真实作业、GPU、其他 T1–T5 均未进行。历史 Linux 15 项结果仅见[初始化记录](../initialization.md)。无许可进行补装、环境构建或上游动态复验。

## 仓库一致性复核

实际退出码 0，覆盖 53 个文件、31 条需求、32 个案例和 21 个源码版本。以下检查覆盖清单内的文件、相对链接、Python 语法、TOML 与 JSON 示例、需求和验收编号、固定提交数。远端链接的可访问性不属于本地一致性检查。

```powershell
@'
import ast, json, re, tomllib
from pathlib import Path

def read(p):
    return Path(p).read_text(encoding="utf-8")

files = re.findall(r"^- \x60(.+?)\x60$", read("FILES.md"), re.M)
assert len(files) == len(set(files))
for name in files:
    s = read(name)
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
'@ | python -B -
```

## 变更文件及交接状态

`git status --short --branch --untracked-files=all` 的输出如下。M 是已跟踪的修改，?? 是本次新增文件。未暂存或创建提交。

```text
## main
 M FILES.md
 M README.md
 M docs/00-project-brief.md
 M docs/01-requirements.md
 M docs/02-architecture.md
 M docs/03-protocol.md
 M docs/04-security.md
 M docs/05-roadmap.md
 M docs/06-qualification.md
 M docs/07-upstream-research.md
 M docs/adr/0001-local-first.md
 M docs/adr/0003-runner-transport.md
 M docs/adr/README.md
 M docs/glossary.md
 M docs/handoff/first-codex-prompt.md
 M docs/status.md
 M examples/experiment.target.toml.example
 M src/labmoor/cli.py
?? docs/08-user-workflows.md
?? docs/09-environment-management.md
?? docs/10-file-lifecycle.md
?? docs/11-execution-planning.md
?? docs/12-deployment-modes.md
?? docs/13-experiment-management.md
?? docs/adr/0006-plan-and-identity.md
?? docs/evidence/P00/README.md
?? docs/evidence/P00/matrix.md
?? docs/evidence/P00/p01-plan.md
?? docs/evidence/P00/strategy.md
?? docs/evidence/P00/upstream.md
?? docs/evidence/P00/verification.md
?? tests/test_cli.py
```
