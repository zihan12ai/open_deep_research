# 笔试题目验收

## 要求映射

| 题目要求 | 实现及验证 |
|---|---|
| 自主完成研究，执行不能预先写死 | 模型主管动态发出研究主题，研究员选择搜索、阅读、保存笔记与停止；质量缺口可触发有上限的补充调查 |
| 搜索、读取资料、保存中间成果 | Tavily Search、Tavily Extract 支持的 `read_url`、带来源的 `save_note`；搜索原文、笔记、报告原子落盘 |
| 考虑长时间运行和生产故障 | SQLite 检查点、进程锁、累计时限与预算、有限重试、失败/中断恢复；当前范围是单机 |
| 理解执行过程并分析问题 | `events` 命令读取有序事件，包含执行阶段、工具参数、结果长度、模型返回的用量、异常；另保存来源原文与失败记录 |
| 区分岗位与公共基础能力 | 研究图/提示/质量判断与通用运行器/任务存储/预算/产物机制分开；详见设计说明 |
| 可用任意框架与 AI 工具 | 使用 LangGraph，复用上游 MIT 项目，保留来源与许可 |
| 可运行代码及简短设计说明 | CLI 启动；设计说明回答数字员工区别、模块划分、三个技术问题、半年后的三项改进 |

## 安装与真实研究

参考主 README 完成 `.env` 中的模型与 Tavily 配置。以下命令不依赖 Studio 或 Supabase：

```bash
uv sync --python 3.11 --locked
uv run python -m open_deep_research.runtime create "调研主流 Coding Agent 的技术架构，比较任务规划、工具使用和上下文管理，生成有依据的中文 Markdown 报告。" --settings examples/research-task.json
```

复制返回的任务 ID：

```bash
uv run python -m open_deep_research.runtime run TASK_ID
uv run python -m open_deep_research.runtime status TASK_ID
uv run python -m open_deep_research.runtime events TASK_ID
uv run python -m open_deep_research.runtime list
```

默认数据根目录 `.research_tasks`。`status` 返回具体目录，最终可读报告为其中的 `report.md`，质量记录为 `quality-*.json`。终端使用 UTF-8；Windows PowerShell 可先设置 `$env:PYTHONUTF8 = "1"`。

`completed` 表示来源与覆盖检查通过；`partial` 表示报告已经保存，但来源或研究覆盖不足，仍需人工审查。`failed` 会返回错误和非零退出码；修复网络、密钥等外部条件后，可恢复原任务。

## 中断后恢复演示

研究中按 Ctrl+C，或结束运行该任务的 Python 进程。查看状态与已保存资料后，在新进程执行：

```bash
uv run python -m open_deep_research.runtime resume TASK_ID
```

任务从最后提交的检查点继续，不重置配置、累计预算和资料目录。强制结束时，最后一个未提交的外部调用可能重做。可以同时启动不同任务；同一个任务的第二个工作进程会被文件锁拒绝。

## 可复现自动化演示（不消耗真实 API 额度）

```bash
uv run python -m pytest tests/test_openai_compatible.py tests/test_execution.py tests/test_runtime.py tests/test_research_tools.py tests/test_streaming.py -q
```

关键场景：

- `test_killed_process_resumes_nested_research_without_searching_again`：用生产研究图/运行器，在嵌套研究压缩阶段强制结束独立 Python 进程，启动新进程后完成报告；简报和搜索的调用次数仍各为一次，已完成任务重复运行无操作。
- `test_failure_or_inadequate_quality_is_not_completed`：压缩失败标为失败，修复后原任务可恢复；证据不足标为部分完成。
- `test_http_failures_do_not_become_successful_reports`：实际本地 HTTP 524/401 故障注入，验证重试边界与失败传播。
- 其余测试检查工具时限、任务累计时限、并发/跨进程预算、读取来源校验、笔记幂等和工具返回复用、模型用量上限及引用校验。
- 流式测试检查长响应持续输出时不中断、无数据停顿和总时限、断流/截断不发布、草稿保存、完整结果复用和取消；HTTP 测试严格验证工具调用配对。细节见[长请求验证](long-requests.md)。

自动化演示中的模型和搜索是可控替身，进程结束与 SQLite 恢复是真实的。真实模型/搜索的单次运行记录另列在基线文档；不将替身测试描述为真实供应商 SLA 或事实正确性证明。

## 真实恢复记录

已使用 `gpt-6.1-sol` 中转模型及 Tavily 运行任务，并在压缩阶段验证工作进程命令行后强制终止。CLI 随后显示 `interrupted`；以同一任务 ID 在新进程恢复，生成了报告和质量记录，累计活动耗时约 621 秒。最终状态为 `partial`：模型只取得充分的 Aider 资料，没有覆盖 OpenHands，质量检查明确指出此缺口。

该任务此前还经历过网页摘要超时和失败恢复：原文资料保留，恢复后复用已保存查询。实际调用失败、强制中断、原进程退出和后续报告生成都已发生；未将部分完成报告描述为充分完成研究。并发主题丢弃问题另已修正为有界排队，并加入回归测试。

修复排队后的双研究员任务累计活动耗时约 491 秒，生成了覆盖两个产品的[真实报告样例](../examples/reports/aider-openhands.md)。运行经历 Windows 并发文件共享错误后恢复；搜索证据包含两个产品的官方文档。原运行状态为 `partial`，主要不足是 Aider 工具架构证据和比较粒度不均衡。Tavily Extract 另使用实际检索到的 OpenHands 官方页面验证了正文读取和带来源笔记保存。

长请求修复后的独立任务约 1226 秒走完初轮研究、初稿、质量反馈、两次预留查询补查、重写和最终审查；实际 8 次查询、15 次读取、4 份笔记、79 次模型尝试。五次压缩和两次报告流均正常结束，多次超过普通 90 秒调用时限。最终状态仍为 `partial`，报告已保存，Aider 工具机制证据仍有缺口。[完整记录](long-requests.md)包含运行结果与边界；不能仅据执行成功宣称研究质量验收通过。

提交前修复笔记正文传递及搜索查询匹配后，再以独立任务复跑相同研究目标，约 **385.953 秒**，实际 6 次查询、5 次读取、2 份笔记、41 次模型尝试，最终 **completed**，六个引用均有实际来源，覆盖和证据审查通过。[最终报告](../examples/reports/aider-openhands-final.md)与[验证摘要](../examples/reports/aider-openhands-final.validation.json)保留原文及实际用量；旧任务状态未改动。提交版本的离线回归为 **58 项通过**。

## 实际限制

- 仅支持本机进程和本地磁盘；没有分布式队列、多租户权限或跨机器恢复。
- 外部副作用至少一次；网络响应后、本地缓存提交前退出可能重做调用。
- 查询预算只限制 Tavily；MCP/模型原生搜索不计入该项额度，仍受模型次数和任务时限约束。
- 模型审查是辅助信号，可能误判；引用存在也不证明结论与来源一致。
- 默认禁用任务澄清，输入不清晰时按现有范围调查；需要进一步澄清的交互可通过 Studio 使用上游流程。
