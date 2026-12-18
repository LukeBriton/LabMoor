# 执行计划与授权

[P05-A 本地实现](19-local-queue.md)覆盖缓存和合成输入、确定性选择、批准与冻结、手工预留和本地复核。原始计划样例为远期设计，实际 JSON 和计量见操作手册。派发、真实设备租约与跨主机恢复仍须单独审查。

P00 提案 · R04、R07、R13、R14、R23、R24、R30。[P02 CLI](16-existing-run.md) 仅实现已有入口的 plan 和 apply。下方多节点示例保留为远期设计。计划描述允许尝试的动作，不预留 GPU。

```mermaid
flowchart TD
    A["Declare · 声明实验、资源与环境"] --> B["Inspect · 读取获准的观测"]
    B --> C["Plan · 列出候选、成本、变更、风险"]
    C --> D["Approve / Apply · 确认、核对并冻结输入"]
    D --> E["Execute · 重检、部署、独立执行"]
    E --> F["Reconcile · 校对回执、回收结果"]
    D -->|输入变化或过期| C
    E -->|提交前资源不足| W["等待并重检"]
    W -->|授权有效且条件满足| E
    F -->|结果不明| U["仅在原节点校对"]
    style C fill:#183d36,color:#fff,stroke:#21957d
```

## 计划样例

下例为脱敏的展示投影。短 ID 和摘要仅为示意，协议使用完整 UUID 和带算法的摘要。资源观测、估计值与截止时间均为虚构值。

```json
{
  "format": "plan-draft",
  "plan_id": "p27",
  "created_at": "2026-12-15T01:00:00Z",
  "expires_at": "2026-12-15T01:05:00Z",
  "manifest_digest": "m1",
  "source": {"mode": "working-tree", "expected_digest": "s1", "cwd": "."},
  "argv": ["python", "train.py"],
  "environment": {"requirements": "e1", "action": "reuse", "expected_fingerprint": "f1"},
  "inputs": [{"kind": "dataset", "id": "images", "version": "v2"}],
  "requires": {"gpu_count": 1, "min_free_vram_mib": 22528, "cpu_cores": 4, "ram_mib": 8192, "disk_bytes": 5000000000},
  "observed_at": "2026-12-15T00:59:58Z",
  "candidates": [
    {"host": "gpu-a", "state": "WAIT", "reason": "VRAM_LOW", "free_mib": 8192},
    {"host": "gpu-b", "state": "READY", "reason": "ENV_AND_DATA_LOCAL", "free_mib": 30720},
    {"host": "gpu-c", "state": "BLOCKED", "reason": "DATA_MISSING", "free_mib": 40960}
  ],
  "selected_host": "gpu-b",
  "transfer": {"send": ["source"], "pull": ["logs/**", "metrics/**"], "remote_only": ["checkpoints/**"]},
  "estimate": {"upload_bytes": 2880000, "download_bytes": null, "staging_bytes": 5760000},
  "limits": {"pull_bytes": 50000000, "max_attempts": 1},
  "approvals": ["stage", "start", "pull"],
  "recheck": ["authority", "source", "ssh_identity", "env", "input_versions", "gpu", "disk", "quota"]
}
```

实际记录还需每项观测的来源、时间、有效期、设备 UUID、满足或排除各硬约束的证据及策略版本。未知成本显示未知并要求上限。缺关键证据的候选不得 READY。预览可完全离线使用缓存，明确标记 STALE，刷新需要另行授权的只读探测。不得在预览时启动环境、下载、上传、创建远端目录或执行项目脚本。

## 从声明到回执

| 时点 | 记录和决策 | 变化如何处理 |
|---|---|---|
| 声明 | 规范化清单和 argv，区分逻辑资源、环境约束与具体路径 | 仅标识意图 |
| 观测 | 采样结果与失败原因单独保存 | 过期观测保留时间，不能据此派发 |
| 计划 | 先过滤权限、兼容性、数据版本、容量和配额，再按复用环境、传输量、等待成本排序，平局按 host_id | 列出拒绝理由与可重试性。无候选时不启动 |
| 批准 | 版本化规范编码后对不可变计划主体取摘要，排除摘要自身、签批和后续观测。批准记录绑定摘要、动作、主体、主机、预算、有效期及控制权代次 | Codex 只能建议改动。计划编辑生成新版本，旧批准失效 |
| 冻结 | 确认时重读选中内容，边写本地暂存边计算摘要，比对预览后原子发布，记录 Run 和已消费批准，再入队 | 文件变化、缺失或空间不足则拒绝。重复 apply 返回原 Run 或未决记录。排队后编辑不改变已冻结内容 |
| 派发 | 复核有效期、主机身份、策略、资源与数据。部署核验通过后在合作锁内最终检查设备和实际环境，绑定唯一 Attempt | 显存暂降可在批准时限内等待，变化超出授权、切换主机或过期须重做计划。可引用原冻结内容，明示与工作区差异 |
| 运行 | 回执携带实际代码、环境、资源和分配设备身份，后续观测追加 | 启动前与绑定不符则拒绝。启动后的漂移另记告警，不能篡改先前证据 |

需构建时先独立批准构建计划，验证后按新指纹重做执行计划。P02 的已有程序模式声明外部路径与可核对入口摘要，明确代码树未冻结，不承诺复现。P03 起本地源码模式必须冻结。网络超时不能走新派发路径，详见[协议](03-protocol.md)。

## 可检验的不变量

- 审批后替换清单或篡改目标节点，原批准无法使用。并发应用同一批准最多产生一个本地 Run。
- 排队后重启控制器，即使工作区已删除，仍能用冻结内容重建同一提交。快照缺失时停下。
- 只在确定尚未提交时允许重新规划主机。发送可能已发生时始终保留原 Attempt 并校对。
