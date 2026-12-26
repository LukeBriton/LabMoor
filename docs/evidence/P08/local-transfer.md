# S5 · 检查点中断、续传与来源变化

2026-12-26 UTC，候选开发树 `0d87010` 加本检查工具。覆盖 P05
[分段取回](../../adr/0026-selected-object-transfer.md) 和
[生成端声明](../../adr/0034-checkpoint-source-digest.md) 的本机路径。
使用原研究台账和 Workbench 服务接口，未接入研究服务器、生产库存、生产控制根或真实数据。

## 范围与运行

非 root WSL Ubuntu 24.04，Python 3.12.3，系统 OpenSSH 9.6p1 客户端。
测试环境已有 pytest 9.2.0、独立 Paramiko 5.1.0。Paramiko 仅供测试。
在受信的 Linux 开发环境中准备好这两个开发依赖，保留至少 1 GiB 临时空间。
从仓库根运行，`TEST_PACKAGES` 和 `SSH_PACKAGES` 指向隔离依赖目录。

```sh
export PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
export PYTHONPATH="src:tests:$SSH_PACKAGES:$TEST_PACKAGES"
python3.12 -B tools/check-local-transfer.py
python3.12 -B -m pytest -q -p no:cacheprovider --tb=no \
  tests/test_research_download_linux.py tests/test_research_object_wire.py \
  tests/test_research_download.py tests/test_research_checkpoint_claim.py
```

- 工具退出 0。相邻回归 52 passed，32.12 秒，退出 0。Windows 上单独运行
  `ruff check tools/check-local-transfer.py` 通过。
- 仅在私有临时目录用本地管道准备、提交、查收一项合成 CPU 任务和指标。
  使用测试容量和既有 `local_boot` 夹具，仅为本次 WSL 测试放行其文件系统类型。
  五个新客户端进程复用相同的夹具引导器摘要，保持部署身份检查。
  原 research-3.4 Runner SHA-256 为
  `405fe7cd8fe79c846361fc0926c6fd5393b44a0c73846ed5dfdebf0defa986fc`。
- 七次 `object-1` 读取通过系统 OpenSSH 客户端到临时 Paramiko 服务端。
  唯一监听地址为 `127.0.0.1`，使用新生成的临时身份和固定主机公钥，严格验钥，
  禁用用户配置、代理和转发。服务端核对唯一命令及逐字段构造的本次请求，
  只启动预先计算的本机只读程序。未安装或改动 SSH 服务。

## 实测断言

同一 Run 生成三个各 33,619,969 字节的合成检查点和一份已核验的指标声明。
每个检查点先完整传输 33,554,432 字节。后续结果如下。

| 事件 | 服务和台账结果 |
|---|---|
| 第二段仅返回 4,096 字节正文，SSH 正常退出 | `OBJECT_LENGTH`。未发布，游标保留首段，旧票据失效 |
| 新进程重新审批，仅请求余下 65,537 字节，暂扣最后一字节 | 独立只读连接看到同一请求在途，仍无成品。补齐后 `VERIFIED`，原件、副本、同一 Attempt 的声明摘要一致 |
| 第二个对象在首段后主动暂停，同一文件原地改写一字节，大小和 inode 不变 | 新进程重新审批，原读取程序返回 `SOURCE_CHANGED`。客户端记 `OBJECT_SOURCE_CHANGED`，未发布、未混用来源 |
| 第三个对象的第二段发出 4,096 字节正文后关闭 SSH 通道，不返回退出状态 | OpenSSH 退出 255，保留首段并隔离该身份。再预览时返回 `IDENTITY_UNVERIFIED`，未重连 |

七份传输记录的输入、输出和错误流字节或摘要均核对，六次退出 0、一次退出 255。
五次独立下载审批，所有许可均已撤销，只提交一次，离线审计通过。
一个完整副本、两个部分副本，累计已核验 100,728,833 字节。
本次未模拟磁盘写满、真实跨机故障、站点恢复或共享存储，未验证系统 sshd 或 GPU。
