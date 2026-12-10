# 研究数字员工

基于 [LangChain Open Deep Research](https://github.com/langchain-ai/open_deep_research) 改造的研究 Agent，用于实现“长时运行的研究数字员工”开发题。用户给出研究目标，Agent 自主拆解主题、搜索和阅读资料，并生成带来源的 Markdown 报告。

这是单机可运行的最小版本：支持 OpenAI 兼容中转站、自主搜索与阅读、保存笔记、SQLite 检查点、任务中断恢复、累计执行预算和有界的质量反馈。可以通过命令行使用，也保留上游 Studio 入口。

评审入口与快速验收见[笔试提交说明](SUBMISSION.md)。

## 题目与设计

- [开发题目原件（PDF）](研究数字员工开发测试题.pdf)
- [题目内容（Markdown）](docs/task.md)
- [设计说明与技术取舍](docs/design.md)
- [笔试要求映射与验收步骤](docs/acceptance.md)
- [真实研究报告与结果说明](examples/reports/README.md)
- [研究质量改进与验证边界](docs/quality.md)
- [长请求稳定性与验证](docs/long-requests.md)
- [上游原始 README](README.upstream.md)

题目要求实现一个可运行的最小版本：自主研究，调用搜索、资料读取和中间成果保存能力，考虑长任务故障与中断，支持执行过程分析，并划分岗位能力与公共基础能力。题目允许使用现有框架及 AI 编程工具，建议开发时间为 1–2 天。

## 当前进度

| 能力 | 状态 |
|---|---|
| 研究主管、动态研究主题分解、并行研究员、报告生成 | 复用上游实现 |
| Tavily 搜索及网页正文获取 | 已验证独立服务连通性 |
| OpenAI 兼容中转站：自定义接口地址、模型名与密钥 | 已适配，覆盖研究、摘要、压缩和报告四类调用 |
| 工具调用与结构化输出 | 已验证真实模型调用；支持 `json_schema` 和 `function_calling` |
| 完整研究图 | 长任务与补查重写运行约 20 分钟；提交前独立真实复跑约 386 秒，最终来源与覆盖检查通过，见[样例](examples/reports/README.md) |
| 调用时限、有限重试、明确的失败状态 | 已实现并使用超时、524、401 和取消进行故障注入验证 |
| 长响应流式接收 | 压缩和报告区分空闲/总时限，保存草稿；实际超过 90 秒的生成正常结束 |
| 研究资料与中间产物 | 搜索原文、工具返回、压缩前笔记和报告按执行 ID 保存到本地 |
| Tavily 查询预算 | SQLite 原子计数，多个研究员共享查询额度 |
| 读取网页与保存笔记 | Agent 可调用 `read_url`、`save_note`，校验来源并保存文件 |
| 跨进程恢复与任务状态 | SQLite 检查点；嵌套研究过程中强制结束进程后恢复测试通过 |
| 执行记录与质量反馈 | 有序事件、来源检查、结构化覆盖审查、有上限的补充研究；不足时标为部分完成 |
| 跨机器调度、多租户隔离 | 单机最小版未实现 |

## 本地启动

需要 Python 3.11 和 [uv](https://docs.astral.sh/uv/)。

```bash
git clone https://github.com/zihan12ai/open_deep_research.git
cd open_deep_research
uv sync --python 3.11 --locked
```

将 `.env.example` 复制为 `.env`。Windows PowerShell：

```powershell
Copy-Item .env.example .env
```

macOS / Linux：

```bash
cp .env.example .env
```

### 模型与搜索配置

使用 OpenAI 兼容中转站时，在 `.env` 中配置：

```dotenv
OPENAI_API_KEY=your-relay-key
OPENAI_BASE_URL=https://your-relay.example/v1
RESEARCH_MODEL=openai:gpt-6.1-sol
SUMMARIZATION_MODEL=openai:gpt-6.1-sol
COMPRESSION_MODEL=openai:gpt-6.1-sol
FINAL_REPORT_MODEL=openai:gpt-6.1-sol
OPENAI_STRUCTURED_OUTPUT_METHOD=function_calling

TAVILY_API_KEY=your-tavily-key
LANGSMITH_TRACING=false
GET_API_KEYS_FROM_CONFIG=false
```

- 模型名填写服务商实际提供的 ID；四类调用可使用相同模型，也可分别选择。`openai:` 表示使用 OpenAI 兼容协议，即使底层模型来自其他供应商，也使用此前缀。
- `OPENAI_BASE_URL` 填 API 根地址，按服务商要求包含 `/v1`，不要填写完整的 `/chat/completions` 路径。
- 模型和接口必须支持工具调用。中转接口不支持原生 JSON Schema 输出时，使用 `function_calling`；支持时可使用默认的 `json_schema`。
- 使用官方 OpenAI 接口时，删除或注释 `OPENAI_BASE_URL`，并填写官方密钥和可用模型名。其他供应商前缀保持其原有连接配置。
- Tavily 是当前默认的独立搜索服务，可在 [Tavily 控制台](https://app.tavily.com/) 获取密钥。模型密钥不包含这项搜索能力；模型原生搜索是否可用取决于接口实现。
- Studio 中也可配置 `openai_base_url` 和 `openai_structured_output_method`；环境变量优先。修改 `.env` 后需重启服务。

密钥保存在本地 `.env`，该文件已被 Git 忽略。

### 执行限制与中间成果

| 环境变量 | 默认值 | 含义 |
|---|---|---|
| `MODEL_CALL_TIMEOUT_SECONDS` | `60` | 单次模型尝试的总时限（秒） |
| `MAX_STRUCTURED_OUTPUT_RETRIES` | `2` | 兼容原配置名，现在表示每次模型或搜索调用的总尝试次数，包含首次调用 |
| `TOOL_CALL_TIMEOUT_SECONDS` | `90` | 单次工具总时限，包含内部搜索、摘要和重试 |
| `COMPRESSION_INPUT_MAX_CHARS` | `16000` | 压缩证据字符上限，不包含固定指令 |
| `MAX_SEARCH_QUERIES` | `4` | 同一个研究执行的 Tavily 查询额度，网络重试复用同一额度 |
| `MAX_SEARCH_RESULTS` | `3` | 单个 Tavily 查询的结果条数上限 |
| `ARTIFACTS_DIR` | `.research_tasks` | 本地证据、失败记录与查询计数存储根目录 |
| `TASK_TIMEOUT_SECONDS` | `1200` | 多次恢复累计的任务活动时限，离线时间不计入 |
| `MAX_MODEL_CALLS` | `60` | 全任务模型尝试次数，包括重试与所有研究员 |
| `QUALITY_MIN_SOURCES` | `3` | 最终报告的最少实际来源数 |
| `MAX_QUALITY_REVISIONS` | `1` | 质量不足且还有查询额度时，允许的补充研究轮数 |
| `SUMMARY_TIMEOUT_SECONDS` | `20` | 单篇网页摘要时限；暂时性失败时使用明确标记的原文摘录 |
| `QUALITY_SEARCH_RESERVE` | `2` | 初轮暂不使用、留给质量补查的查询额度；小预算至少保留 1 次初轮查询 |
| `STREAM_LONG_GENERATIONS` | `true` | OpenAI 兼容接口的压缩与报告使用流式响应 |
| `STREAM_IDLE_TIMEOUT_SECONDS` | `90` | 单次流式生成允许的最长无数据间隔，含等待首个片段 |
| `STREAM_TOTAL_TIMEOUT_SECONDS` | `300` | 单次流式生成总时限，收到数据也不重置 |
| `MAX_RETRY_DELAY_SECONDS` | `120` | 服务端 `Retry-After` 或 `retry_after` 退避时间上限 |
| `SUPERVISOR_INPUT_MAX_CHARS` | `24000` | 发给主管的消息内容和工具参数字符上限，磁盘历史完整保留 |
| `REPORT_FINDINGS_MAX_CHARS` | `24000` | 报告输入的研究汇总字符上限，另附限长原文证据 |

SDK 内部重试已关闭，由应用统一决定是否重试。超时、429 和部分 5xx 可有限重试；401、无效参数或结构化解析错误直接失败。取消会向上传播。工具总时限可能先于内部调用的重试次数上限到达。

压缩与报告的流式生成采用独立的空闲/总时限，持续输出时不会被普通调用的固定时限误杀。每隔约两秒原子保存 `generation-*.json` 草稿；只有带正常结束标记的完整结果才能复用和进入报告流程，断流或截断结果不发布为完成报告。重试重新生成当前阶段，不把新输出拼到半截旧文本上；已完成且输入相同的结果可跨进程复用。完整图恢复仍以已提交检查点为准，不宣称中断的模型请求能逐 token 续传。

网页摘要是可降级步骤：单次暂时性失败后，记录失败并返回注明“未摘要”的原文摘录；鉴权和配置错误仍传播。恢复搜索工具时复用已保存的同查询结果，不重复占用逻辑查询额度。

研究质量处理：初轮保留补查额度，同批研究员按可用额度分配上限，防止某个主题用完所有查询。生成报告时附上有长度上限的原文证据，找回压缩摘要遗漏的细节；审查也会读取引用页面的实际摘录。模型审查仍可能误判，不将引用存在直接视为结论正确。

研究简报生成后，图状态中的 `research_execution_id` 标识本次研究。文件存放在 `ARTIFACTS_DIR/<执行 ID 的 SHA-256 前 32 位>/`：`search-*.json` 保存搜索返回原文，`tool-*.json` 保存工具返回，`notes-*.json` 保存压缩前笔记，`failure-*.json` 保存阶段、尝试序号、错误类型和状态码，`report-*.json` 保存最终 Markdown 内容。文件采用临时写入加原子替换，凭据按已配置值脱敏。

搜索资料在摘要前保存，压缩失败后仍可检查。运行失败会向 LangGraph 抛出异常，而不是返回包含错误文本的成功报告。查询额度会持久化，失败请求的额度不退回；原生搜索和外部 MCP 搜索暂不受此 Tavily 额度控制。

### 推荐：持久化命令行运行

配置好 `.env` 后，创建研究任务：

```bash
uv run --locked python -m open_deep_research.runtime create "比较 Aider 和 OpenHands 的任务规划、工具使用和上下文管理，优先当前官方文档，输出带来源的中文 Markdown 报告。" --settings examples/research-task.json
```

将返回的 ID 替换到下面的 `TASK_ID`：

```bash
uv run --locked python -m open_deep_research.runtime run TASK_ID
uv run --locked python -m open_deep_research.runtime status TASK_ID
uv run --locked python -m open_deep_research.runtime events TASK_ID
uv run --locked python -m open_deep_research.runtime list
```

中途结束进程后，在新进程继续：

```bash
uv run --locked python -m open_deep_research.runtime resume TASK_ID
```

`--root PATH` 可在子命令前指定其他数据目录。完成后，`status` 中的 `directory` 包含报告 `report.md` 和原始资料。任务状态为 `pending`、`running`、`interrupted`、`failed`、`partial` 或 `completed`。完整用法与故障演示见[验收文档](docs/acceptance.md)。

任务创建时冻结非密钥配置，后续更改 `.env` 不会重置原任务的限制；密钥在每次执行时重新读取。CLI 中显式传入的任务配置文件覆盖 `.env` 的默认设置，Studio 仍沿用环境变量优先。中断恢复采用至少一次外部执行语义，不承诺外部 API 恰好执行一次。

### 可选：启动 Studio 服务

Windows PowerShell 先启用 UTF-8，避免 CLI 的 Unicode 输出触发终端编码错误：

```powershell
$env:PYTHONUTF8 = "1"
uv run --locked langgraph dev --config langgraph.local.json --allow-blocking --no-browser
```

macOS / Linux：

```bash
uv run --locked langgraph dev --config langgraph.local.json --allow-blocking --no-browser
```

`langgraph.local.json` 用于本机开发，不启用上游的 Supabase 登录校验，默认监听 `127.0.0.1`。原来的 `langgraph.json` 保留托管部署配置。

- API：<http://127.0.0.1:2024>
- API 文档：<http://127.0.0.1:2024/docs>
- Studio：<https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024>

在 Studio 选择 `Deep Researcher`，向 `messages` 输入研究任务，例如：

> 调研当前主流 Coding Agent 的技术架构，比较它们在任务规划、工具使用、上下文管理等方面的差异，并形成一份有依据的 Markdown 研究报告。

## 验证

不使用真实模型或搜索密钥的回归测试：

```bash
uv run --locked python -m pytest tests/test_openai_compatible.py tests/test_execution.py tests/test_runtime.py tests/test_research_tools.py tests/test_streaming.py -q
```

测试使用本地模拟 HTTP 中转接口和搜索结果，覆盖整个研究图，验证 524/401、超时、取消、并发预算、来源读取与笔记保存。运行器测试会真实强制结束独立 Python 进程，再从同一个 SQLite 检查点恢复嵌套研究，检查简报和搜索没有重做。

已完成的真实连通性检查包括模型普通回复、工具调用、结构化输出，以及 Tavily 搜索和网页正文获取。第一次真实研究基线在压缩阶段遇到中转超时；修复后的单次复跑约 319 秒完成，实际查询数为 4。完整结果与研究质量限制见[基线记录](docs/baseline.md)和 [Issue #2](https://github.com/zihan12ai/open_deep_research/issues/2)。事实正确性和模型审查仍需人工复核。

## 代码与文档

| 路径 | 内容 |
|---|---|
| `src/open_deep_research/deep_researcher.py` | 主研究图与模型调用 |
| `src/open_deep_research/configuration.py` | 模型、搜索与中转接口配置 |
| `src/open_deep_research/utils.py` | 搜索、资料摘要、连接配置与工具辅助函数 |
| `src/open_deep_research/execution.py` | 调用时限、重试、查询预算和原子证据存储 |
| `src/open_deep_research/runtime.py` | 任务 CLI、SQLite 检查点、进程锁与执行事件 |
| `src/open_deep_research/research_tools.py` | 实际来源读取和带来源的笔记保存 |
| `src/open_deep_research/quality.py` | 来源校验、覆盖检查及有界补充研究 |
| `tests/test_openai_compatible.py` | 中转适配回归测试 |
| `tests/test_execution.py` | 超时、取消、并发预算与证据保存测试 |
| `docs/task.md` | 开发题目文字内容 |
| `docs/design.md` | 设计说明、技术取舍及未来改进 |
| `docs/acceptance.md` | 题目映射、运行步骤和可复现故障演示 |

## 上游与许可

研究流程、主管与研究员架构、搜索集成和报告生成来自 LangChain 的 Open Deep Research。本仓库新增中转适配、持久化任务运行器、执行与预算管理、证据保存、读取与笔记工具、质量反馈、故障测试及设计文档。

项目沿用 [MIT License](LICENSE)，保留上游版权及许可声明。上游原始介绍、评测和部署说明保存在 [README.upstream.md](README.upstream.md)。
