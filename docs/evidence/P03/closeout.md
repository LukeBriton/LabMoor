# P03 · 第 32 次 SSH 与最终清理结果

**2026-12-18 UTC，清理通过。** 同一连接确认批准的 24 个文件、9 个空目录全部移除，33 次父目录同步成功，33 个名称均缺位。P03 已用 **32/32** 次 SSH，无重试或追加授权。原控制端保留两批结果及两代台账。[限定验收矩阵](acceptance.md)待维护者裁决。

## 从实测清单到执行

[第 31 次只读核查](inspection.md)取得实测身份、目录成员、24 份原始文件摘要和四个历史进程身份的缺位判断。操作者随后单独确认站点许可、协作与单写者条件仍成立，全部 33 项由本次试验独占、无人接用，接受同 UID 竞态和中断留残风险。明确批准下列清单及命令，仅限原 p10 最后一次连接。

| 派发前逐字节复核的材料 | 字节 | SHA-256 |
|---|---:|---|
| 私有 review.json | 4697 | `f0bf78f2a7703c242e8694741e087d2c339375d8af31338628134351f2da7bcc` |
| 完整命令 | 21573 | `02a480d0a12747655f212c6fed318c1f6bcc7947c760e3fd1e391ff5692edc11` |
| stdin，含 LF | 7904 | `2f2b763e910c70aa60548e57d0c90a1af659a202c7f169443fb2f6b42c9ffeab` |

执行版本为 `455465068e9fbd43c9a1f9e5179a40a4527c7189`。[方案与故障回归](cleanup.md)给出两份源码、组装方法和固定次序。原 Windows 控制端从原始请求、响应、A/B 记录和路径映射重建输入，复查归档、私有库存、现场账户、两类隔离标记、凭据引用与文件身份、完整信任文件和固定公钥、系统 SSH 及既有 external-overlay 路由。

仅调用一次 `transport.bounded([*transport.client_args(host), command], packet, timeout=20, request_limit=7904)`。沿用[严格策略](q7.md)，shell=False、ConnectionAttempts=1、连接 5 秒。按 SSH 进程实际启动计费。核对调用参数及送入的原始字节，发送后关闭 stdin。分别观测 stdout、stderr、越界状态及真实退出码。

| 检查 | 结果 |
|---|---|
| 控制端 UTC | 14:55:55.113–14:55:55.934，单调计时 820.6764 ms，含本机分派记录开销 |
| 传输 | 1 次启动，退出 0，stdout 1558 B，stderr 0 B。上限 65536/8192 B，无超时或溢出 |
| 帧 | 唯一规范 ASCII JSON 行，含末尾 LF，低于 8192 B。严格重编码一致，`ok=true`、`stage=complete` |
| 删除依据 | `verified` 与第 31 次原始 stdout 含 LF 的 SHA-256 一致。清单、已归档的原始响应及现场复算三方吻合 |
| 结果 | `removed` 和 `synced` 各 33 项，顺序逐项等于批准清单，无重项。`observed` 键集合完全相同，33 项全为 `absent` |

首次删除前，[清理程序](cleanup.py)在同一连接中调用原[只读逻辑](residual.py)，要求结果与第 31 次规范报告相同。目录链接向量固定为 `[6,3,3,2,2]`。另以不跟随链接的目录描述符重开各项，复核完整成员、属主、类型、设备与 inode、权限、链接、时间、大小、全部 24 份摘要及两份回执中的四个进程身份。四项仍均缺位。

先逐名 unlink A、B 各 11 个文件，再移除共享源码与 p03.1 归档。随后仅对空目录逐名 rmdir，先 B 再 A，固定根最后。每步核对余项及已移除项、观察该名称缺位并同步父目录。最后用保留的描述符复核全部名称和 HOME，复算账户与解释器绑定。未使用递归、通配符、进程信号或后续探测。结论限于核对时刻的指定名称，无法排除同 UID 在检查与操作间竞争或日后再创建。

## 32 次连接对账

