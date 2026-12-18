# P03 · 第 32 次 SSH 的限定清理方案

**本记录固定执行前的材料和判据。** [第 31 次现场清点](inspection.md)实测 33 项。原操作者单独确认站点许可、协作窗口、原控制端唯一写入等条件仍有效，33 项均为试验独占且无人接用。已明确批准下列私有清单与完整命令，仅限原 p10 最后一次 SSH。接受同 UID 竞争及中断留残风险。无重试、补救或其他删除权限。此页本身不证明已删除。

## 固定材料

本机以 `3e033c253b35490ee5fd15c4f9747d09e7abb32f` 的清点证据为基线。原控制端私有目录中独占新建、同步并回读完整命令、输入和清单。实际路径、账户、文件身份、进程身份和原始双流只留私有盘。

| 材料 | 字节 | SHA-256 |
|---|---:|---|
| [只读复核源码](residual.py) | 12064 | `0127e13b9657cfcb0fd72f94dd96ba657c5811b9ba30c56bcc26a611631dd517` |
| [限定清理源码](cleanup.py) | 9012 | `94a2c949bc49ab9cfb97691d624d78f8aba79f608c671cd6fad116d294df024e` |
| [本机回归检查](cleanup_check.py)，不上传 | 7276 | `e4d3138bc9ab6f210d80dd659b85006f3368ccf3270ef2d29d0270a09e922daf` |
| 完整远端命令 | 21573 | `02a480d0a12747655f212c6fed318c1f6bcc7947c760e3fd1e391ff5692edc11` |
| 规范 stdin 含一个 LF | 7904 | `2f2b763e910c70aa60548e57d0c90a1af659a202c7f169443fb2f6b42c9ffeab` |
| 私有 review.json | 4697 | `f0bf78f2a7703c242e8694741e087d2c339375d8af31338628134351f2da7bcc` |

用 `cleanup.command(probe_bytes, helper_bytes, input_sha256)` 在控制端组装。原只读源码置于独立命名空间，接清理原文和固定入口，完整内容经 shlex.quote 包裹，前缀 `exec /usr/bin/python3 -I -S -B -c `。离线核对拆词、两份原文、语法树中的输入摘要和 Windows 参数长度。输入为键排序、ASCII 转义、紧凑 JSON 单行，三个字段如下。

- paths 为从原两个 Attempt 与固定名称导出的 33 个标签到相对路径的映射。必须逐项等于只读审批清单，并与实测对象集合一一对应。实际系统调用只从固定布局取单段名称。
- report 为第 31 次的原始规范成功响应，包含 33 份对象身份、24 个文件摘要、进程判断和尺寸总量。request 为第 31 次原始规范请求，目录链接数固定 `[6,3,3,2,2]`。分别去掉末尾 LF 后嵌入。另从原始字节重组对照。
- 私有清单绑定上述材料、第 31 次六份证据、两批汇总、独立试验台账、原操作者、端点及信任绑定、完整 SSH 参数摘要、精确路径和有序操作。命令在解析前验证全部 stdin 摘要，拒绝其他输入。

## 只允许这一顺序

1. 沿用[严格客户端策略](q7.md)。单次启动计费，连接 5 秒、进程 20 秒，stdout/stderr 上限 65536/8192 B。原账户与节点本地存储、非交互登录初始化、库存和隔离标记、凭据文件标识、完整信任及固定公钥、原覆盖网直达路由、两代归档和原台账均须在派发前复核。
2. 独立运行原只读核查逻辑并要求规范响应逐字节相同，四个进程身份仍须全部缺位。再从 HOME 开始用不跟随链接的描述符逐个重开。完整核对成员、类型、设备、inode、属主、权限、链接数、尺寸、ctime、mtime 与全部文件摘要。再次从两份已验回执核对进程。任何差异均在首次删除前停止。
3. 先 A 后 B。各自在 work 中移除 helper.py、main.py、message.txt 和 out/report.txt，再移除 job 的 incoming、launch.py、context.json，及对应 Attempt 的 stdout、stderr、verified.json、receipt.json。最后移除固定快照的共享 source 和已核验的 p03.1 归档，共 24 个文件。
4. 仅对空目录调用 rmdir。按 B、A 顺序分别移除 Attempt、out、work、job，最后移除固定 Runner 根，共 9 个目录。无通配符、递归删除、目录树清空或 HOME 删除。
5. 每步复验已移除项缺位、余项身份和完整成员集合。文件还须重算摘要。逐项按父目录描述符操作，核对缺位和父目录更新，分别记录删除及父目录 fsync 结果。保留描述符到最终复核，在同一连接内重验 HOME、账户和解释器，核对每个原名称均缺位。
6. 只接受退出 0、空 stderr、规范 ASCII JSON 含 LF 至多 8192 B、ok=true、stage=complete、verified 与第 31 次原始响应摘要一致、removed 和 synced 均精确等于 33 项固定顺序、observed 恰为相同集合且全部 absent。失败或歧义只留证，不补连、不修复。协作账户下仍无法消除最终核验与系统调用之间的竞争。

## 离线回归

本机 WSL Ubuntu 24.04，普通用户，隔离临时 HOME。仅使用[合成夹具](residual_check.py)和惰性归档，未连接研究节点或使用真实删除输入。WSL 目录链接计数沿用本地夹具，未改变实测现场向量。

```powershell
wsl.exe --distribution Ubuntu-24.04 --exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 /usr/bin/python3 -I -S -B docs/evidence/P03/cleanup_check.py -v
& '.venv/p00q-dev/Scripts/python.exe' -I -B -m ruff check docs/evidence/P03/cleanup.py docs/evidence/P03/cleanup_check.py
& '.venv/p00q-dev/Scripts/python.exe' -I -B -m ruff format --check docs/evidence/P03/cleanup.py docs/evidence/P03/cleanup_check.py
```

最初的首次 fsync 故障注入正确停止，但旧的父目录时间戳使已移除名称的观察结果成为未确认。修正为在同步前核对缺位和父目录更新，删除成功与同步成功分别记录。新增中途出现额外文件的检查。最终 **8 个方法全部通过，2.630 秒**，两文件 Ruff 检查及格式通过。

- 完整清理只移除夹具的 33 项，保留无关文件。
- 13 个前置拒绝场景覆盖同内容换 inode、额外项、缺项、硬链接、软链接、内容改变、模式变化、摘要差异、身份差异、路径逃逸、范围缺失、输入变更和真实活跃的本机测试父进程。另测第二次进程检查才发现活动及操作中新增文件。
- 注入第 4 次 unlink、第 2 次 rmdir、首次和末次 fsync 失败，分别核对已删除数 3、25、1、33 和已同步数 3、25、0、32。四种结果均拒绝成功，未多做删除。

本次工具提交仅含本页、cleanup.py、cleanup_check.py、FILES.md、P03 证据索引、资格计划及项目台账。执行结果另记。
