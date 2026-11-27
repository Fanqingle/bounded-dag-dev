# 编排设计说明

本文描述执行器的可观察行为与判定规则。字段名、状态名、事件名和错误码保持英文；正文用中文说明语义。实现尚未开始，本文是验收依据。

## 1 步骤状态与合法转移

步骤状态封闭为六个取值：`PENDING`、`RUNNING`、`SUCCEEDED`、`FAILED`、`SKIPPED`、`CANCELLED`。
不这样会怎样：前端与事件消费者无法共用同一套枚举渲染时间线，重连后也无法对齐快照。

合法转移如下；未列出的跳转一律视为非法。

| 当前状态 | 允许的下一状态 | 触发条件 |
|---|---|---|
| 新建 | `PENDING` | 计划通过校验并登记入运行 |
| `PENDING` | `RUNNING` | 依赖判定通过且拿到执行槽位 |
| `PENDING` | `SKIPPED` | 依赖判定未通过 |
| `PENDING` | `CANCELLED` | 收到取消信号 |
| `RUNNING` | `SUCCEEDED` | 本次尝试在时间预算内正常返回 |
| `RUNNING` | `PENDING` | 超时或失败且仍有重跑额度 |
| `RUNNING` | `FAILED` | 重跑额度耗尽 |
| `RUNNING` | `CANCELLED` | 收到取消信号且协作式停止 |
| `SKIPPED` | `SKIPPED` | 跳过沿后代继续传播 |

不这样会怎样：非法跳转会让事件流出现无来源的状态跃迁，前端时间线无法解释。

终态 `SUCCEEDED`、`FAILED`、`SKIPPED`、`CANCELLED` 没有出边，不再参与后续尝试。
不这样会怎样：已结束的步骤被重新调度，会破坏并发上限和终态统计。

每步内部保留 `next_attempt_at`（`int | None`），记录下一次重跑的到期时刻；该字段只出现在快照里，不进入任何事件 `payload`，重跑到期重新入队时清零。
不这样会怎样：前端把内部调度时刻当作业务事件，重放时会出现与日志不一致的隐藏字段。

只有处于 `PENDING` 的步骤才可能取得槽位并进入 `RUNNING`。
不这样会怎样：步骤可能在依赖未判定时运行，或在取消后重新启动。

## 2 并发不变式与唯一占槽点

不变式：任意时刻处于 `RUNNING` 的步骤数不超过 `n`；`n` 默认 2，由请求体的 `n` 覆盖。
不这样会怎样：替身工具的并发行为会随机器负载漂移，测试无法稳定复现上限边界。

占槽点唯一：只在步骤协程即将发出 `step_started` 之前执行一次获取；每次尝试配对一次释放，释放写在 `finally` 中。
不这样会怎样：多处以不同方式获取或遗漏释放，会让槽位计数泄漏，运行最终卡死。

退避等待发生在释放槽位之后，等待期间不持有槽位。
不这样会怎样：等待中的尝试占住名额，其他就绪步骤被无谓阻塞，上限形同虚设。

取消后，`RUNNING` 步骤协作式立即终止且不再重跑，`PENDING` 步骤不再启动，运行终态为 `CANCELLED`。
不这样会怎样：取消只改标志位而不停止工作，会出现取消后仍产生成功事件的矛盾时间线。

## 3 `deps_policy` 与 `required` 的正交语义

`deps_policy` 只用于判定步骤能否启动；`required` 只用于判定运行终态。两者互不改写对方的含义。

| `deps_policy` | 启动门槛 | 门槛未通过且 `required=true` | 门槛未通过且 `required=false` |
|---|---|---|---|
| `all` | 全部前置状态为 `SUCCEEDED` | 本步 `SKIPPED`，运行 `FAILED` | 本步 `SKIPPED`，运行 `PARTIAL` |
| `any` | 至少一个前置状态为 `SUCCEEDED` | 同上 | 同上 |
| `quorum:k` | 至少 k 个前置状态为 `SUCCEEDED` | 同上 | 同上 |

不这样会怎样：把策略与必需性合并成一个开关，会让同一计划里不同分支的容错要求无法共存。

门槛未通过时步骤置为 `SKIPPED`，且跳过沿全部后代传递。
不这样会怎样：后代在前置已跳过后仍尝试运行，会产生依赖不成立的成功结果。

没有前置步骤的节点视为门槛已满足，可进入 `PENDING`。
不这样会怎样：根节点永远无法启动，整个计划无法推进。

## 4 运行终态判定

终态取四个值之一，判定顺序为 `CANCELLED` → `FAILED` → `PARTIAL` → `SUCCEEDED`。
不这样会怎样：取消与必需步骤失败同时出现时，不同观察路径会给出不同终态。

