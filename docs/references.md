# References and design notes · 参考项目与设计笔记

[English](#english) · [简体中文](#简体中文) · [Building an Ontology System with Coding Agents](../README.md#building-an-ontology-system-with-coding-agents) · [Documentation](README.md)

## English

**When coding agents can already read documents, query databases and write code, why do we still need an ontology?**

My test is whether another person can challenge an answer and reproduce it after a change. Take [orders A and B](../sample-data/retail-returns/orders.csv), [delivered on the same day](../sample-data/retail-returns/fulfillment_events.csv). Picking the policy by delivery date alone would give both orders the same policy. The [shop’s policy](../sample-data/retail-returns/policies.json) selects the version at purchase and starts the clock at delivery. Two dates play two different roles.

For a one-off question I would start with a query. For a recurring decision I want to keep the links, the rule, the source records and a case that would catch a wrong interpretation. [Run the experiment](../README.md#ask-your-coding-agent).

### Design influences

| Source I studied | Question I took from it | Where to try it here |
| --- | --- | --- |
| [Palantir Foundry Ontology overview](https://www.palantir.com/docs/foundry/ontologies/ontologies-overview) · product documentation | Which business objects and links should a team name explicitly? | Compare [the brief](../sample-data/project-records/brief.md) and [its typed links](../sample-data/project-records/relations.jsonl). Only one person owns the project. |
| [Semantica](https://github.com/semantica-agi/semantica) · open-source project | How much context does someone need to audit one answer? | [Compare the graph views](graph/graph-views.md). Follow one check to the relevant records, then open the wider neighborhood. |

These are design references. The [local evaluator](../backend/p2o/ontology/evaluation.py) runs the rules. [Source validation](../backend/p2o/ontology/evidence.py) can check whether a cited line still matches. A reviewer decides whether the line actually supports the claim.

### What the project uses

| Technology | Role in this project | Implementation |
| --- | --- | --- |
| [SQLite](https://www.sqlite.org/about.html) | Save local workspaces and read a specific revision. | [Snapshot storage](../backend/p2o/storage.py) · [Ontology records](../backend/p2o/ontology/store.py) |
| [Neo4j](https://github.com/neo4j/neo4j) | Store the graph for the Pet Food web example. The local CLI can run independently. | [Pet Food connector](../backend/petfood_neo4j.py) |
| [Graphology](https://github.com/graphology/graphology) and [Sigma.js](https://github.com/jacomyal/sigma.js) | Build and render the interactive graph in the browser. | [SigmaGraph](../frontend/src/components/graph/SigmaGraph.jsx) |
| [React Flow](https://github.com/xyflow/xyflow) | Draw the short evidence path for an answer. | [EvidencePath](../frontend/src/components/graph/EvidencePath.jsx) |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | Expose local read-only checks to compatible agents. | [Returns server](../backend/retail_returns/mcp_server.py) · [Workspace tools](../backend/workspace_runtime_mcp.py) |

For installation details see [CLI packaging](../pyproject.toml), [web dependencies](../frontend/package.json) and [Compose](../docker-compose.yml). [Recording credits](../media/README.md) cover the demos.

### An open experiment

[txtai’s query guide](https://neuml.github.io/txtai/embeddings/query/) and [graph example](https://github.com/neuml/txtai/blob/master/examples/57_Build_knowledge_graphs_with_LLM_driven_entity_extraction.ipynb) suggested a test. Give two similar products different policies. Can semantic search find the right candidates while explicit links keep a different product’s policy out of the answer? Count wrong matches and check that each answer cites the correct record. This is a proposed comparison. The current [workspace exploration commands](ontology-cli.md#explore-an-unfamiliar-workspace) run without txtai.

### Suggest a reference

[Open an issue](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/issues/new) with a primary source, one idea it taught you and a small public example that would test it. Say whether you used the project, studied its design or want to compare it. If you contributed code or assets, identify the upstream version and license in your [pull request](../CONTRIBUTING.md).

## 简体中文

**当 Coding Agent 已经能够读取文档、查询数据库、编写代码时，我们为什么还需要本体？**

我会看另一位同事能不能质疑一个答案，并在规则修改后复查它。[订单 A 和 B](../sample-data/retail-returns/orders.csv)[同日签收](../sample-data/retail-returns/fulfillment_events.csv)，如果只用签收日期匹配政策，就会套用同一个版本。[商家的政策](../sample-data/retail-returns/policies.json)规定，下单时间选版本，签收时间算期限。同样是日期，承担的业务含义不同。

临时查一次，我会先写查询。需要团队反复做的判定，我希望把关系、规则、原始记录和能暴露误解的验收题一起保存。[用三笔退货试一次](../README.zh-CN.md#让-coding-agent-跑第一道题)。

### 设计参考

| 学习资料 | 我从中带走的问题 | 在本项目里验证 |
| --- | --- | --- |
| [Palantir Foundry Ontology 概览](https://www.palantir.com/docs/foundry/ontologies/ontologies-overview) · 产品文档 | 哪些业务对象和关系值得团队明确命名？ | 对照[项目简报](../sample-data/project-records/brief.md)和[关系列表](../sample-data/project-records/relations.jsonl)，检查为什么只有一个人是负责人。 |
| [Semantica](https://github.com/semantica-agi/semantica) · 开源项目 | 一个人复核答案时，需要多少上下文？ | [对比图谱视图](graph/graph-views.zh-CN.md)，从一条判定追到相关记录，再展开周边关系。 |

这两项是设计参考。实际判定由仓库里的[本地求值器](../backend/p2o/ontology/evaluation.py)执行。[来源校验](../backend/p2o/ontology/evidence.py)能检查引用的原文是否发生变化，原文是否支持这条业务主张仍由人审核。

### 项目实际使用的技术

| 技术 | 承担的工作 | 实现位置 |
| --- | --- | --- |
| [SQLite](https://www.sqlite.org/about.html) | 保存本地工作区，读取指定版本。 | [快照存储](../backend/p2o/storage.py) · [本体记录](../backend/p2o/ontology/store.py) |
| [Neo4j](https://github.com/neo4j/neo4j) | 存储宠物食品网页案例的图谱。本地 CLI 可独立运行。 | [宠物食品连接器](../backend/petfood_neo4j.py) |
| [Graphology](https://github.com/graphology/graphology) 和 [Sigma.js](https://github.com/jacomyal/sigma.js) | 在浏览器中组织和绘制交互图谱。 | [SigmaGraph](../frontend/src/components/graph/SigmaGraph.jsx) |
| [React Flow](https://github.com/xyflow/xyflow) | 展示一条问答结果的证据路径。 | [EvidencePath](../frontend/src/components/graph/EvidencePath.jsx) |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | 让兼容的 Agent 只读调用本地判定。 | [退货服务](../backend/retail_returns/mcp_server.py) · [工作区工具](../backend/workspace_runtime_mcp.py) |

安装信息见 [CLI 打包配置](../pyproject.toml)、[前端依赖](../frontend/package.json)和 [Compose 配置](../docker-compose.yml)。视频和截图的来源见[录制说明](../media/README.md)。

### 一个待验证的想法

读完 [txtai 查询指南](https://neuml.github.io/txtai/embeddings/query/)和[图谱示例](https://github.com/neuml/txtai/blob/master/examples/57_Build_knowledge_graphs_with_LLM_driven_entity_extraction.ipynb)，我想做一个对照实验。给两款名称相近的商品设置不同政策。语义检索能否找到候选商品，再沿明确的关系排除另一款商品的政策？可以统计误匹配次数，逐条检查证据 ID 能否指回正确记录。这是待验证的方案，目前的[工作区探索命令](ontology-cli.md#explore-an-unfamiliar-workspace)无需 txtai。

### 补充参考资料

欢迎[提交 Issue](https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/issues/new)，附上原始资料、学到的一个具体做法和一个可公开复现的小例子。请说明项目已实际使用、仅供设计参考或准备做对照实验。若引入了外部代码或素材，请在 [PR](../CONTRIBUTING.zh-CN.md) 中写明上游版本与许可证。
