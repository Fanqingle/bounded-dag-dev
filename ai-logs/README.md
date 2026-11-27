# AI session logs

## 工具与模型

本会话由 WorkBuddy 记录，原生 trace 覆盖模板 01 至提交 13 的完整过程。按 trace 中的 `type=function_call` 字段统计，实际工具调用为：`Bash`、`Edit`、`Write`、`Read`、`Grep`、`TaskCreate`、`TaskUpdate`、`DeferExecuteTool`、`WebFetch`、`ToolSearch`、`Glob`。按 `providerData.model` 统计，实际模型为 `hy4-flash-free` 与 `hy4-flash`。

Trace 另含 `message`、`reasoning`、`file-history-snapshot`、`session-meta`、`acp-terminal-state`、`context-usage`、`ai-title`、`function_call_result` 等记录类型。

## 导出方式

会话原始 JSONL 由 WorkBuddy 会话目录逐字节复制为 `ai-logs/workbuddy/session-228a896c-5b0b-46d1-9fcd-868cc0456d8b.jsonl`。唯一修改是将实际凭据字面量替换为 `[REDACTED]`，包括 `Bearer` 令牌、MCP 上下文令牌、执行器上下文令牌、VLM 上下文令牌与环境变量中的令牌值；说明文字与字段名保持原样。`.gitattributes` 对该文件关闭文本转换，避免 Windows 克隆时出现 CRLF 字节漂移。

提交 16 的归档副本：642 行、2,746,532 字节、sha256 `8fc28643e4029785c707079c742ff7d8c4c56b3daddfd88be82c53b9ecfd3d21`。提交 14 时的首份快照为 600 行、2,594,944 字节、sha256 `77e0095d0c90d01781be6077b9d99794bc24612094324a94b2beda527e5ae58e`；收尾提交把会话追加内容同步进归档。

## 提交映射

| 阶段 | 提交 | 会话内容 |
|---|---|---|
| 建仓与契约 | `a31294f` | 模板 01 首提交；README 只含项目概述、目录结构、快速开始、关键决策与工具记录 |
| 设计记录 | `76bb574`、`48acd85` | 设计说明与 6 条 ADR、INDEX |
| 执行器 | `fab567a`、`4813607`、`517165c` | 模型、校验、事件、工具、调度器与确定性测试 |
| HTTP 与 UI | `782fd83`、`3352afc`、`d65aa3f`、`50a5b37`、`043f468` | API、SSE、测试加固、示例规划、前端时间线与调试面板 |
| 干净克隆 | `e45b2e8` | `run.py` 自动安装前端依赖、静态挂载、依赖清单与锁定文件 |

## 无法完整导出的部分

IDE 面板中的人工点击、右侧预览面板的渲染状态、平台外部的推送动作没有进入会话 JSONL；这些动作以仓库提交和命令输出为准，不补造 trace 记录。

## 用量热力图

数据源为本机 `~/.workbuddy/workbuddy.db`，由 `ai-logs/usage-heatmap/generate_heatmap.py` 以只读方式查询 `sessions.created_at`。脚本把毫秒时间戳按本地时区转为日期，按日聚合会话数，并按周排列成日历热力图，输出到 `ai-logs/usage-heatmap/usage-heatmap.png`。

当前数据覆盖 2026-06-06 至 2026-11-27，共 951 条会话记录、106 个有数据日期。每日口径为 `sessions.created_at` 落在当日本地日期范围内的会话条数；空白格表示该日没有会话记录。图片为 802×355 像素，标题、月份缩写、日期数字、图例与来源脚注均已生成并目视检查。
