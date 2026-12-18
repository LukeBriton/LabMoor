# P04 · 在本机核对环境和逻辑资源

[ADR-0014 限定验收](adr/0014-local-environments.md) · [环境设计](09-environment-management.md) · [合成声明](../examples/environment.toml) · [本地队列的能力限制](19-local-queue.md)

**先查证据，再决定是否允许执行导入。** 本阶段没有研究主机连接、环境感知的实验启动、GPU 检测或自动下载。以下命令使用已安装的 labmoor 和本人控制的本地盘。`$store` 是预先创建的独立私有目录，`$file` 是仓库外的 UTF-8 TOML。Windows 请先核对 ACL，Linux 使用本人独占目录。不要与同步盘、项目、环境、制品缓存或数据根混放。仅支持可信解释器、可信本地制品和单一写者。

## 1 · 先读，再关联

```powershell
labmoor env target --json
labmoor --home $store env discover $file --json
labmoor --home $store env ready $file --json
```

`target` 报告本机 CPython 的版本、ABI 和平台。只有目标确实是该机的这个解释器时才照录。`discover` 不保存、不启动环境。`ok` 描述观测操作，另查 `observation.errors` 和 `issues`。没有已通过的验证记录时，`ready` 提供缺项和 `VALIDATION_REQUIRED`，返回非零。以下为外部 venv 示例，路径与摘要必须替换。入口和 source_sha256 是操作者声明的项目身份，可以使用已核验的快照摘要。本命令不遍历项目或运行入口。argv_sha256 为紧凑 ASCII JSON 参数数组的 SHA-256，省略表示空数组。

```toml
version = 1
host = "local"
project = "demo"
source_sha256 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
entry = "main.py"
test_version = "check_v1"
imports = ["moorprobe"]
accelerator = "cpu"

[target]
python = "3.12.3"
abi = "cpython-312-x86_64-linux-gnu"
platform = "linux-x86_64"

[packages]
moorprobe = "1.0"

[environment]
id = "paper"
kind = "venv"
root = "/approved/envs/paper"
python = "bin/python"
site = "lib/python3.12/site-packages"
```

