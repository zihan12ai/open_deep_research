# 笔试提交说明：长时运行的研究数字员工

本项目基于 LangChain Open Deep Research，实现可实际运行的单机研究数字员工最小版本。接收研究目标后，模型自主拆分主题、调用搜索与网页读取、保存来源笔记、生成 Markdown 报告，并可根据质量反馈进行有预算上限的补充研究。

## 建议阅读顺序

1. [设计说明](docs/design.md)：数字员工的理解、模块边界、三个关键技术问题及半年后的三项改进。
2. [README](README.md)：安装、模型中转配置和运行命令。
3. [要求映射与验收](docs/acceptance.md)：题目逐项对应、自动化测试和中断恢复演示。
4. [真实报告与验证摘要](examples/reports/README.md)、[长请求记录](docs/long-requests.md)：真实运行结果及明确的限制。

## 快速运行

需要 Python 3.11 和 uv。在项目根目录执行：

```bash
uv sync --python 3.11 --locked
```

复制 `.env.example` 为 `.env`，填写模型密钥与 `TAVILY_API_KEY`。OpenAI 兼容中转站还需设置 `OPENAI_BASE_URL`、四类模型名及所支持的结构化输出方式，示例见 README。压缩包不包含任何可用密钥。

```bash
uv run --locked python -m open_deep_research.runtime create "比较 Aider 和 OpenHands 的任务规划、工具使用和上下文管理，优先官方文档，输出带来源的中文 Markdown 报告。" --settings examples/research-task.json
uv run --locked python -m open_deep_research.runtime run TASK_ID
uv run --locked python -m open_deep_research.runtime status TASK_ID
uv run --locked python -m open_deep_research.runtime events TASK_ID
```

将 `TASK_ID` 替换为创建命令返回的 ID。中断后用同一 ID 执行 `resume TASK_ID`；报告保存在 `status` 返回的目录中的 `report.md`。Windows 可先设置 `$env:PYTHONUTF8 = "1"`。

无需真实 API 密钥的验收：

```bash
uv run --locked python -m pytest tests/test_openai_compatible.py tests/test_execution.py tests/test_runtime.py tests/test_research_tools.py tests/test_streaming.py -q
```

交付时本地回归为 **58 项通过**，包括真实子进程强制结束后的 SQLite 恢复，以及模拟 HTTP、超时、断流、取消、预算和引用检查。

## 已验证的设计与取舍

- 真实模型与 Tavily 曾持续运行约 20 分钟，走完研究、阅读、初稿、质量反馈、补查和重写；五次压缩与两次报告流均正常结束。
- 提交前独立复跑约 386 秒，实际 6 次查询、5 次网页读取、2 份笔记、41 次模型尝试，生成[最终报告](examples/reports/aider-openhands-final.md)。最终状态 `completed`，六个引用均在来源账本中，覆盖和证据检查通过；[验证摘要](examples/reports/aider-openhands-final.validation.json)保留实际用量、来源与报告校验值。
- SQLite 检查点、稳定任务 ID、OS 进程锁和持久化预算支持单机恢复；完整模型结果可复用，半截输出不能当成完成报告。
- 事件、来源原文、失败记录与中间成果可用于排查；岗位策略与通用运行、存储、预算机制分开。
- 质量不足会标为 `partial`，不会伪装为 `completed`。此前 20 分钟报告仍保留原始部分完成状态，用于展示缺口处理；最终样例与其分开保存，没有改写旧结果。
- 当前没有分布式调度或多租户隔离；外部 API 至少一次执行，提交间隙中断可能重复调用；模型质量审查不能证明事实正确。

## 上游与本次工作

上游提供研究主管/研究员图、基础搜索集成与报告流程。本项目新增 OpenAI 兼容中转适配、单机持久化运行器、故障恢复、执行预算与事件记录、来源读取和笔记、流式长请求处理、质量反馈、故障测试及题目设计说明。

项目保留 [MIT License](LICENSE) 和 [上游 README](README.upstream.md)，不将上游代码描述为从零实现。
