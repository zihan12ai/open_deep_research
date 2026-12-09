# Aider 与 OpenHands：任务规划、工具使用与上下文管理比较

## 摘要

Aider 与 OpenHands 都能支持代码任务，但现有官方资料呈现出不同的设计重点。Aider 的资料在这里主要说明两件事：可用不同模式组织人与模型的协作，以及用 repository map 为模型提供代码库结构信息。OpenHands 的 SDK 架构文档则明确描述了 Agent 的推理—行动循环、工具编排、安全检查和对话历史压缩。

因此，现有证据支持这样的概括：**Aider 的规划方式在所查资料中主要体现为可选的协作模式；OpenHands 的规划与执行则被描述为 Agent 的持续循环。**不过，Aider 的工具执行细节在本次可用资料中不足，不能据此判断它的工具能力与 OpenHands 谁更强；两者的上下文机制也不能只按是否“压缩历史”来比较，因为 Aider 的资料重点是代码库地图，而 OpenHands 的资料重点是事件历史的压缩与视图管理。

## 对比表

| 维度 | Aider | OpenHands | 证据边界 |
|---|---|---|---|
| **任务规划** | 官方模式文档列出 architect mode 与 editor model 的协作方式；可确认存在一种把规划与编辑分开的模式。 | Agent 架构描述单步推理—行动循环：根据对话历史查询 LLM、解析响应、生成工具动作，并处理待确认动作。 | Aider 的资料不足以说明所有模式下的规划流程；OpenHands 文档描述的是 SDK Agent 架构，不应直接等同于每种产品部署的全部行为。 |
| **工具使用** | 当前证据可确认的范围有限：模式文档涉及 architect/editor 协作，但没有足够材料完整描述工具选择、调用、执行隔离或确认流程。 | Agent 负责工具选择与执行，并处理工具结果和错误；架构还列出安全分析与用户确认相关步骤。Agent Canvas 本身是前端界面，不是工具运行时。 | 不能仅凭现有资料判断两者工具覆盖范围、执行环境或安全能力的优劣。 |
| **上下文管理** | Repository map 文档说明 Aider 会用代码库地图为模型提供仓库结构背景；这不同于单纯列出完整代码库内容。 | Agent 可通过 condenser 管理对话历史；Condenser 文档描述历史压缩、触发阈值、摘要生成及面向 LLM 的视图管理。 | Aider 的 repository map 与 OpenHands 的历史压缩解决的问题并不完全相同，不能直接视作同一种功能。 |
| **运行与系统边界** | 本次查阅材料不足以概括 Aider 的整体执行架构。 | OpenHands 的 Agent Canvas 架构区分浏览器客户端、执行对话的 Agent Server、自动化服务以及 workspace 或 sandbox。 | OpenHands Enterprise 架构是企业部署资料；其部署组件不能自动推定为所有开源或本地配置都必需。 |

## Aider：从现有官方资料可确认的设计

### 任务规划与协作模式

Aider 的模式文档介绍了 **architect mode 与 editor model**。就现有资料而言，可以确认 Aider 提供一种把方案构思与代码编辑分开的协作方式：architect 侧用于提出方案，editor model 负责代码编辑。这个设计可被理解为一种可选的任务分工模式，而不是证据充分的、适用于所有任务的固定规划流程。[Aider 模式文档][1]

**研究者推断：**这种分工可能有助于将“决定如何改动”与“实际改动代码”分开检查。但现有证据不足以说明 Aider 是否会自动拆解所有任务、生成持久化计划，或在每次编辑前都运行同一套规划步骤。

### 工具使用

现有 Aider 来源主要支持对模式和上下文机制的分析，没有足够资料详细说明工具的种类、调度方式、错误恢复、执行隔离或用户确认流程。因此，这些方面应列为**未知或证据不足**，而不是据此断言 Aider 没有相关能力。

### 上下文管理：repository map

Aider 的 repository map 文档专门讨论如何生成和使用仓库地图来为模型提供上下文。[Repository map 文档][2] 从设计上看，它侧重于以代码库结构信息帮助模型理解项目，而不是把整个仓库都作为普通对话内容提供。

**研究者推断：**repository map 适合辅助模型定位与任务相关的代码结构，但仅凭该资料不能推断地图一定覆盖了某次任务所需的全部实现细节，也不能确定其与对话历史的上下文压缩机制等价。

## OpenHands：SDK Agent 与上下文架构

### 任务规划：推理—行动循环

OpenHands 的 Agent 架构将 Agent 描述为一个通过 LLM 查询与工具执行驱动任务的推理—行动循环。每次 `step()` 处理一个推理周期；流程包括处理待执行或待确认的动作、按需进行上下文压缩、查询 LLM、解析响应，并在需要时生成工具动作。[Agent 架构][3]

