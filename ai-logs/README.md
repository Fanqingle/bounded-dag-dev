# AI session logs

## 工具与模型

本会话由 WorkBuddy 记录，原生 trace 覆盖模板 01 至提交 13 的完整过程。按 trace 中的 `type=function_call` 字段统计，实际工具调用为：`Bash`、`Edit`、`Write`、`Read`、`Grep`、`TaskCreate`、`TaskUpdate`、`DeferExecuteTool`、`WebFetch`、`ToolSearch`、`Glob`。按 `providerData.model` 统计，实际模型为 `hy4-flash-free` 与 `hy4-flash`。

Trace 另含 `message`、`reasoning`、`file-history-snapshot`、`session-meta`、`acp-terminal-state`、`context-usage`、`ai-title`、`function_call_result` 等记录类型。

## 导出方式

会话原始 JSONL 由 WorkBuddy 会话目录逐字节复制为 `ai-logs/workbuddy/session-228a896c-5b0b-46d1-9fcd-868cc0456d8b.jsonl`。唯一修改是将实际凭据字面量替换为 `[REDACTED]`，包括 `Bearer` 令牌、MCP 上下文令牌、执行器上下文令牌、VLM 上下文令牌与环境变量中的令牌值；说明文字与字段名保持原样。`.gitattributes` 对该文件关闭文本转换，避免 Windows 克隆时出现 CRLF 字节漂移。

提交 14 时的归档副本：600 行、2,594,944 字节、sha256 `77e0095d0c90d01781be6077b9d99794bc24612094324a94b2beda527e5ae58e`。会话仍在写入，收尾处另做一次快照提交并同步这些数字。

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
