# ADR-0022 · 从本机核验结果导出 TensorBoard 标量

状态为拟议，已获准在 Research Pilot 中实现兼容性试验，待维护者审阅。关联 R15、
Q18 与 [ADR-0020](0020-research-pilot.md)。范围限于本机派生输出。

## 目的

已有单进程训练可以将数值历史写入批准回传的 JSON 或 CSV。研究人员需要用现成的
TensorBoard 比较这些曲线。无需修改训练环境或 Runner，也无需在计算节点开放服务。

## 方案和边界

- 增加本机 `research tensorboard --report SHA256` 和等价工作台操作。仅接受本机
  已保存的报告摘要和明确确认。重新核验报告、CSV、原台账、冻结源码、Runner 和
  结果字节，拒绝外部路径、任意二进制输入和来源漂移。仅写入该报告的专属子目录。
- 对存在非负、严格递增的原始 `step`、`epoch` 或 `iteration` 的历史导出已允许的
  有限数值。拒绝自行拼接、重排、补点或把终局汇总当历史。按实验序号分目录，
  只使用固定名称和字段表。记录导出范围、跳过原因、文件字节数、摘要及浮点精度。
- 使用标准库写入有界的
  [TFRecord](https://www.tensorflow.org/tutorials/load_data/tfrecord) 帧，仅实现
  [Event](https://github.com/tensorflow/tensorboard/blob/master/tensorboard/compat/proto/event.proto)
  和 [Summary](https://github.com/tensorflow/tensorboard/blob/master/tensorboard/compat/proto/summary.proto)
  的标量子集。`simple_value` 为单精度，保持报告中的原值用于精确核对。
  `wall_time` 统一使用可验证的终态时刻，不能用来推断各步耗时。
- 本机开发验证可在单独的临时 venv 中使用
  [TensorBoard 2.22.0](https://pypi.org/project/tensorboard/2.22.0/) 与其二进制 wheel
  依赖，通过原生事件加载器检查回读。开发检查不加入运行包，不触发默认 CI 安装。
  用户可在自己已有的独立环境中显式打开 TensorBoard。LabMoor 不安装或启动它，
  不改动系统 Python、原控制器环境或远端环境。

## 保留限制

不接收训练端原生事件流，不提供图、图像、直方图、插件和实时增量写入。仅对已核验的
私有报告提供一次性派生文件。TensorBoard 自身的访问控制、浏览器和插件属于独立
信任边界。不得将控制根、其他研究目录或未审核文件作为日志目录。