| 实际启动序号 | 操作与分解 | 次数 | stdin B | stdout B |
|---|---|---:|---:|---:|
| 1 | [预检](q5.md) | 1 | 0 | 781 |
| 2 | [排他安装](q6.md) | 1 | 57525 | 309 |
| 3–11 | [检查](q7.md) 1，[A](field-a.md) apply 3、reconcile 2、sync 3 | 9 | 5481 | 6767 |
| 12–30 | [A 恢复](field-recovery.md) reconcile 2、sync 3、artifacts 3。[B](field-b.md) apply 3、reconcile 2、sync 3、artifacts 3 | 19 | 8467 | 23037 |
| 31 | [只读清点](inspection.md) | 1 | 883 | 4915 |
| 32 | 限定清理与同次确认 | 1 | 7904 | 1558 |
| 合计 | 28 次 v2 RPC，4 次独立操作 | **32** | **80260** | **37367** |

32 次 SSH 均退出 0，stderr 合计 0 B，无越界。字节数只含应用管道，不含命令行、SSH 协议或本地交互。作业 stderr 每次 9 B，已作为日志内容计入 RPC 响应。两次作业结果分别按回执与取回内容判断。

## 原件保全与离线复核

- 原始双流、传输状态、绑定、清单和评估留在原控制端私有目录。最终汇总 `closeout.json` 独占写入、同步、回读，SHA-256 为 `1d8777e999a13fa4bbcbb288c900f963c91c567c8ddd2218fd5c7fa002d5d3ce`。该摘要绑定两批交接、清点与清理记录、台账及累计数。
- 禁用子进程与网络的离线复核重新比对两批原始帧、回执、日志、产物、原项目与备份，按清单重新演算移除顺序，确认父目录移除前无剩余子项。原 P02 库存和历史台账摘要、P03 试验台账摘要均未变。两份 SQLite 只读 `PRAGMA integrity_check` 均返回 `ok`。本次未重跑托管 CI、A/B 或增加 SSH。
- [本机清理回归](cleanup.md)最终 8 项通过。记录保留初次 fsync 注入揭示的观察顺序问题和修正。现场无故障注入。父目录同步成功仅描述系统调用结果，不保证掉电后持久性。

## 本轮提交与检查

收尾起点为 `c2422df31be561aee696135478c1ca6800358da8`，当时工作树干净，本地及实际远端 main 一致。以下路径中未带目录的证据文件位于 `docs/evidence/P03/`。三次本地提交均更新 `FILES.md`、`docs/status.md`、P03 证据索引和资格计划。

1. `3e033c253b35490ee5fd15c4f9747d09e7abb32f` 新增 inspection.md。
2. `455465068e9fbd43c9a1f9e5179a40a4527c7189` 新增 cleanup.md、cleanup.py、cleanup_check.py。
3. 最终记录新增 closeout.md、acceptance.md 和 protocol-v2.md，更新仓库 `README.md`、`docs/05-roadmap.md` 与 `docs/06-qualification.md` 的现场进度。精确提交身份及工作树状态见交接记录。

```powershell
git diff --exit-code 851b08eae546a8da73e5df45053b2e14453847f2 HEAD -- src tests .github pyproject.toml MANIFEST.in docs/adr docs/03-protocol.md docs/17-snapshot-run.md docs/evidence/P02 docs/evidence/P03/preflight.py docs/evidence/P03/first_install.py
git diff --exit-code c2422df31be561aee696135478c1ca6800358da8 HEAD -- docs/evidence/P03/residual.py docs/evidence/P03/residual_check.py
git diff --check
git diff --cached --check
git show --format= --check HEAD
git log -3 --format='%H %P %s%n%(trailers:key=Assisted-by)'
git status --short --branch --untracked-files=all
```

上述范围比较和空白检查通过。[文档检查段](../P01/gb-verification.md)通过，文件清单 203 项、31 条需求、32 个资格用例及 21 个固定上游版本。另核对链接、代码围栏、行尾、JSON、TOML、Python 语法、公开材料脱敏与[候选向量](protocol-v2.md)。未推送。
