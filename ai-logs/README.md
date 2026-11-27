# AI session logs

## 工具与模型

本会话由 WorkBuddy 记录，原生 trace 覆盖从建仓到本文档导出前的完整过程。按 `type=function_call` 统计，实际工具调用为：`Bash`（140）、`Edit`（62）、`Write`（35）、`Read`（26）、`Grep`（18）、`TaskUpdate`（10）、`DeferExecuteTool`（7）、`TaskCreate`（5）、`ToolSearch`（3）、`WebFetch`（3）、`Glob`（3）、`TaskOutput`（3）、`ViewImage`（2）、`Skill`（2）、`PowerShell`（1）、`present_files`（1）。

按 `providerData.model` 统计，会话中出现 `hy4-flash-free`（552）、`deepseek-v4.1-flash`（289）与 `hy4`（73）三个模型标识；中途切换过模型，未做筛选或合并。

Trace 另含 `message`、`reasoning`、`file-history-snapshot`、`session-meta`、`acp-terminal-state`、`context-usage`、`ai-title`、`function_call_result`、`model-usage`、`resend-fork-notice` 等记录类型。

## 导出方式

会话原始 JSONL 由 WorkBuddy 会话目录逐字节复制为 `ai-logs/workbuddy/session-228a896c-5b0b-46d1-9fcd-868cc0456d8b.jsonl`。唯一修改是将实际凭据字面量替换为 `[REDACTED]`，覆盖六类：`Bearer` 令牌、`X-WorkBuddy-MCP-Context`、`_executorConnectionContext`、`WORKBUDDY_PAC_RPC_TOKEN`、`WORKBUDDY_VLM_AUTH_TOKEN`、`WORKBUDDY_VLM_CONTEXT`；字段名与说明文字保持原样。脱敏规则先用提交 16 的 642 行归档做逐字节复现校验，通过后才用于全量导出。`.gitattributes` 对该文件关闭文本转换，避免 Windows 克隆时出现 CRLF 字节漂移。

最终归档：1107 行、5,344,623 字节、sha256 `5a841596810fa79faf53ecd4a855c4435688ed7b39d2abe3f71ec64f5a8f4a6e`。此前的两份快照：提交 16 为 642 行、2,746,532 字节、sha256 `8fc28643e4029785c707079c742ff7d8c4c56b3daddfd88be82c53b9ecfd3d21`；提交 14 为 600 行、2,594,944 字节、sha256 `77e0095d0c90d01781be6077b9d99794bc24612094324a94b2beda527e5ae58e`。

## 提交映射

| 阶段 | 提交 | 会话内容 |
|---|---|---|
| 建仓与契约 | `a31294f` | 首提交；README 只含项目概述、目录结构、快速开始、关键决策与工具记录 |
| 设计记录 | `76bb574`、`48acd85` | 设计说明与 6 条 ADR、INDEX |
| 执行器 | `fab567a`、`4813607`、`517165c` | 模型、校验、事件、工具、调度器与确定性测试 |
| HTTP 与 UI | `782fd83`、`3352afc`、`d65aa3f`、`50a5b37`、`043f468` | API、SSE、测试加固、示例规划、前端时间线与调试面板 |
| 干净克隆 | `e45b2e8` | `run.py` 自动安装前端依赖、静态挂载、依赖清单与锁定文件 |
| 交付收尾 | `f6ef5f5`、`87e68d4`、`cb38f38`、`0eee8b6` | 会话归档、用量热力图、trace 快照、README 终版 |
| 缓存与面板 | `cd38064`、`2664e4f`、`66c37f0`、`2421989` | 运行内结果缓存、每种工具独立的调试控件、依赖锁定、README 措辞 |

## 无法完整导出的部分

IDE 面板中的人工点击、右侧预览面板的渲染状态没有进入会话 JSONL；这些动作以仓库提交和命令输出为准，不补造 trace 记录。`git push` 与本地服务启停都通过 `Bash` 执行，已包含在 trace 中。

## 用量热力图

数据源为本机 `~/.workbuddy/workbuddy.db`，由 `ai-logs/usage-heatmap/generate_heatmap.py` 以只读方式查询 `sessions.created_at`。脚本把毫秒时间戳按本地时区转为日期，按日聚合会话数，并按周排列成日历热力图，输出到 `ai-logs/usage-heatmap/usage-heatmap.png`。

当前数据覆盖 2026-06-06 至 2026-11-27，共 951 条会话记录、106 个有数据日期。每日口径为 `sessions.created_at` 落在当日本地日期范围内的会话条数；空白格表示该日没有会话记录。图片为 802×355 像素，标题、月份缩写、日期数字、图例与来源脚注均已生成并目视检查。

其余 agent 工具未单独出图：本机 Windows 侧不存在 `~/.claude/projects`、`~/.codex/sessions`、`~/.cursor`、`~/.trae` 用量目录（Claude Code 的使用发生在 WSL 内，未导出），因此没有可聚合的本地数据。接入方式是把对应目录导出后，按同一口径生成第二张图。
