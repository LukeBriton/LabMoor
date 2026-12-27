# ADR-0083 · 登记前先预检，独立转换后再导入

状态 proposed，dev24。关联 [0072](0072-trainer-history.md)、[0082](0082-lightning-csv.md)。
原工作台逐段核对已经同意留存的资料。发现字段、步号或最后一行错误时，已接收部分
和登记仍会保留。新增独立、可选的本机内存预检和两种常用日志转换，使用和 CLI 相同的
纯函数。现有直接导入、继续、暂停和取消均保留原合同。

## 入口与范围

仅在独立本机 CPU 工作台的「指标文件」提供，能力名 `metrics-preview-1`。
使用已配对的 `/v1/action`，遵守原 Host、同源、短会话、128 KiB 帧和速率限制。
预检与转换不接收路径、文件名、标签和任意代码，不读写数据库、磁盘文件或网络。
原始资料只在主动选择、核对摘要和明确同意发送到本机服务之后上传。一次预检
限 180 秒，不续时，每个进程同时最多两份。仅保存在工作台内存，不进回执、模型、
日志和备份。关闭预检、到期、主动重新配对或停服时释放引用，不承诺操作系统擦除。
操作员可在文件面板选择继续使用现有导入流程，**必须另审**要持久保留的文件。
转换所得 JSONL 与来源索引可以逐份下载，建议两份和原件一并单独保管。
服务不留转换目录，CLI 继续支持直接复算与核对。两种入口生成相同的输出字节。

## 一次预检

1. `file-preview-start {kind,size,sha256,restart_at,mappings,omit_zero_lr}`
   返回 `{id,chunk:49152,seconds:180}`。kind 为 `csv`、`jsonl`、`trainer` 或 `lightning`。
   前两者沿用 1 MiB 限制，转换原件最多 4 MiB。`restart_at` 默认 []，Trainer 从 1 计记录，
   Lightning 从 1 计物理行含表头。为保留第一段，接收原件前检查 Trainer 位置为 2–16384，
   Lightning 为 3–16385。收齐后再次按实际内容核对。`mappings` 默认 null，自定义时为 Lightning 的
   `--map` 参数字符串数组。`omit_zero_lr` 为布尔值。标准数值文件只接受默认选项。
2. `file-preview-append {id,offset,data}`，每次发送连续的标准 Base64，除最后一段外
   正好 49,152 原始字节。返回 `{received,preview}`，未收齐时 preview 为 null。
   收齐后核对完整摘要并复算。失败后释放本次已收齐的原件。转换预览与相应 CLI
   相同。标准数值文件的预览为 `{format:"series-input-1",source:{type,size,sha256,records},
   groups,digest}`，groups 为段、拆分、行数与每项计数。标准文件完成预检后立即释放，
   浏览器保留原件供独立的导入确认。未产生任何接收额度预留。
3. `file-preview-read {id,digest,part,offset}`。仅对核对过摘要的转换结果，part 限
   `output` 或 `provenance`。从 0 开始按整段请求，返回 `{part,offset,data,next}`，
   next 为下一偏移或 null。客户端再次核对各自总长度与 SHA-256。
4. `file-preview-drop {id}` 释放暂存，返回 `{closed:true}`。不支持列举、跨重启恢复、
   取回原件或直接写入。请求结果未知时不重发自动导入，不从错误响应猜测新偏移。
   过期或已释放的引用报 `PREVIEW_CLOSED`。单次响应不含任意输入字段名或输入数值。
   用户明确提取的转换文件可含授权转换的训练数值。

不扩展研究 v1 工作台、任何受托角色、MCP 或 Runner 权限，不改变控制根结构。
只有使用者已经明确批准的独立导入沿用 `series-create`、`series-append` 等原有操作。
