# Research Pilot · 按提交核验

[现场结果](../P05/research-pilot.md)与[工作台需求矩阵](research-workbench.md)
区分 T0–T4。这里记录可复查的提交、工具链和验证命令。托管运行号与提交关联，
不能沿用到其他版本。所有记录均为私有开发范围，未发布安装包。

## 本地控制端

Windows x64 Python 3.13.7，构建环境为 build 1.6.1、setuptools 84.2.1、
pip 25.2、pytest 9.2.0、Ruff 0.17.7、mypy 2.4.1。另用 WSL1 中的 Ubuntu
24.04、系统 Python 3.12.3 与隔离的本机依赖目录。两侧不连接研究网络，
Linux 本机受控 Runner 实际创建子进程，不使用现场数据。启动器另用含中文、
空格和 `&` 的路径做新用户与重复打开测试。

| 提交和测试方式 | Windows 通过 / 跳过 | 本机 Linux 通过 / 跳过 |
|---|---|---|
| `541a139` 导出源码 | 1144 / 91，另有 118 子例，365.72 s | 1226 / 1，另有 129 子例，431.61 s |
| `5c8a195` 导出源码 | 1164 / 91，另有 118 子例，357.28 s | 1246 / 1，另有 129 子例，419.71 s |
| `5c8a195` 已构建 wheel，指定 52 个测试模块 | 517 / 22，210.84 s | 539 / 0，174.69 s |
| `510f64d` 导出源码，含双回执丢失与计划观测替换 | 1170 / 92，另有 118 子例，354.41 s | 1253 / 1，另有 129 子例，413.12 s |
| `a638762` 导出源码，含离线连接记录与两种通道声明 | 1180 / 93，另有 118 子例，481.14 s | 1264 / 1，另有 129 子例，620.27 s |
| `a638762` 已构建 wheel，指定 54 个测试模块 | 533 / 24，296.84 s | 557 / 0，235.12 s |

本机源码由 `git archive` 导出独立目录。Windows 全量。WSL 源码测试通过
`PYTHONPATH` 指定本机依赖和 `src`，由于 Gate E、F 的独立子进程以 `-I`
启动，这两项单独从安装内容验证。不得合计不同方式的通过数。wheel 测试在仓库内
运行原测试，关闭测试框架的 `pythonpath` 注入，覆盖 `test_gate_e.py`、
`test_gate_f.py`、`test_research_*.py`、`test_workbench_*.py`、
`test_agent_*.py`、`test_local_installer.py`。Windows 检查加载的 LabMoor 模块
均来自独立安装目标，两个安装版分别为 118、119 个。WSL 用独立解释器和 `._pth` 指向解包内容。
另在新建的无 pip 环境从本地 wheel 安装，不用索引或依赖解析。

`5c8a19560daf2ad978ee2d2d0d0a235591120cba` 的该次本机构建如下。
同名 wheel 的归档时间、元数据和内容可能不同，安装必须核对实际交付的摘要。

| 项目 | B | SHA-256 |
|---|---:|---|
| sdist | 546589 | `d9d6a3c3c760565995c9908851a7aea59bb9a0c7971b896769e00650c53c0139` |
| 通用 wheel | 398140 | `304e05a83dc9a6b51dc1f186292f6609e7d6399db9b2dc6e08444af247288c5e` |

`a63876219ae50aee8af6eaa35425fbf22abe82b6` 的本机构建用于连接记录、安装版
界面及最后一轮系统巡检。原协议和引导命令摘要不变。

| 项目 | B | SHA-256 |
|---|---:|---|
| sdist | 555120 | `9393a30c6bc7e838bb9221ddd9f33830e5cac5eaeded8bab6cbfcb17f270a54f` |
| 通用 wheel | 402655 | `11020f4c005e3803360609aeee70e1679fb5f969ee1276e690b830a53a43ec5c` |

## 归档独立复算

Windows 和 WSL 的上述安装内容各自重新生成三个归档与一条引导命令，长度和摘要
均如下。v1、v2 与维护者要求的冻结值一致。v3 与本轮三台部署时的值相同。
不通过本机重算推断远端文件当前内容。压缩命令可能受压缩库版本影响，
实际恢复必须匹配既有部署。

| 归档或命令 | B | SHA-256 |
|---|---:|---|
| `p02.1` | 34612 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |
| `p03.1` | 57461 | `aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604` |
| `research-3.1` | 122037 | `98aa2571ad5a9acc7db073c0e70048e92b193968f031f05d5cedbd4d8f346547` |
| v3 引导命令 UTF-8 | 9030 | `1f4eeb58bdb26811675efb91c22948cea2e259d8c680a15905fce434ac201f1b` |

在装好待核对 wheel 的私有解释器中用 `-I -B` 执行以下代码，只打印长度和摘要。