这比现有 Aider 资料中可确认的模式说明更接近一份执行流程描述。不过，这只是 SDK Agent 架构文档所述的流程，不足以证明所有 OpenHands 产品形态、代理配置或任务都会采用完全相同的行为。

### 工具使用与执行边界

Agent 架构明确列出工具编排职责：选择并执行工具、处理结果与错误；同时列出安全验证职责，即在执行前分析拟议动作。文档还描述了待确认动作可导致会话进入等待用户确认的状态。[Agent 架构][3]

OpenHands 的 Agent Canvas 架构进一步区分了界面与执行职责：Agent Canvas 是浏览器端客户端，不是 Agent 运行时或 sandbox；对话和工具由 Agent Server 或 ACP Agent CLI 执行，具体可访问的文件、进程、凭据与网络范围则取决于所选 workspace 或 sandbox。[Agent Canvas 架构][4]

这一区分很重要：**前端呈现和发送请求，不等于前端本身执行工具；Agent 的执行能力与实际工作区的权限边界是不同层次。**

企业架构文档描述了更完整的 OpenHands Enterprise 部署组件，例如应用、身份认证、LLM 代理、Runtime API 与 sandbox。它有助于理解企业部署中的系统边界，但不能据此认定这些组件都是所有 OpenHands 使用方式的必要条件。[OpenHands Enterprise 架构][5]

### 上下文管理：事件历史与 condenser

OpenHands 的 Agent 架构说明，Agent 可以通过 condenser 处理当前事件视图；若发生上下文窗口超限，流程会发出压缩请求。[Agent 架构][3] Condenser 架构则将其职责概括为历史压缩、触发阈值判断、摘要生成和面向 LLM 的视图管理。[Condenser 架构][6]

因此，OpenHands 文档中的上下文管理重点是**如何把较长的对话事件历史转换成适合模型使用的内容**。这与 Aider repository map 的重点不同：前者关注历史记录的压缩和呈现，后者关注代码库结构信息的提供。两者可以互补，但现有证据不支持把它们视为同一种机制或直接比较其效果。

## 综合分析与开放问题

### 可以支持的比较结论

1. **规划流程的描述粒度不同。**Aider 的现有材料说明了 architect/editor 的协作模式；OpenHands 的 SDK 文档则明确给出 Agent 的逐步推理—行动流程。
2. **OpenHands 的工具编排证据更具体。**其 Agent 文档明确涉及工具选择、执行、结果与错误处理、安全分析及用户确认。Aider 的对应细节在本次资料中不足，不能据此判定其能力较弱或较强。
3. **上下文机制关注点不同。**Aider 的 repository map 帮助模型理解仓库结构；OpenHands 的 condenser 管理较长的事件历史。它们解决的问题有交集，但并不相同。
4. **OpenHands 文档区分了界面、Agent 执行与 sandbox/workspace。**因此，分析 OpenHands 的工具能力时，应区分浏览器客户端、对话执行服务和实际工作区权限边界。

### 仍需核实的问题

- Aider 的其他官方文档是否能补足工具调用、执行与确认机制的细节。
- 两者在相同模型、相同代码库和相同任务下的规划质量、编辑准确率与恢复能力如何；本报告没有可比基准数据。
- Aider repository map 与 OpenHands condenser 在具体任务中的 token 成本、信息保留效果和上下文超限处理效果如何；现有架构说明不能替代实测。
- 当前官方页面对应的具体软件版本或文档快照是什么。所用资料没有统一、明确的版本范围，因此不宜把描述视为某一固定版本的完整能力清单。

## 结论

就现有官方资料而言，Aider 的可确认设计重点是**通过不同模式组织人与模型的协作，并用 repository map 提供代码库结构上下文**；OpenHands 的可确认设计重点是**由 Agent 循环协调 LLM 与工具，并通过 condenser 管理事件历史，同时把前端、执行服务和工作区边界区分开来**。

这是一种基于文档描述范围的比较，不是能力排名。由于 Aider 工具使用细节、两者统一版本信息和可比基准证据不足，关于执行能力优劣或实际效果的结论仍应保持开放。

### Sources

1. [Aider 模式文档（Architect mode 与 editor model）](https://aider.chat/docs/usage/modes.html#architect-mode-and-the-editor-model)
2. [Aider Repository Map 文档](https://aider.chat/docs/repomap.html)
3. [OpenHands Agent 架构](https://docs.openhands.dev/sdk/arch/agent)
4. [OpenHands Agent Canvas 架构](https://docs.openhands.dev/openhands/usage/agent-canvas/architecture.md)
5. [OpenHands Enterprise 架构](https://docs.openhands.dev/enterprise/architecture)
6. [OpenHands Condenser 架构](https://docs.openhands.dev/sdk/arch/condenser)