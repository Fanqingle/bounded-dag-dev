# bounded-dag-dev

## 项目概述

输入是一份 JSON 执行计划，描述若干步骤、步骤之间的先后约束，以及每个步骤调用的本地替身操作。系统按约束展开计划，让互不依赖的步骤重叠推进，并把同时处于 `RUNNING` 的步骤数压在全局上限之内；每个步骤带时间预算和有限次重跑机会，失败后下游按依赖策略继续、降级或跳过，整次运行也可从外部取消。输出是按顺序追加的事件流，前端据此还原各步骤从等待到终态的时间线；步骤状态限定为 `PENDING`、`RUNNING`、`SUCCEEDED`、`FAILED`、`SKIPPED`、`CANCELLED`。贯穿实现的不变式只有一条：任意时刻 `RUNNING` 的步骤数不超过上限，且只有前置条件被判定满足的步骤才能离开 `PENDING`。

## 目录结构

- `src/`：执行器实现。`models.py` 定义 `StepSpec`、`Plan`、`ToolConfig`、`RunRequest` 与结果快照；`validation.py` 产出结构化校验错误；`events.py` 提供 append-only 事件日志、时钟协议与九类事件；`tools.py` 提供三个模拟工具、随机源、并发探针与运行内结果缓存；`scheduler.py` 实现有并发上限、超时、重试和取消的 DAG 执行器；`api.py` 提供 FastAPI 端点与 SSE 重放。
- `tests/`：确定性测试。`conftest.py` 提供注入时钟与脚本化随机源；`test_scheduler.py` 锁定并发上限、重试、失败传播、取消和快照；`test_validation.py` 锁定校验错误码与环路径。
- `frontend/`：Vite + TypeScript 时间线与调试面板。`index.html` 是页面入口；`src/main.ts` 负责请求、取消与 SSE 接入；`src/timeline.ts` 是纯函数模块，导出 `parseRows` 与 `concurrentSeries`；`package.json` 与 `vite.config.ts` 描述构建。
- `docs/`：设计说明与决策记录。`design.md` 描述状态机、并发不变式、依赖策略、终态、事件与错误码；`adr/INDEX.md` 索引六条 ADR。
- `ai-logs/`：AI 会话与用量记录。`README.md` 记录工具、模型、导出方式与提交映射；`workbuddy/` 存放原始会话 JSONL；`usage-heatmap/generate_heatmap.py` 与 `usage-heatmap.png` 提供会话热力图。

## 阅读顺序

1. 先读本 README，确认输入、输出与不变式。
2. 再读 `docs/design.md`，确认状态转移、依赖策略、终态与事件语义。
3. 再读 `docs/adr/INDEX.md`，了解六条架构取舍的索引。
4. 然后读 `src/scheduler.py`，对照并发占槽、重试退避与取消实现。
5. 最后读 `tests/`，查看并发、重试、传播、取消与重放的确定性断言。

演示页面见 `frontend/`，AI 记录见 `ai-logs/`。

## 快速开始

前置条件：Python 3.11+ 与 Node.js 20+（含 npm）。

```bash
pip install -r requirements.txt
python run.py   # 自动安装前端依赖并构建，同时提供 API 与静态页面
pytest -q       # 运行确定性测试
```

`requirements.txt` 给出兼容范围；需要与提交时完全一致的依赖版本时，改用 `pip install -r requirements.lock`。锁文件由干净虚拟环境 `pip freeze` 生成，并在该环境中复跑过全部测试。

## 验证

`pytest -q` 应输出 15 passed。启动 `python run.py` 后，前端静态页面由 `http://127.0.0.1:8000/` 提供；API 基础信息由 `http://127.0.0.1:8000/api/example` 提供；SSE 事件流由 `http://127.0.0.1:8000/api/runs/{id}/events` 提供，并支持 `Last-Event-ID` 重放。

## 关键决策

非显然的取舍记录在 `docs/adr/`。每个非显然取舍会在链路上留痕。

运行内结果缓存：同一次运行内，`tool` 与 `args` 相同的调用只执行一次；命中时 `step_succeeded.payload` 带 `cached: true`。失败不缓存，缓存不跨运行，实现见 `src/tools.py` 与 `docs/design.md` 第 7 节。

## 失败传播规则

`deps_policy` 缺省为 `all`：全部前置步骤到达 `SUCCEEDED` 后，后继才能启动。`any` 只要有一个前置步骤 `SUCCEEDED` 即可启动；`quorum:k` 要求至少 k 个前置步骤 `SUCCEEDED`。`any` 与 `quorum:k` 只统计 `SUCCEEDED`，不把失败或跳过的前置当作满足。

`required` 决定运行终态：全部步骤 `SUCCEEDED` 时为 `SUCCEEDED`；必需步骤 `FAILED` 或 `SKIPPED` 时为 `FAILED`；只有非必需步骤 `FAILED` 或 `SKIPPED` 时为 `PARTIAL`；收到取消请求时为 `CANCELLED`。依赖不满足时，本步置为 `SKIPPED`，并沿全部后代传播。

以示例规划回答「3 个 search 失败 1 个，summarize 还执行吗」：`sum` 的 `deps_policy` 是 `any`，依赖 `s1`、`s2`、`s3`；若其中只有一个 search 失败，另外两个仍为 `SUCCEEDED`，因此 `summarize` 会执行。若三个 search 全部失败，`sum` 才会被置为 `SKIPPED` 并传播到 `img`。若把策略改为 `all`，任意一个 search 失败都会让 `summarize` 跳过。

## AI 工具与假设

本项目使用 AI 辅助完成文档、实现、测试与记录整理。会话 trace 中实际出现的工具包括 `Bash`、`Edit`、`Write`、`Read`、`Grep`、`TaskCreate`、`TaskUpdate`、`DeferExecuteTool`、`WebFetch`、`ToolSearch` 与 `Glob`；实际模型为 `hy4-flash-free` 与 `hy4-flash`。完整会话与工具调用记录位于 `ai-logs/workbuddy/`，用量热力图位于 `ai-logs/usage-heatmap/`。

已落地的规格口径：`n` 缺省为 2；任意时刻 `RUNNING` 的步骤数不超过 `n`；运行终态为 `SUCCEEDED`、`FAILED`、`PARTIAL`、`CANCELLED` 四值；超时或失败后步骤回到 `PENDING`，并记录下一次尝试的到期时刻，退避期间不持有并发槽位。
