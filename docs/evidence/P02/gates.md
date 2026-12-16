# P02-Q 后续授权申请

当前无推送、托管调度、研究主机连接或远端写入许可。以下每一步都独立待批。保留 P01 的验收及限制，不启动 EasyTier 或其他组网。

## 托管矩阵

请求另行授权推送本次本地提交到 LukeBriton/LabMoor，并在远端 ref 完整 SHA 与本地交接 SHA 一致后单次手动调度现有 [ci.yml](../../../.github/workflows/ci.yml)。冻结目标用 `git rev-parse HEAD` 记录，核对运行 head_sha、四个检出 SHA 和工作流 blob。Windows、Ubuntu 各 Python 3.11、3.13，记录工具版本、pytest 通过和跳过明细、Ruff、mypy、清单与作业链接。Ubuntu 必须实际跑 Linux 进程用例，另记系统 /usr/bin/python3 版本。原工作流没有打包任务，保留本地包证据。未推送、调度或修改触发器。

## 实机目标与只读门槛

申请目标仅限 [P01 已登记的 p10](../P01/integration-qualification.md)，账户严格取该私有 inventory 中 id=p10 的原 user。仅限操作者已建立的 external-overlay 直达原 SSH 端点。逐项核对原地址、端口、账户、身份文件引用、已知主机公钥及完整信任文件摘要。不得改用回环转发、其他账户或 p9。真实账户名、IP、UID 与密钥引用不入库。本轮未读取私人库存，现场必须由本人确认其仍匹配。若无匹配记录则停止。

1. 先请管理员或有权操作者书面确认该非 root 账户获准运行脱离登录的普通 CPU 单进程、当地资源与退出清理政策、个人 UID 和额度。共享 UID、必须走调度器或策略不明即停。没有系统改动。
2. 单独申请 **1 次** 严格验钥只读 SSH，预先审核固定探针，不运行项目代码。确认 Linux、可信 shell、系统 Python ≥3.11 和真实路径、UID 与 HOME、procfs 的 boot、启动计数与父子关系、会话和选择器支持、时间、私有本地盘、目录归属、原子替换与 fsync 条件、配额及现有测试文件摘要。预检不能创建目录或试写。未知项先由管理员核实。把路径变量展开为无链接的规范绝对路径，核对工具、入口摘要和权限后出具私有明细再批下一步。
3. 固定根为该账户的 `$HOME/.labmoor-runner-v1`，私有 0700，文件 0600，预留上限 2 MiB，至多三个 Attempt。根已存在、文件系统语义不明、无法隔离或配额不足均暂停。请求另批 **1 次** 仅 Runner 安装，传 [installation()](../../../src/labmoor/execution/bundle.py) 生成的固定命令及同一份 stdin，仍须复用隔离 SSH 和独立审批。p02.1 共 34612 字节，SHA-256 为 `8380607b71680ca31bb9e78b7923054c2336dfec85f1ec49ad789fc0e7103bad`。包含固定启动入口、包初始化、private、codec、evidence、runtime 和 supervisor。随后单独批准 **1 次** runner inspect，核对响应版本、摘要、boot 和 UID。禁止自动重装。

## 已有 CPU 测试程序和资源

申请限定解释器为 /usr/bin/python3.12 的真实 ELF 文件，其散列需从只读门槛取得。程序须已由操作者提供并核准，位置为该账户 `$HOME/labmoor-qualification/smoke.py`，cwd 为其父目录。以下 UTF-8、LF、末行有换行，SHA-256 为 `fd655600a8de56840df9aeb69ee7bcab2ae9b33a88bbe6c26f9935392a8dc062`。

```python
import sys, time
print("started", sys.argv[1], flush=True)
time.sleep(45)
print("finished", sys.argv[1], file=sys.stderr, flush=True)
```

若文件或解释器不符，先停下另行确认，不在本申请中上传或创建脚本。每次 argv 为 `["/usr/bin/python3.12","-I","-S","-B","-u","<已核准的绝对入口>",例次]`，例次依次为字符串 disconnect、lost-ack、cancel。声明 env 仅 OMP_NUM_THREADS="1"，固定环境见[操作契约](../../16-existing-run.md)。每次 90 秒上限，TERM 后 3 秒允许升级 KILL，stdout、stderr 各 4096 字节。无 GPU、环境激活、依赖下载、数据集、模型、sudo 或其他写入。每次批准单独的五分钟计划，串行执行。

| 另批步骤 | 动作、最大 SSH 尝试数和验证 |
|---|---|
| 断开与重启 | 1 次 submit。apply 完成后关闭发起进程及其 SSH，核对本机无复用连接。用新终端离线 status 后 reconcile 一次，确认原 Attempt 仍 RUNNING。关闭控制器至 45 秒后，再开进程 reconcile，读取两流并比对 started disconnect 和 finished disconnect、单次启动、退出 0。5 个网络动作至多 10 次 SSH |
| 确认丢失 | 另批 1 次 submit。仅在本机一次性测试适配器中丢弃已收到的 submit 答复，抛出 SSH_TIMEOUT，记录注入事实，不杀远端、不重投。新控制器对同一计划重复 apply 应只读旧 Run。两次 reconcile 和读取两流，核对单套回执和序号、例次及退出。至多 10 次 SSH。此法只模拟确认丢失 |
| 独立取消 | 另批 1 次 submit。reconcile 验证正在运行后再独立批准 cancel。再次 reconcile 并检查事件与两流。只允许该 Attempt 监督者核验直接子进程，核对已发送信号和 wait 结果。自然退出或身份不明不算取消通过。6 个网络动作至多 12 次 SSH |
| 收尾 | 先审批只读残留和终态核验 1 次，再凭精确清单另批清理与核对 1 次。仅限本次独占创建、身份未变且已确认终止的运行记录、输出、包及空根。已有测试文件、其他版本、账户配置和外部路径保持不变。没有通用清理 CLI |

合计最多 3 次提交、1 次取消、37 次 SSH 尝试，单次连接限 5 秒、客户端总等待 20 秒，不加试。每项批准可以拒绝或缩减。授权超时、身份变化、路径或网络变化、磁盘异常、额外进程、输出异常和退出证据缺失时立即停止变更。仅在批准预算内校对原 Attempt，否则保留现场并申请单独只读核查。禁止重启共享主机和清理不明对象。保存脱敏 UTC 时间线、版本、提交与包摘要、审批范围、回执事件摘要、输出核对、失败及残留。没有这些证据不得冻结协议。
