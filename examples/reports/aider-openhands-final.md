# Aider 与 OpenHands：任务规划、工具使用与上下文管理比较

## 摘要

Aider 与 OpenHands 都能把模型对话接入代码任务，但两者在文档呈现出的工作方式不同。Aider 的官方文档强调**由用户通过聊天模式、斜杠命令和文件选择来控制协作流程**，并用仓库映射补充代码库背景。OpenHands SDK 文档则强调**由 Agent 按事件驱动的推理—行动循环处理模型请求、工具执行和上下文管理**，并提供可配置的上下文压缩机制。

任务规划方面，OpenHands SDK 文档将“任务规划与分解”列为 SDK 的 agentic 功能，但现有资料不足以说明其规划算法或默认运行流程；Aider 文档详细说明了 `ask` 与 `architect` 等协作模式，却没有据此证明 Aider 会自主拆解任务。工具方面，Aider 文档主要描述用户可调用的命令；OpenHands Agent 文档描述了模型生成动作、审批检查、执行工具并记录观察结果的循环。上下文方面，Aider 的证据集中在仓库映射、文件纳入和聊天记录控制；OpenHands 的证据包括基于事件历史的上下文输入，以及在超出配置长度时用摘要替换部分旧事件。

## 对比表

| 维度 | Aider | OpenHands | 证据边界 |
|---|---|---|---|
| **任务规划与流程** | `ask` 模式用于讨论代码而不修改文件；可在理解任务后切换到 `code`。`architect` 模式先由架构模型提出方案，再由编辑模型将方案转为文件编辑指令。 | Agent 按推理—行动循环处理任务。SDK 文档将任务规划与分解列为其 agentic 功能，但已查阅资料没有说明具体规划机制。 | Aider 有明确的用户控制工作流；OpenHands 的规划机制细节不足，不能仅凭“列为功能”推断其默认会如何拆解任务。 |
| **工具选择与调用** | 文档列出 `/add`、`/run`、`/test`、`/lint`、`/git`、`/commit`、`/undo` 等交互命令，表明用户可通过命令管理文件、运行操作和处理代码。 | Agent 文档描述模型生成动作后，动作会经过审批检查，随后执行工具并记录观察结果；执行遵循 action–observation 模式。 | Aider 命令文档证明了可用交互命令，但不足以证明模型如何自主选择或调用任意工具。OpenHands 文档说明了循环，但具体运行后端、工具执行环境和隔离机制不在此处展开。 |
| **上下文组成** | 仓库映射包含仓库文件清单及关键符号信息，并随变更请求发送给模型；用户也可纳入、移除或设为只读的文件。 | Agent 使用对话事件历史向模型提供上下文；`AgentContext` 可提供技能和提示信息。 | 两者都提供代码库或任务相关背景，但不能据此断言它们完整的提示词构成相同。 |
| **上下文压缩与保留** | 文档描述仓库映射的筛选与 token 预算，以及清除历史、移除文件等手动控制。已查阅资料没有发现与 OpenHands 摘要压缩机制等价的自动对话历史摘要说明。 | `LLMSummarizingCondenser` 在历史超过配置长度时，以模型生成的摘要替换被丢弃事件；可配置保留近期事件及 `keep_first` 事件。 | 这是文档覆盖范围的差异，不代表 Aider 在所有实现或版本中绝无其他自动上下文机制。 |

## Aider：用户主导的协作流程与仓库上下文

### 任务规划与工作流

