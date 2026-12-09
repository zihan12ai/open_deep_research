# 研究数字员工

基于 [LangChain Open Deep Research](https://github.com/langchain-ai/open_deep_research) 改造的研究 Agent，用于实现“长时运行的研究数字员工”开发题。用户给出研究目标，Agent 自主拆解主题、搜索和阅读资料，并生成带来源的 Markdown 报告。

本阶段完成 OpenAI 兼容中转站适配、本地启动验证，以及模型调用时限、有限重试、Tavily 查询预算和本地证据保存。完整图检查点持久化、跨进程恢复与任务调度属于后续实现范围。

## 题目与设计

- [开发题目原件（PDF）](研究数字员工开发测试题.pdf)
- [题目内容（Markdown）](docs/task.md)
- [设计草案与后续验收计划](docs/design.md)
- [上游原始 README](README.upstream.md)

题目要求实现一个可运行的最小版本：自主研究，调用搜索、资料读取和中间成果保存能力，考虑长任务故障与中断，支持执行过程分析，并划分岗位能力与公共基础能力。题目允许使用现有框架及 AI 编程工具，建议开发时间为 1–2 天。

## 当前进度

| 能力 | 状态 |
|---|---|
| 研究主管、动态研究主题分解、并行研究员、报告生成 | 复用上游实现 |
| Tavily 搜索及网页正文获取 | 已验证独立服务连通性 |
| OpenAI 兼容中转站：自定义接口地址、模型名与密钥 | 已适配，覆盖研究、摘要、压缩和报告四类调用 |
| 工具调用与结构化输出 | 已验证真实模型调用；支持 `json_schema` 和 `function_calling` |
| 完整研究图 | 模拟测试通过；一次真实研究已生成报告，研究质量仍需改进，见[基线记录](docs/baseline.md) |
| 调用时限、有限重试、明确的失败状态 | 已实现并使用超时、524、401 和取消进行故障注入验证 |
| 研究资料与中间产物 | 搜索原文、工具返回、压缩前笔记和报告按执行 ID 保存到本地 |
| Tavily 查询预算 | SQLite 原子计数，多个研究员共享查询额度 |
| 跨进程恢复、调度与完整任务审计 | 设计阶段，待实现 |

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

SDK 内部重试已关闭，由应用统一决定是否重试。超时、429 和部分 5xx 可有限重试；401、无效参数或结构化解析错误直接失败。取消会向上传播。工具总时限可能先于内部调用的重试次数上限到达。

研究简报生成后，图状态中的 `research_execution_id` 标识本次研究。文件存放在 `ARTIFACTS_DIR/<执行 ID 的 SHA-256 前 32 位>/`：`search-*.json` 保存搜索返回原文，`tool-*.json` 保存工具返回，`notes-*.json` 保存压缩前笔记，`failure-*.json` 保存阶段、尝试序号、错误类型和状态码，`report-*.json` 保存最终 Markdown 内容。文件采用临时写入加原子替换，凭据按已配置值脱敏。

搜索资料在摘要前保存，压缩失败后仍可检查。运行失败会向 LangGraph 抛出异常，而不是返回包含错误文本的成功报告。查询额度会持久化，失败请求的额度不退回；这是查询预算和资料留存能力，尚不代表完整研究任务支持重启恢复。原生搜索和外部 MCP 搜索暂不受此 Tavily 额度控制。

### 启动服务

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
uv run --locked python -m pytest tests/test_openai_compatible.py tests/test_execution.py -q
```

测试使用本地模拟 HTTP 中转接口和搜索结果，覆盖整个研究图，验证四类模型请求的地址与鉴权、两种结构化输出协议、524 有限重试、401 不重试、压缩或报告失败传播、取消、并发查询预算和失败前的证据保存。

已完成的真实连通性检查包括模型普通回复、工具调用、结构化输出，以及 Tavily 搜索和网页正文获取。第一次真实研究基线在压缩阶段遇到中转超时；修复后的单次复跑约 319 秒完成，实际查询数为 4。完整结果与研究质量限制见[基线记录](docs/baseline.md)和 [Issue #2](https://github.com/zihan12ai/open_deep_research/issues/2)。这些验证不代表长任务恢复已经验收。

## 代码与文档

| 路径 | 内容 |
|---|---|
| `src/open_deep_research/deep_researcher.py` | 主研究图与模型调用 |
| `src/open_deep_research/configuration.py` | 模型、搜索与中转接口配置 |
| `src/open_deep_research/utils.py` | 搜索、资料摘要、连接配置与工具辅助函数 |
| `src/open_deep_research/execution.py` | 调用时限、重试、查询预算和原子证据存储 |
| `tests/test_openai_compatible.py` | 中转适配回归测试 |
| `tests/test_execution.py` | 超时、取消、并发预算与证据保存测试 |
| `docs/task.md` | 开发题目文字内容 |
| `docs/design.md` | 设计草案、当前边界及后续验收计划 |

## 上游与许可

研究流程、主管与研究员架构、搜索集成和报告生成来自 LangChain 的 Open Deep Research。本仓库新增中转接口适配、调用时限与有限重试、证据保存、查询预算、故障测试及题目与设计文档。

项目沿用 [MIT License](LICENSE)，保留上游版权及许可声明。上游原始介绍、评测和部署说明保存在 [README.upstream.md](README.upstream.md)。
