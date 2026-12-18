# P04 · Batch V 现场诊断与停止记录

**2026-12-18 UTC，物理基目录的其他用户写位触发拒绝。** 原 p10 账户核查 1/3，后两步未启动。没有有效目录链、环境识别、静态指纹或 E0。P04 未验收。

## 证据链

- 初始 `git status --short --branch --untracked-files=all` 仅 `## main...origin/main`。HEAD、origin/main 以及 `git ls-remote --exit-code origin refs/heads/main` 均为 `d98c4d16b882877cdc318b611eecec43121b6480`。首次沙箱查询因 Schannel 凭据上下文不可用而失败，随后在原控制端只读核实。
- 维护者认可 [Batch IV](batch-iv.md) 的链接识别、物理根确认和正确停止。离线复算两份封存清单的 9 和 10 项材料，核对原始链接与身份、物理基目录、逻辑前缀、原授权及首次拒绝。保留 [Batch II](batch-ii.md) 的未识别、[Batch III](batch-iii.md) 的链接定位以及 IV 的 `refused=physical`，不能倒推以前各次的实际模式位。
- [固定诊断、校验与回归](batch-v-review.md)提交 `897035864ad0280280c9e310e03ac9afe9224815`。三份请求先离线验证，单独建立私有清单。操作者一次确认当次权限、协作与组员不干预、存储配额、登录初始化、控制端、原覆盖网和主机身份，接受同 UID 和只读硬链接风险，并明确批准仅该目标的 `owner-or-site-ro` 策略。挂载范围不变，只允许物理第一段有或无变化。
- 传输前后复算清单，核对原库存、操作者、账户、端点、系统客户端与严格参数、凭据引用文件身份、固定密钥及完整信任文件、隔离状态、既有 external-overlay 路由和请求字节。未读取私钥内容。仅限系统 Python 隔离模式读元数据，无网络配置变更。

## 现场结果

| 观测 | 实测 |
|---|---|
| 时间 | 17:32:03.391–17:32:04.127 UTC，单调计时 735746800 ns |
| 请求 | 命令 22775 B（含源文 22739 B），stdin 544 B，应用层发出 23319 B |
| 返回 | 退出 2，stdout 199 B，stderr 0 B，输入发送及双流捕获完整，无超限或超时 |
| 经验证的拒绝 | `stage=physical`、`index=2`、`predicate=other_write`、`error=NONE`、`recheck=false`。响应规范单行，匹配请求摘要、时钟和拒绝模式 |
| 消耗 | 本批启动 1/3。另两份模板未使用，剩余授权为 0。没有远端 CPU、RSS 或实际挂载编号报告。文件上传与下载均 0 B |

[读程序](site_read.py)在登录、HOME、系统解释器、单一链接前置检查后，从根独立穿越物理路径。第 2 段是**物理基目录**，位于 envs 与所选环境名之前。该次已检查目录类型、路径描述符、挂载规则及有效搜索权限，随后 `policy` 的首个条件 `not mode & 0o002` 为假。`error=NONE` 表示该判据由模式位比较得出，没有关联的系统调用异常。`recheck=false` 表示在初次检查时拒绝。没有完成末尾复验。

这只能确认该位置当时设置了 POSIX 其他用户写位。组写位是 `0o020`，两者不可混同。此项拒绝先于属主策略分支，不证明实际属主、完整模式、ACL、是否有粘滞位、挂载是否只读、任何特定第三方有实际写权或已发生篡改。不得声称模式为 0777。未走到环境目录或 history，无法据此判断所选环境是否可用。即使允许某种只读站点属主，本次批准仍明确禁止其他用户写位。

## 停止与核账

接收后封存原始证据。只在本机禁用联网和子进程后，按原接收时间复验 11 项私有材料的清单摘要、批准、模板、实际输入、首步意图、命令绑定、时长、退出码、双流哈希与拒绝内容。无第二、第三步意图，无成功缓存或关联记录，无可继承的访问许可。

| P04 SSH | 已启动 / 批准上限 | 应用层发送 B | 接收 B |
|---|---:|---:|---:|
| II | 1 / 2 | 11704 | 155 |
| III | 1 / 3 | 8857 | 416 |
| IV 链接 | 1 / 1 | 3952 | 194 |
| IV 物理链 | 1 / 3 | 16309 | 23 |
| V | 1 / 3 | 23319 | 199 |
| 累计 | 5 | 64141 | 987 |

发送含命令和请求，不重复计算源文，未估算 SSH 协议开销。未重试、改选目录、联系其他节点、写环境、改权限或链接、运行环境解释器、加载环境包、使用 GPU 或执行清理。没有本批创建的远端对象。未独立审计登录系统的附带行为。

- R02、R03、R19、R21、R25 / Q26 有受限诊断及按精确策略拒绝的实测。已解决原有五类故障在输出中不可区分的问题。对登录、外部属主、挂载、元数据、解释器、硬链接、模块与漂移的其余覆盖见[离线矩阵](batch-v-review.md)。
- R11、R26 / Q24 的静态关联和第二次指纹比较在现场仍未验证。R12、R23 / Q15、Q23 没有新增真实项目或资源结果。生产接入前提未成立，默认拒绝链接，未改生产代码或调用托管 CI。保持冻结协议、既有验收及 P05 待定。

## 本机回归与分发隔离

Windows CPython 3.13.7 在本次诊断提交上执行下列命令。全套 pytest 520 通过、64 跳过、89 子用例通过，94.70 秒。另跑 [30 项 WSL 诊断回归和 3 项 Windows 双流检查](batch-v-review.md)，不计入产品套件。

```powershell
$dev = '.venv/p00q-dev/Scripts/python.exe'
& $dev -I -B -m pytest -q -o addopts= -p no:cacheprovider --tb=short
& $dev -I -B -m build --no-isolation --outdir .venv/p04-v-dist
& $dev -I -B -m pip --isolated --disable-pip-version-check install --no-index --no-deps --no-compile --target .venv/p04-v-installed .venv/p04-v-dist/labmoor-0.1.0.dev0-py3-none-any.whl
```

从 sdist 构建 wheel 并装入全新本机忽略目录。逐字节核实源码、sdist、wheel 和安装目录中的 48 个模块，核对 sdist 的测试和示例清单。证据工具及私有目录不在包中。安装版 `env target`、示例核验、合成 wheel 锁及两种 Runner 内存构包通过，示例为 `not_submitted`。重算 7 个冻结向量与身份、3 份历史脚本及 6 行历史计量均一致。

| 本次实物 | 字节 | SHA-256 |
|---|---:|---|
| sdist | 177254 | `0b407eab10c4bd9d03eeac775a21c1cdad568cc160af4f38a8c6c90cb1ee0696` |
| wheel | 119745 | `29c18d7e33a174ecf1ba7bdef40b416bc868c42c217f5e8408c1d2188b82bafa` |
| p02.1 / v1 | 34612 | `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad` |
| p03.1 / v2 | 57461 | `aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604` |

普通分发包记录本次实测摘要，不承诺跨构建字节一致。`git diff --exit-code be380e7ed35d5c9db0229fc46bf7cfe0f7fe1d8e -- src tests examples .github pyproject.toml MANIFEST.in` 无差异。沿用 [Batch I](batch-i.md) 对该生产版本的独立托管结果，没有将本次取证脚本计入那次验证。