```python
from hashlib import sha256

from labmoor.execution import bundle
from labmoor.research import deployment

for data in (
    bundle.archive(),
    bundle.archive(snapshot=True),
    deployment.archive(),
    deployment.command().encode(),
):
    print(len(data), sha256(data).hexdigest())
```

## 命令与受控验证

在已备齐开发依赖的源码根执行。`python` 指向当前受测开发解释器。独立构建输出到
不存在的新目录。源码测试不读取私有实验库存。新用户安装和既有根恢复分别按
[安装说明](../../23-research-workbench.md#安装和启动)操作。

```text
python -I -B -m pytest -q -o addopts= -p no:cacheprovider --tb=short
python -I -B -m ruff check .
python -I -B -m ruff format --check .
python -I -B -m mypy --strict src
python -I -B -m mypy --strict --platform linux src
python -I -B -m build --no-isolation --outdir NEW_DIST
npm install --offline --ignore-scripts --no-audit --no-fund
npm run build
npm test
git diff --check
```

- WSL 源码运行使用 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`、`PYTHONDONTWRITEBYTECODE=1`
  和上文的 `PYTHONPATH`，执行 `/usr/bin/python3.12 -B -m pytest`，相同 pytest
  参数另加 `--ignore=tests/test_gate_e.py --ignore=tests/test_gate_f.py`。
- Node 22.18.0、npm 10.9.3、TypeScript 5.9.3、playwright-core 1.56.1。
  离线安装使用已备缓存，不下载浏览器。`npm run build` 检查严格类型及 16 个
  静态文件的依赖关系。`npm test` 用本机 Chromium 141.0.7390.37、临时控制根和
  受控 SSH 执行桌面、窄屏、键盘、配对、登记、审批、日志、比较、隔离与受损账本用例。
  可通过 `LABMOOR_TEST_PYTHON` 与 `LABMOOR_CHROMIUM` 指定本机受信程序。
- 已有一轮 Windows 旧环境替换用例返回 3，期望 0。单独用例和 12 次独立替换
  未再复现，保留该次异常。早期浏览器脚本在第二个确认框尚未关闭时等待工作台，
  修正等待顺序后通过。没有修改产品规则来跳过对应检查。
- 在各自已有的本机工具环境执行 `tools/check-codex.py` 与
  `tools/check-tensorboard.py`。Codex CLI 0.144.6 只读合成摘要互通，未发起模型请求。
  TensorBoard 2.22.0 读取生成的合成事件，并另在本机核对实际报告。两项独立于托管 CI。

## 既有手动工作流

核对[四格工作流](../../../.github/workflows/ci.yml)的运行号、签出提交和各作业日志。
每格为 pytest 通过数 / 跳过数以及测试秒数。工作流还包括 Ruff 检查和格式、
mypy、合成声明验证。未添加托管任务。运行号可在私有仓库 Actions 中定位。

| 运行 | Ubuntu 3.11 | Ubuntu 3.13 | Windows 3.11 | Windows 3.13 | 结论 |
|---|---|---|---|---|---|
| `50397981787` | 756 / 39，103.30 | 756 / 39，89.30 | 714 / 81，173.97 | 714 / 81，231.33 | 四格通过 |
| `50407043138` | 797 / 39，115.76 | 797 / 39，121.01 | 754 / 82，251.87 | 754 / 82，201.41 | 四格通过 |
| `50420921041` | 932 / 39，109.23 | 932 / 39，139.27 | 884 / 87，273.18 | 884 / 87，327.25 | 四格失败 |

1. `2b69ab82451fa5ab98baa660a3ca3aea65f53a80`。
2. `209bfce9059d275fe8ffdde2bff8d323b57628ee`。
3. `7fc533f3fc80b0bf2893047e10d279788367c0e2`。pytest 与 lint 通过，
   `docs/23-research-workbench.md` 第 164 行代码块前缺少空行，四格
   `ruff format --check .` 均失败，后续类型和声明验证未执行。
   `d7d71dcc5402e990aaf79bac2326dfdd66554cb0` 修正并重新检查整个仓库。
   不覆盖原失败，不重跑相同候选。

最终交付提交的运行号、签出 SHA、命令结果、逐文件变动和准确 Git 状态保存在
该提交之外的本机交接记录，便于对照同一份源码。要复查本轮范围，在仓库中将
`DELIVERED_SHA` 替换为交接记录内的完整提交。

```text
git log --reverse --format="%H %s" af38f1c8cbb263e218d4c44876e885d667104249..DELIVERED_SHA
git diff --name-status af38f1c8cbb263e218d4c44876e885d667104249..DELIVERED_SHA
git status --short --branch --untracked-files=all
git ls-remote --exit-code origin refs/heads/main
```
