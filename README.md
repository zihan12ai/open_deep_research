# 研究数字员工

基于 [LangChain Open Deep Research](https://github.com/langchain-ai/open_deep_research) 改造的研究 Agent，用于实现“长时运行的研究数字员工”开发题。用户给出研究目标，Agent 自主拆解主题、搜索和阅读资料，并生成带来源的 Markdown 报告。

本阶段完成 OpenAI 兼容中转站适配和本地启动验证。长任务持久化、跨进程恢复、任务级审计及中间产物存储属于后续实现范围。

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
| 完整研究图 | 本地模拟中转接口测试通过；真实端到端调研尚未验收 |
| 跨进程恢复、中间产物落盘、任务事件与执行预算 | 设计阶段，待实现 |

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
uv run --locked python -m pytest tests/test_openai_compatible.py -q
```

测试使用本地模拟 HTTP 中转接口和搜索结果，覆盖整个研究图，验证四类模型请求的地址与鉴权、模型别名、两种结构化输出协议以及其他供应商连接隔离。

已完成的真实连通性检查包括模型普通回复、工具调用、结构化输出，以及 Tavily 搜索和网页正文获取。这些独立检查不代表长任务恢复或真实端到端调研已经验收。

## 代码与文档

| 路径 | 内容 |
|---|---|
| `src/open_deep_research/deep_researcher.py` | 主研究图与模型调用 |
| `src/open_deep_research/configuration.py` | 模型、搜索与中转接口配置 |
| `src/open_deep_research/utils.py` | 搜索、资料摘要、连接配置与工具辅助函数 |
| `tests/test_openai_compatible.py` | 中转适配回归测试 |
| `docs/task.md` | 开发题目文字内容 |
| `docs/design.md` | 设计草案、当前边界及后续验收计划 |

## 上游与许可

研究流程、主管与研究员架构、搜索集成和报告生成来自 LangChain 的 Open Deep Research。本仓库当前新增中转接口适配、兼容性测试、本地启动配置及题目与设计文档。

项目沿用 [MIT License](LICENSE)，保留上游版权及许可声明。上游原始介绍、评测和部署说明保存在 [README.upstream.md](README.upstream.md)。
