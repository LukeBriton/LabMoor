# P03 · 协议 v2 限定冻结提案

**待维护者批准，当前未冻结。** 建议以 [Q4](q4.md) 检出的 `851b08eae546a8da73e5df45053b2e14453847f2` 为参照，冻结 p03.1 单节点快照工作流的线格式和下列语义。[ADR-0013 的处置建议与适用边界](acceptance.md)单独裁决。本提案不改变[协议 v1](../../03-protocol.md)、[操作手册](../../17-snapshot-run.md)、CLI 外层版本、数据库结构或部署权限。

## 版本与帧

| 固定项 | 字节 | SHA-256 |
|---|---:|---|
| p03.1 zipapp | 57461 | `aa97ea674d6d898e044fb789c057af5ea2e72a1e680a3b431fdf416abfc82604` |
| [RPC 固定命令](../../../src/labmoor/execution/bundle.py) | 781 | `d8ab0502b87a916ac9ee572223529a7a6de035b3cd995e63e05c2e6314a12538` |

- 快照显式选择 p03.1、`protocol_version=2`、`schema_version=1`。既有入口保持 p02.1 和 v1，禁止自动降级、混用或改写旧向量。独立预检、安装、清点和清理均在 RPC 之外。
- [规范编码](../../../src/labmoor/private.py)为排序键、紧凑分隔符、ASCII 转义的 JSON，拒绝非有限数和重复键。线帧为规范对象加一个 LF，每方向至多 65536 B。接收端重编码逐字节比对。摘要对象不附 LF。摘要为 SHA-256 小写十六进制。
- [请求](../../../src/labmoor/snapshot/wire.py)仅含上述两个整数版本、`request_id`、`operation`、`payload`。请求 ID 生成用 UUIDv4，解析要求小写规范形式且非零。响应另含 `error`，须匹配请求 ID 与操作。成功为 null，错误为已知码和空对象载荷。不接受无法关联的帧作为结果。
- [严格 SSH](q7.md)每连接一问一答，连接 5 秒、客户端进程 20 秒、stderr 上限 8192 B。现场对每次 SSH 额外留证退出码与空 stderr。传输异常、身份变化或提交不确定时保留原 Attempt，不能由断线推断作业失败或补投。

## 操作与证明

下表中提交引用为 `run_id`、`attempt_id`、`submission_digest` 三项。完整提交、事件及已有字段遵循 [v1 内层校验](../../../src/labmoor/execution/codec.py)。[分派](../../../src/labmoor/snapshot/worker.py)和[台账](../../../src/labmoor/execution/ledger.py)区分接收、启动、输入证明和执行终态。

| 操作 | 请求载荷 | 成功响应及约束 |
|---|---|---|
| hello | 空对象 | version、runner、uid、boot。核对版本、归档和账户。同一次操作后续响应须与握手 boot 一致 |
| put | submission、descriptor、block | 提交引用、snapshot、boot、end、ready。每块确认下一偏移，完整重验并准备工作副本后才 ready |
| submit | 完整提交 | 首次提交前验证已就绪上下文和工作区。返回下述状态。重复 Attempt 须与原提交一致 |
| receipt、status、events、reconcile、cancel | 提交引用 | events、boot、live、cancel_pending、verified。取消请求不能代替退出事实 |
| logs | 提交引用加 stream、offset、limit | 以上状态加 log，含 stream、offset、base64。单次最多 16384 B |
| pull | reference、kind、name、offset。artifact 另含 ceiling | 回显请求，加 boot、generation、size、prefix、sha256、block。log 只认 stdout 或 stderr。artifact 要求 exited 和精确名单 |

[两批实机](field-matrix.md)的 28 个 RPC 包含 hello 11 次、put 2 次、submit 2 次、reconcile 3 次、pull 10 次。现场的离线状态与事件读取不计作远端调用。其他继承操作列出兼容语义，未在这两批单独调用。P02 的取消证据不扩展到 P03 现场。