- 收到取消信号 → `CANCELLED`。
不这样会怎样：取消后仍可能被判为成功，前端无法显示中断位置。

- 任一 `required=true` 步骤为 `FAILED` 或 `SKIPPED` → `FAILED`。
不这样会怎样：必需环节缺失却被当作完成，结果不可信。

- 全部必需步骤为 `SUCCEEDED`，但存在非必需步骤 `FAILED` 或 `SKIPPED` → `PARTIAL`。
不这样会怎样：可选环节失败会被误报为完全成功，调用方失去降级信息。

- 全部步骤为 `SUCCEEDED` → `SUCCEEDED`。
不这样会怎样：缺少成功判定会让运行永久停留在中间态。

`PARTIAL` 必须产出 `final_text`；必需步骤失败导致 `FAILED` 时也必须产出 `final_text`。
不这样会怎样：调用方拿到终态却得不到可用结果或失败说明，只能回到事件流自行拼接。

## 5 事件字段与类型清单

事件是 append-only 记录，字段固定为 `seq`、`ts`、`type`、`run_id`、`step_id`、`attempt`、`payload`。
不这样会怎样：消费者需要为不同事件写不同解析分支，重放也无法按统一序号对齐。

`seq` 在一次运行内单调递增；SSE 的每条事件以 `id: <seq>` 标识；`Last-Event-ID` 从指定序号开始重放。
不这样会怎样：断线重连会重复消费或漏掉事件，时间线出现空洞。

事件类型只使用下列九种：`run_started`、`step_queued`、`step_started`、`step_retry_scheduled`、`step_succeeded`、`step_failed`、`step_skipped`、`step_cancelled`、`run_finished`。`step_queued` 在每次入队时写一条，`payload` 固定为 `{}`；`step_cancelled` 在取消时为每个从 `RUNNING` 中止或由 `PENDING` 转为 `CANCELLED` 的步骤写一条，`payload` 固定为 `{"reason": "run_cancelled"}`。
不这样会怎样：新增隐含类型会让前端渲染逻辑出现未覆盖分支。

`GET /api/runs/{id}/events` 返回 SSE 流，响应头包含 `Cache-Control: no-cache` 与 `X-Accel-Buffering: no`；`GET /api/runs/{id}` 返回快照供刷新与重连兜底；客户端断开不影响运行继续。
不这样会怎样：代理缓冲会延迟事件到达，或客户端离开导致执行被意外中断。

## 6 校验规则与错误码

四个模型均设置 `extra="forbid"`：`StepSpec`、`Plan`、`ToolConfig` 以及请求体模型；未知字段直接拒绝，不静默丢弃。
不这样会怎样：拼写错误被吞掉后按默认值执行，运行结果与输入意图不符。

错误码及触发条件：

- `duplicate_step_id`：计划中出现重复的 `id`。
不这样会怎样：事件无法唯一对应步骤，快照与会重放相互覆盖。

- `self_dependency`：步骤依赖自身。
不这样会怎样：调度等待永远不会满足，运行静默挂起。

- `missing_dependency`：`depends_on` 引用不存在的步骤。
不这样会怎样：依赖判定拿到空引用，步骤可能在源步骤缺席时启动。

- `unknown_tool`：`tool` 不是允许取值；模型字段仍为 `str`，由校验模块产出结构化错误。
不这样会怎样：若用模型层的字面量约束替代，错误形态不统一，无法与其他校验错误一起呈现。

- `invalid_deps_policy`：`deps_policy` 不匹配 `all`、`any` 或 `quorum:k` 形式。
不这样会怎样：无法识别的策略被当成默认规则，依赖判定结果与输入意图不一致。

- `invalid_quorum`：`quorum:k` 的 k 不在 `1..len(depends_on)` 内。
不这样会怎样：空集合或越界门槛会让步骤永远无法启动或无条件启动。

- `cycle_detected`：依赖图中存在环，错误中输出具体路径，`step_id` 取路径首节点。
不这样会怎样：只报「有环」会让调用方无法定位需要修改的边。

## 7 运行内结果缓存

同一次运行内，`tool` 与 `args` 完全相同的调用只真正执行一次。键为 `(tool, 按 key 排序并压缩空白的 JSON args)`；缓存随 `Scheduler.run()` 结束释放，不跨运行共享。
命中时步骤仍完整走 `step_started` → `step_succeeded`，只在 `step_succeeded.payload` 追加 `cached: true`，供事件流消费方区分。
失败不写入缓存：否则同键的后续尝试会瞬时命中同一失败，`max_attempts` 形同虚设。
命中路径跳过基于 `latency_ms` 的超时判定，因为没有实际耗时。
不这样会怎样：若跨运行缓存，不同 `ToolConfig` 下的同名调用会互相污染（见 ADR-006）；若缓存失败，重试退化为空转。