Aider 文档列出 `code`、`ask`、`architect` 和 `help` 等聊天模式。`ask` 用于讨论代码并回答问题，不直接修改代码；`code` 用于按请求修改代码。文档描述的常见流程是先在 `ask` 模式讨论、补充反馈，待任务明确后再切换到 `code`，而对话和已有决定会延续到后续协作中。[Aider 聊天模式](https://aider.chat/docs/usage/modes.html)

`architect` 模式将设计建议和实际编辑分为两个阶段：架构模型先提出方案，编辑模型再把方案转化为具体文件修改指令。文档指出这会涉及两次模型请求，用户也可以配置架构模型和编辑模型。[Aider 聊天模式](https://aider.chat/docs/usage/modes.html)

**研究判断：**这提供了一种显式的分阶段协作方式，但不等同于文档证明 Aider 会自主建立完整任务计划、自动分解子任务或持续管理子任务依赖。上述资料呈现的是由用户选择模式、提供反馈并决定何时进入编辑阶段的流程。

### 工具与命令

Aider 的斜杠命令用于在聊天中执行特定操作。例如，`/add` 将文件加入对话供编辑或详细审查；`/read-only` 可将文件作为参考；`/drop` 可移除文件并释放上下文；`/run`、`/test`、`/lint` 与 `/git` 等命令则对应运行命令、测试、检查或 Git 操作。`/clear` 和 `/reset` 提供清除聊天历史或重置相关状态的入口。[Aider 站内命令](https://aider.chat/docs/usage/commands.html)

**研究判断：**这组文档证据更直接地展示了由用户发起的命令接口，而不是模型自主发现并调用通用工具的机制。命令的存在不能单独证明所有操作都需要相同的确认流程；已查阅资料也不足以对执行权限和确认语义作更广泛判断。

### 上下文管理

Aider 的仓库映射会向模型提供仓库文件及关键符号等信息，帮助模型理解目标文件与其他代码之间的关系。官方文档还说明，映射会按相关性和 token 预算筛选内容；记录中给出的配置证据包括默认 `--map-tokens` 预算为 1,000，并且映射大小可动态调整。[Aider 仓库映射](https://aider.chat/docs/repomap.html)

除此之外，用户可以通过纳入或移除文件来管理进入对话的代码上下文，也可使用 `/tokens` 查看 token 数量、`/clear` 清除聊天历史或 `/reset` 重置文件和历史等。以上机制分别作用于代码库背景、对话中的文件和聊天状态，不宜混为单一的“摘要压缩”功能。[Aider 站内命令](https://aider.chat/docs/usage/commands.html)

**证据边界：**已查阅的 Aider 页面说明了仓库映射和用户可控的上下文管理，但没有提供与 OpenHands `LLMSummarizingCondenser` 相同的自动摘要历史机制证据。因此，合适的表述是“在已查阅文档中未发现对应说明”，而不是断言 Aider 在任何情况下都不会压缩或整理上下文。

## OpenHands：事件驱动的 Agent 循环与可配置压缩

### 任务规划与工作流

OpenHands SDK 页面将“任务规划与分解”列为 SDK 提供的 agentic 功能之一；Agent 架构页则将 Agent 描述为驱动自主任务执行的推理—行动循环，负责协调模型查询、工具执行与上下文管理。[OpenHands Software Agent SDK](https://docs.openhands.dev/sdk) [OpenHands Agent 架构](https://docs.openhands.dev/sdk/arch/agent)

**研究判断：**可以确认 SDK 文档把规划与分解列为能力，并把核心执行组织为 Agent 循环；但现有证据没有说明规划是否默认启用、由哪个组件生成计划、计划采用何种结构，或系统如何追踪和重新安排子任务。因此，不宜仅凭功能列表推断 OpenHands 在每个任务中都会自动先生成正式计划。

### 工具选择、审批与执行

OpenHands Agent 文档描述了事件驱动的执行过程：Agent 处理待执行动作、使用对话事件历史请求模型、解析模型结果并生成动作或消息事件；动作会经过审批检查，再由工具执行，执行结果以观察事件记录。文档将工具执行描述为严格的 action–observation 模式。[OpenHands Agent 架构](https://docs.openhands.dev/sdk/arch/agent)

同一文档还记录了安全分析器对动作的处理：低风险动作可立即执行；中风险动作会有警告或监控；高风险动作会被阻止并等待用户确认。[OpenHands Agent 架构](https://docs.openhands.dev/sdk/arch/agent)

**研究判断：**这比 Aider 命令页更明确地说明了“模型产生活动—检查—执行—观察”的 Agent 流程。不过，现有资料没有充分证明工具具体如何被选出，也不足以据此概括所有工具的运行后端或安全隔离实现。

### 上下文管理与压缩

OpenHands Agent 文档说明 Agent 会使用事件历史作为模型查询的上下文，并在循环中应用 condenser；AgentContext 则可提供技能和提示信息。[OpenHands Agent 架构](https://docs.openhands.dev/sdk/arch/agent)

SDK 的 `LLMSummarizingCondenser` 指南进一步说明：当对话历史超过配置长度时，condenser 会压缩上下文，以模型生成的摘要替代被丢弃的事件；它还支持保留近期事件，并通过 `keep_first` 保留起始事件。[OpenHands Context Condenser](https://docs.openhands.dev/sdk/guides/context-condenser)

这表明 OpenHands SDK 提供了明确的自动历史压缩机制。它与 Aider 文档中重点呈现的仓库映射筛选、文件纳入和手动清理不同：前者直接处理不断增长的事件历史，后者主要说明如何组织代码库信息和用户控制的对话上下文。两者管理对象并不完全相同，不能仅凭这点判定谁的上下文管理“更好”。

## 综合比较与结论

1. **规划的可见性不同。**Aider 文档把工作流呈现为可切换的协作模式，尤其是先讨论、后编辑，以及由架构模型提出方案、编辑模型执行修改。OpenHands SDK 文档明确列出规划与分解能力，但现有资料没有给出与之相称的执行细节。因而，Aider 的模式流程更容易从文档中直接复述；OpenHands 的规划机制则应保留为未充分说明。

2. **工具调用的组织方式不同。**Aider 文档重点列出用户通过斜杠命令触发的操作。OpenHands Agent 文档则说明模型生成动作后，经审批检查、工具执行，再把结果作为观察事件记录。后者提供了更明确的 Agent 执行循环描述，但不能据此推定所有工具选择细节。

3. **上下文管理各有重点。**Aider 文档突出仓库映射、代码文件选择和 token 预算；OpenHands SDK 文档明确给出事件历史压缩为模型摘要、并保留部分近期或起始事件的机制。比较时应区分“代码库结构如何进入上下文”和“对话历史如何缩减”，二者不是完全相同的问题。

总体而言，根据现有官方文档，Aider 更适合概括为**用户通过模式和命令直接控制协作步骤，并由仓库映射提供代码库背景**；OpenHands SDK 更适合概括为**以事件驱动的 Agent 循环协调模型、工具与观察结果，并可配置自动上下文凝缩**。对 OpenHands 任务分解的具体实现，以及两者未在已查阅页面中充分展开的执行细节，仍应视为未知。

### Sources

1. [Aider 聊天模式](https://aider.chat/docs/usage/modes.html)
2. [Aider 站内命令](https://aider.chat/docs/usage/commands.html)
3. [Aider 仓库映射](https://aider.chat/docs/repomap.html)
4. [OpenHands Software Agent SDK](https://docs.openhands.dev/sdk)
5. [OpenHands Agent 架构](https://docs.openhands.dev/sdk/arch/agent)
6. [OpenHands Context Condenser](https://docs.openhands.dev/sdk/guides/context-condenser)