- [清单](../../../src/labmoor/snapshot/policy.py)为 version=1、bytes、files。按路径排序，各项含 path、bytes、sha256。最多 64 项，单项 262144 B，总量 1–1048576 B。清单规范编码至多 16384 B。snapshot 为 `["labmoor",1,"source-v1",manifest]` 的规范编码摘要。按清单依次拼接原始字节。
- descriptor 含 entry、manifest、snapshot、artifacts。`["labmoor",1,"launch-v2",[run_id,attempt_id,runner,descriptor]]` 的规范编码摘要进入启动文件。其文件摘要经内层 spec 绑定到提交。[计划](../../../src/labmoor/snapshot/planning.py)另绑定来源、目标、预算和审批。单独的内层 input_digest 不足以证明整份项目。
- block 含 offset、length、sha256、base64。块从指定偏移取至多 16384 B，长度须等于剩余长度与块上限的较小值，规范 Base64 和原始摘要均应一致。put 按块对齐顺序追加。全量核验后按内容同盘发布，复用前重验。每个 Attempt 从共享输入生成独立的可写副本。
- verified 可暂缺值。存在时含提交引用、snapshot、entry、input_digest、cwd、at、executable_sha256 和 work、out、stdout、stderr 身份摘要。证明文件上限 8192 B。启动项目之前验证输入。已取得的证明须稳定，SUCCEEDED 须有证明。
- [持久回收](../../../src/labmoor/snapshot/results.py)核对引用、世代、原始偏移及前缀。prefix 覆盖本块末尾之前的全部字节，sha256 覆盖本次观察的完整内容。先同步并反读数据再提交游标。仅终态双流完整且无截断和写入错误才标日志齐全。产物策略为 paths、count、file_bytes、total_bytes，最多 8 项、单项 262144 B、合计 1048576 B。末尾独立复查后逐文件发布。取回失败不改写执行结论。
- v2 错误集合为 v1 的 `ERRORS` 加 `GAP`、`ARTIFACT_LIMIT`、`UNSAFE_PATH`、`FILE_LIMIT`、`TRUNCATED`、`ARTIFACT_DENIED`、`SENSITIVE_CONTENT`、`ARTIFACT_CHANGED`。未知码拒绝。字段、编码、摘要域、限额或事件语义有不兼容变化时，建议另立版本并重新取得资格。

## 可复算的合成向量

在仓库根目录用 Windows Python 3.13.7 的 `-I -B` 模式运行下段，仅加载本地模块、内存构包和解析合成数据。四个向量及两代归档和固定命令均已复算。错误响应按预期返回 GAP，缺 LF 和 v1 版本分别被拒绝。完整输入与兼容性用例另见[快照测试](../../../tests/test_snapshot.py)、[安装向量](../../../tests/test_snapshot_install.py)及[帧预算](../../../tests/test_snapshot_budget.py)。

| 输入 | 字节 | SHA-256 |
|---|---:|---|
| hello 请求含 LF | 127 | `79d0fc584daae88c9f1ac6d1a3e4bd843ce8242d9e67bdbdb8af02f881172464` |
| pull 请求含 LF | 366 | `2d9b33f73dab3c2770d767e7475ac455863524c7cc8a2f125e0fef0c330d8c28` |
| pull 错误响应含 LF | 140 | `77b87cc2ce769c1ddaf5d9c2194063e4a0db7905666fba821758b25230d1f43b` |
| block 规范对象无 LF | 115 | `b1e61ad02686691dd441c7a90c04e428f9570ff0389b351b4ff46a05f9938a9f` |

```python
import sys
from hashlib import sha256
sys.path.insert(0, 'src')
from labmoor.execution import bundle
from labmoor.private import encode, Problem
from labmoor.snapshot import wire, results
def show(name, raw):
    print(name, len(raw), sha256(raw).hexdigest())
key = '00000000-0000-4000-8000-000000000001'
sub = dict(run_id=key[:-1]+'2', attempt_id=key[:-1]+'3', submission_digest='a'*64)
request = results.request(sub, 'log', 'stdout', 0)
block = wire.block(0, b'abc')
hello = wire.frame(key, 'hello', {})
pull = wire.frame(key, 'pull', request)
error = wire.frame(key, 'pull', {}, reply=True, error='GAP')
assert wire.parse(hello)['operation'] == 'hello'
assert wire.parse(pull)['payload'] == request
assert wire.unpack_block(block, 0, 3) == b'abc'
for raw, match, reason in [(error, (key,'pull'), 'GAP'),
                           (hello[:-1], None, 'INVALID_MESSAGE'),
                           (hello.replace(b'version":2', b'version":1'), None, 'INCOMPATIBLE')]:
    try:
        wire.parse(raw, match)
    except Problem as exc:
        assert exc.code == reason
    else:
        raise AssertionError
for label, raw in [('hello',hello), ('pull',pull), ('error',error), ('block',encode(block))]:
    show(label,raw)
v2 = bundle.archive(snapshot=True)
show('p02.1', bundle.archive())
show('p03.1', v2)
show('rpc', bundle.command(sha256(v2).hexdigest()).encode())
```