- 本机环境的 host 固定为 `local`，同时记录控制端身份摘要。kind 可为 `system`、`venv` 或 `conda`。root 为明确批准的绝对前缀。python、site 分别是相对解释器文件和允许读取元数据的目录，用正斜线。Windows venv 常用 `Scripts/python.exe`、`Lib/site-packages`。路径与实际布局逐项核实。本机允许获批的 HOME 外目录，不能据此扩大远端 P01 许可。
- 仅读取明确目录下的 dist-info/METADATA、所选模块入口、解释器、venv 的 pyvenv.cfg 或 Conda 的 conda-meta/*.json。每个元数据目录最多 2048 个直接成员，单个元数据 2 MiB、总计 16 MiB，解释器 128 MiB，单个导入入口 4 MiB。识别范围有限。系统 Python 版本在实际运行前可能未知。冲突、格式错误、缺失、不可访问分别报告。外部环境从不激活或就地升级。
- 路径分量拒绝越界、重解析点和链接，读取要求普通单链接文件。Linux venv 若解释器本身是直达绝对路径的链接，只有额外声明 `python_target` 为精确目标才允许。链接链、相对链接、共享硬链接或超出范围的 Conda 安装可能被拒。不要为通过检查修改现有环境。
- P01 只读缓存另用原 host ID 和 `[environment]` 的 `id`、`kind = "cached"`、`root = "miniconda3/envs/paper"` 三项。按原授权的 HOME 相对路径在有效范围中唯一匹配，复核许可、信任、时效与隔离。无刷新。路径缺失、过期、身份不明均停止。只支持 E0，不能用本机验证代替远端实测。
- `packages` 是精确版本要求，允许空表。比较分发名时转小写，连续的点、连字符或下划线归并成一个下划线。声明或同一元数据来源内重名一律拒绝，Conda 和 dist-info 各一条时版本必须相同。此规则不改写模块名或路径。`imports` 为最多 8 个小写顶层模块。外部环境可明确给空数组，仅做解释器与 SHA-256 功能检查。导入约束及项目声明变化需要重新审批。

```powershell
$p = labmoor --home $store env plan $file --action associate --json | ConvertFrom-Json
$p.plan
$a = labmoor --home $store env associate $file --confirm $p.plan_digest --json | ConvertFrom-Json
labmoor --home $store env inspect --record $a.record --json
```

每步核对退出码、`ok` 和需要的字段，失败即停。`plan` 写入私有计划，不改变环境。实际动作要求原操作者在真实终端复核路径、包来源与哈希、资源及测试，输入屏幕指定的确认词。有效期五分钟，审批前后复算，独占消费。重放、错动作、过期、文件或关键身份变化均拒绝。`inspect` 只显示历史，控制端私有资料不能公开转贴。

## 2 · 可选的受管构建

选择此路线时用[受管示例](../examples/environment.toml)替代上一节的外部声明，从 build 开始。必须指明本机 wheelhouse、每个包的名称、版本、批准来源标签、文件名、精确字节和 SHA-256。事先人工核对来源与许可，不填写 URL、渠道令牌或私钥。`target` 必须与当前构建解释器一致。

仓库开发环境可在新建的本机临时目录中准备无网络、无依赖的合成夹具。以下代码只创建私有目录和示例输入，不安装。将输出的两个路径分别赋给 `$store` 和 `$file`。不要用于真实包。Windows 在仓库根目录执行。

```powershell
@'
import sys, tempfile
from pathlib import Path
sys.path.insert(0, "tests")
import test_environments as fixture
root = Path(tempfile.mkdtemp(prefix="labmoor-example-")).resolve()
store = root / "private"
store.mkdir(mode=0o700)
cache = root / "wheels"
cache.mkdir(mode=0o700)
raw = fixture.wheel()
assert len(raw) == 924
assert fixture.sha(raw) == "f8755e74a91d65353dc38d161b797800475e76917650597d7ab720d7843a2f5e"
(cache / fixture.FILE).write_bytes(raw)
file = root / "demo.toml"
file.write_text(fixture.config(cache, raw), encoding="utf8")
print(store, file, sep="\n")
'@ | & '.venv/p00q-dev/Scripts/python.exe' -I -B -
```

```powershell
$p = labmoor --home $store env plan $file --action build --json | ConvertFrom-Json
$p.plan
$a = labmoor --home $store env build $file --confirm $p.plan_digest --json | ConvertFrom-Json
```

- 首版只支持 CPython Windows/Linux、小写模块名与包名相同、点分数字版本、`py3-none-any` 纯 Python 单模块 wheel。严格核对四个成员，即一个 .py 和 dist-info 的 METADATA、WHEEL、RECORD。逐项验证文件名、大小、摘要与标签，拒绝额外成员、依赖和 Requires-Python 等未支持的约束。无 sdist、编译、本地脚本入口、原生扩展、通用安装器、外部索引或隐式联网。
- 最多 32 个包，单制品及其展开内容各最多 4 MiB，两项总量分别不超过 16 MiB。建设前检查 64 MiB 空间下限。实际解释器及文件系统的额外占用、配额仍须另核。`MISSING_LOCK`、`MISSING_WHEEL`、`ARTIFACT_HASH`、`INCOMPATIBLE_WHEEL`、`ABI_MISMATCH`、`PLATFORM_MISMATCH` 等在创建前列出。
- 新前缀为私有 `environments/prefixes/<nonce>`，标准库 venv 无 pip、无系统包继承。直接在唯一最终位置创建。每次独立构建，不重定位旧环境。`environments/plans`、`consumed` 和 `results` 分别保留方案、一次消费及操作结果。失败前缀不复用、不自动修补或清理。盘满或进程中断时可能仅有已消费记录，无完整成功记录即不得使用。请保全原记录。
- 建立初始基线前重新读锁定制品，逐成员核对安装内容和 site 目录集合。成功构建只获得 E0。与外部关联一样，`$a.record` 是下一步的输入。

## 3 · 单独批准 CPU 检查

```powershell
$p = labmoor --home $store env plan $file --action validate --record $a.record --json | ConvertFrom-Json
$p.plan
$v = labmoor --home $store env validate $file --confirm $p.plan_digest --json | ConvertFrom-Json
labmoor --home $store env ready $file --record $v.record --expect $v.sample.binding --json
labmoor --home $store env drift $file --record $v.record --json
```

固定 argv 使用隔离的 `-I -B -S`、独立字节码缓存前缀、最小环境和空 CUDA_VISIBLE_DEVICES。先核对真实解释器、Python、ABI 和平台，显式加入所选 site，检查模块来源和导入，执行固定 CPU 摘要校验。固定摘要只证明该解释器算出了已知值。`ready_scope` 明示 `cpu_interpreter` 或 `cpu_interpreter_and_imports`。`ready=true` 仅指这项检查有通过记录且所查声明、映射和指纹仍相符。`project_compatibility=unverified`，没有执行项目入口、依赖闭包测试、模型加载或数据读取试验。

直接子进程等待上限 10 秒，stdout、stderr 分别限 4096 B，第 4097 B 触发终止。仅接受退出 0、精确单行响应和空 stderr。分别报告 `VALIDATION_TIMEOUT`、`VALIDATION_OUTPUT_LIMIT`、`VALIDATION_STDERR`、`INVALID_VALIDATION` 等，不回显原始输出。导入时主动退出归入 `IMPORT_FAILED`。必要时终止并等待直接子进程至多 2 秒，每条读线程另等 1 秒，未确认收尾即失败。没有进程树、内存或文件系统隔离保证。

导入可执行任意包代码。Python 审计钩子只限制常见写入、网络和子进程调用，不提供安全沙箱。只可批准已审查的可信程序。原生扩展、运行库搜索、激活脚本、.pth 和依赖环境变量的行为无法从元数据推知。未通过隔离导入时保留诊断，不激活、不继承登录环境补试。禁止借此运行 GPU 或实验。

| 等级 | 本地判据 |
|---|---|
| E0 | 已具名关联或已构建，尚无通过的 CPU 检查 |
| E1 | 外部环境在绑定的声明下完成获准的解释器检查及指定导入（如有） |
| E2 | 受管环境另具输入锁、来源、已装清单、全前缀文件摘要及实际运行时证据 |
| E3 | 另建同输入的新前缀，在新 build 记录的 validate 计划中加 `--compare` 指向第一份已验证结果。复核旧前缀无漂移，重新验证新前缀，比对解析、已装版本、解释器与导入入口摘要及验证结果。仅证明同机限定等价，目录内脚本和配置可因路径不同而逐字节不同 |
| E4 | 另需两个独立获准节点的实测与审查。本地无授予入口 |

受管复用须对 E2/E3 记录重新 `plan --action reuse --record ...`，再用 `env reuse` 和该次摘要批准。同次重新核对前缀并执行导入。只读 `ready` 和 `drift` 不重跑导入。`validated_at` 是历史测试时间，`observed_at` 是本次观测或原缓存时间。`evidence.runtime` 描述静态采集，可另查 `validation`。内容或身份漂移使当前就绪失效。外部指纹只覆盖批准读取的文件，不能发现所有间接依赖变化。不能从 YAML、锁文件或版本列表推断可重建性。

## 4 · 数据、模型与诊断

按需在声明末尾追加资源和映射。相同 ID 与 kind 在指定主机只允许一份映射。下例以 4 B 的 ASCII `test` 为合成清单内容，不含换行。

```toml
[[resources]]
kind = "dataset"
id = "images"
version = "v1"
sha256 = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"

[[mappings]]
kind = "dataset"
id = "images"
version = "v1"
host = "local"
root = "/approved/resources"
path = "images.manifest"
```

权重用 `kind = "model"`。仅读指定本机普通文件，单文件上限 64 MiB。大型资源可指向独立版本清单，此时证据只覆盖清单。不会搜索其他主机、下载、复制、改名、删除或改写资源。未映射、多重映射、版本差异、缺失、内容变更分别返回 `RESOURCE_UNMAPPED`、`RESOURCE_CONFLICT`、`RESOURCE_VERSION_MISMATCH`、`RESOURCE_MISSING`、`RESOURCE_CONTENT_CHANGED`。资源未齐不阻止独立建环境，但阻止验证和就绪。

`accelerator = "cuda"` 可另给 `[cuda]` 要求，按 driver_cuda、toolkit、cuda_runtime、torch、torch_cuda 分项记录能力上限、工具链、运行库与框架元数据。版本按来源原值精确对照，未知或差异分别记 CUDA_UNKNOWN、CUDA_MISMATCH。版本相符仍为 GPU_UNVERIFIED。CPU 检查不能证明 GPU 兼容。

JSON 输出沿用 schema_version=1。成功退出 0，声明无效 2，审批、就绪或绑定拒绝 3，执行或本机持久化失败 5，观测不完整 6。`error.code`、`reasons`、`drift` 和所涉字段供调用方判断。`binding` 同时覆盖声明、解析、指纹和资源。`--expect` 不符拒绝。实验执行仍为 `execution_authorized=false`。不要把就绪结果传给冻结的 P02/P03 apply。
