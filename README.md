# ⚖️ ContractGuard 合同审查 Agent

[![CI](https://github.com/studentid-ZengYixin/Contract-Review-Agent/actions/workflows/ci.yml/badge.svg)](https://github.com/studentid-ZengYixin/Contract-Review-Agent/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE) [![Python 3.13](https://img.shields.io/badge/Python-3.13-blue.svg)](https://www.python.org/)

> 把一份合同（`.txt` / `.md` / `.pdf` / `.docx`）交给它，它会像法务初审一样走完一整套流程：
> **读合同 → 认出是什么合同 → 规划查什么 → 拆成条款 → 抽关键信息 → 对照规则逐条找风险 → 自查质量（不合格就重做）→ 输出带法律依据和修改建议的报告**。
> 每一步干了什么都会记进审计日志，效果由带标准答案的评测集验证。

**技术栈**：Python 3.13 · LangGraph · DeepSeek（OpenAI 兼容接口）· Pydantic · Streamlit · FastAPI · SQLite · Docker · uv · pytest · ruff

---

## 30 秒速览

| 问题 | 回答 |
|---|---|
| 它是干什么的？ | 一个"按固定流程审合同"的 AI Agent：输入合同文件，输出结构化风险清单 + Markdown 报告 |
| 能审哪些合同？ | 7 类：劳动、房屋租赁、买卖、服务、保密（NDA）、借款、合伙；对应 26 条风险规则 |
| 能找到什么？ | 风险条款位置、原文、风险类型、等级（高/中/低）、理由、法律依据、修改建议 |
| 怎么用？ | Windows 双击 `start.bat` 开网页（http://localhost:8501）；或命令行 `run.py`；或 HTTP API（文档 http://localhost:8000/docs） |
| 两种引擎？ | **agent**（模型自己选工具、决定调用次数，v2 新增、**默认**）与 **workflow**（8 节点固定流水线，可选）；agent 超步数 / 超时 / 超费用 / 连续被拦截会自动降级回 workflow，结果标 `engine=agent_fallback` |
| 效果如何？ | 默认 agent 引擎 30 份评测集 Recall 97.89% / Precision 100% / F1 98.93%（2026-12-28 统一口径后；同口径 workflow 97.18%；统一口径前 93.77%）；10 份盲标外样本风险定位召回 88.9%；单份约 12 秒 / 约 ¥0.019（实测，详见 §6） |
| 有什么不能做？ | 不能替代律师（仅供初审参考）；不做法律条文检索（没有 RAG）；也不保证比"一次性让模型读全文"更准——实测两者持平（见 §6 实话实说） |

---

## 目录

1. [一分钟看懂这个项目](#1-一分钟看懂这个项目)
2. [先认识几个词（名词小词典）](#2-先认识几个词名词小词典)
3. [它是怎么工作的：跟着一份合同走一遍](#3-它是怎么工作的跟着一份合同走一遍)
4. [三样"保障"：规则库、检测器、审计日志](#4-三样保障规则库检测器审计日志)
5. [界面与入口](#5-界面与入口)
6. [效果实测（含口径说明）](#6-效果实测含口径说明)
7. [快速开始](#7-快速开始)
8. [配置项](#8-配置项)
9. [测试与质量门禁](#9-测试与质量门禁)
10. [项目结构](#10-项目结构)
11. [隐私与免责声明](#11-隐私与免责声明)
12. [已知局限与后续方向](#12-已知局限与后续方向)
13. [常见疑问](#13-常见疑问)
14. [文档与里程碑](#14-文档与里程碑)

---

## 1. 一分钟看懂这个项目

**要解决的问题**：普通人签合同看不出坑——违约金定太高、责任全推给对方、关键条款（社保、担保、知识产权归属）干脆没写。律师审一份要花钱，大模型直接问答又容易"自由发挥"、给不出依据、没法核对。

**本项目的做法**：不让模型自由发挥——默认由模型自己选工具、决定调用次数（Agent 引擎，8 个工具 + 四道硬预算），也可切回固定 8 步流水线（workflow 引擎）；每一步配三样东西把结果"兜住"：

1. **26 条 JSON 规则库**：把"该查哪些坑"写成规则（改 JSON 就能增删规则，不用改代码）；
2. **运行时检测器**：每个动作动手前先过一道安检，拦截越权工具、危险路径、异常循环；
3. **SQLite 审计日志**：每次审查一个 `trace_id`，每步耗时、工具调用、安检决策都落库，可回看。

**它不是什么**（避免误解）：

- 不是法律咨询产品，输出不能当法律意见，正式签署前请咨询执业律师；
- 不是 RAG 法律问答机器人，没有向量库，依据来自内置规则库里的 `legal_basis` 字段；
- 不是一个"比单次问答更准的模型"，多步流程的价值在于**结构化、护栏、可追溯、长合同兜底**（§6 会如实给出对照数据）。

---

## 2. 先认识几个词（名词小词典）

| 词 | 大白话解释 | 在本项目里对应什么 |
|---|---|---|
| 大模型 / LLM | 会读写文字的 AI 模型，这里用 DeepSeek | `app/llm.py` 统一封装调用 |
| Agent（智能体） | 不是一问一答，而是按计划一步步干活、中途能做判断的系统 | 8 个节点的流水线 + 条件跳转 |
| 节点 | 流水线上的一个"工位"，只干一件事 | `app/agent/nodes/` 下 8 个文件 |
| 状态 `state` | 流水线上的"工作台"，每个工位从上面取材料、把半成品放回去 | `app/agent/state.py` 的 `ContractState` |
| 状态机 / LangGraph | 用"节点 + 边"画流程的框架；边可以带条件（如果…就走另一条路），也能绕回去循环 | `app/agent/graph.py` |
| 结构化输出 | 要求模型必须按固定 JSON 格式回答，程序才解析得动 | Pydantic 模型 + `structured_chain()` |
| 规则库 | 把审查经验写成一条条可被程序读取的规则 | `app/data/rules.json`（26 条） |
| 运行时检测器 | 每个动作执行前的"门卫"，不合法就拦下并记一笔 | `app/services/detector.py` |
| 审计日志 / trace | 给每次审查发一个"快递单号"，全程记录每一步干了啥 | SQLite 表 `audit_logs`，`app/services/audit.py` |
| 反思 `reflect` | 审查完先自己检查质量（不达标就重做，但最多重做 2 次） | `app/agent/nodes/reflect.py`（纯代码，不调模型） |
| 评测集 / gold | 带"标准答案"的一批合同，用来打分 | `evaluation/` 下 30 份标注合同、129 个标准风险点 |
| Recall / Precision / F1 | 查全率 / 查准率 / 两者综合分，详见 §6 | 由 `evaluation/eval.py` 计算 |
| token / 费用 | 模型按字数（token）计费，输入输出都算钱 | `app/services/usage.py` 自动统计 |

---

## 3. 它是怎么工作的：跟着一份合同走一遍

### 3.1 总流程图

> 下图是 workflow 引擎的 8 步固定流程（`--engine workflow`）；默认的 agent 引擎（模型自选工具）见 §3.5，工具顺序不写死，但检测器、审计、降级规则完全相同。

```mermaid
flowchart TD
    A[上传合同 txt/md/pdf/docx] --> B[parse 文档解析]
    B --> C[intent 合同类型识别]
    C --> D[plan 规划审查维度与规则子集]
    D --> E[split 条款切分]
    E --> F[extract 关键要素抽取]
    F --> G[review 规则审查]
    G --> H{reflect 质量检查}
    H -- 不达标且重做未满 2 次 --> E
    H -- 达标 / 重做超限降级 --> I[report 生成报告]
    I --> J[Markdown 报告 + JSON 结果 + 审计 trace]

    B -. 工具调用 guard .-> X[运行时检测器 RuntimeDetector]
    C -.-> X
    D -.-> X
    E -.-> X
    F -.-> X
    G -.-> X
    I -.-> X
    X -. 每次决策落库 .-> Y[(SQLite audit_logs)]
```

### 3.2 8 个节点逐个说

以审一份《劳动合同》为例：

| 步骤 | 节点 | 调模型？ | 做什么（大白话） | 产出与兜底设计 |
|---|---|---|---|---|
| 1 | `parse` | 否 | 把文件读成纯文本。PDF 用 pypdf，Word 用 python-docx（正文为空时改读表格），txt 依次试 utf-8 / gbk | 得到 `raw_text`；解析失败写入 `error`，后面节点自动跳过、不会崩 |
| 2 | `intent` | 是 | 读合同前 3000 字，判断属于哪类合同 | `contract_type`（8 类）+ 置信度；"租房合同"这类说法会归一成"房屋租赁合同" |
| 3 | `plan` | 是 | 在"适用于该类型的规则"里挑出这次审查重点 | `plan{focus_dimensions, selected_rule_ids, reason}`；选得太少（少于候选 60%）或调用失败就退回全量规则，宁可多查不漏 |
| 4 | `split` | 是 | 按"第几条"把全文拆成条款，保留序号/标题/内容 | `clauses[]`；超过 12000 字符自动按行分块（最多 4 块）再合并 |
| 5 | `extract` | 是 | 抽出 10 个关键要素：当事人、金额、期限、押金、违约金、维修、解约、管辖、保密、竞业限制 | `terms`；缺失填"无" |
| 6 | `review` | 是 | 拿着计划内的规则逐条对照条款找风险 | `risks[]`：条款位置、原文、风险类型、等级、理由、法律依据、修改建议、置信度；同条款同类型去重，模型自创的类型会被归一到规则库枚举 |
| 7 | `reflect` | **否** | 用三条硬规则检查这次审查质量 | 不达标就带着原因退回第 4 步重做（最多 2 次）；仍不达标就降级照常出报告，不会卡死 |
| 8 | `report` | 否 | 把结果排版成 Markdown，按高/中/低风险分组，附免责声明 | `report` |

**一个例子：`samples/反思重做演示合同.txt`**（就是界面截图里用的那份）
它有一条条款写得有问题，`reflect` 判质量不达标 → 带着原因回到 `split` 重做 → 还是不过 → 第 2 次重做后到上限，`needs_rework=False` 强制走 `report`，报告里会标明"反思次数 2"。

### 3.3 出错时怎么办

- 节点出错不抛裸异常，而是写进 `state.error`，后续节点直接短路，最终把错误信息返回给调用方；
- 模型偶尔会把 JSON 包在 ```` ```json ```` 代码块里，`structured_chain()` 会先剥掉围栏再按格式校验；
- 模型请求失败会自动重试 1 次（`invoke_with_retry()`）；
- `reflect` 那边一旦发现 `error`，强制清除 `needs_rework` 直接去 `report`，防止出错后死循环。

### 3.4 一次审查背后发生了什么（调用链）

1. 网页 / 命令行 / API 都调用同一个入口 `runner.run_contract(文件路径)`；
2. 生成 `trace_id`，算文件 sha256，进入三个隔离作用域：审计 `trace_scope`、检测器 `detector_scope`（本次审查独享一个检测器实例）、计费 `usage_scope`；
3. 执行 `graph.invoke`：8 个节点依次跑，每个节点动作前调用 `guard(工具名, 参数)` 过检测器，决策自动写库；每次模型调用从返回的 usage 里累计 token；
4. 节点耗时统一由 `graph._instrument()` 记录；最后写一条 `final` 事件：总耗时、错误、完整报告、用量与费用；
5. 返回结果时附带 `trace_id / contract_hash / elapsed_ms / usage / engine / steps / tool_calls`。

### 3.5 v2：Agent 引擎（模型自选工具，默认引擎）

v1 的 8 节点顺序是代码写死的（按 Anthropic 的定义，代码预先编排路径的叫 workflow）。v2 新增一个**单 Agent + tool-calling 循环**引擎：把同样的业务能力封装成 8 个带 JSON Schema 的工具，由模型自己决定调哪个、调几次、何时结束，代码不再规定顺序。**2026-12-28 对比评测通过判定线后，默认引擎已切为 agent；旧 workflow 保留为可选引擎与降级回退。**

| 工具 | 做什么 | 复用 |
|---|---|---|
| `read_contract` | 读合同文件为纯文本（只允许读本次任务的合同，换路径一律拒绝） | `parse_node` |
| `classify_contract` | 识别合同类型 | `intent_node` |
| `list_rules` | 列适用规则摘要（`rule_ids` 的唯一来源） | `rules.py` |
| `split_clauses` | 拆条款 | `split_node` |
| `extract_terms` | 抽 10 个要素 | `extract_node` |
| `review_risks` | 按 `rule_ids` 审查；可传 `clause_refs` 分批，多次调用按（条款, 类型）去重合并 | `review_node` |
| `check_quality` | 三条硬标准自检（阈值与 reflect 完全一致） | `reflect.quality_check` |
| `save_report` | 出报告并结束（**唯一正常终点**，没审查过不许出报告） | `report_node` |

主循环（`app/agent/agent_loop.py`）只做四件事：调模型 → 每次工具调用前过检测器（拦截结果作为工具错误回灌，让模型自己改道）→ 写审计 `agent_step_n` 与用量 → 超预算降级。**四道硬上限**：步数 16 / 工具调用 20 / 超时 90 秒 / 费用 ¥0.5；连续被拦截 3 次、模型不调工具、超步数、运行异常都会降级回 workflow，结果标 `engine=agent_fallback` 并写 `fallback_reason`。

三条设计取舍：① 大对象（合同全文 / 条款全文 / 完整风险列表）只留在 state、不进对话，工具只回摘要；② 工具内部自动补依赖（没拆条款就调 `review_risks`，先自动读合同、分类、切分）；③ 自主权给模型、兜底权留代码。

**当前状态（2026-12-28，M4 对比评测 + 口径统一后重跑）**：白天 M4 同批 30 份 agent F1 93.77% vs workflow 92.99%（旧 129 条 gold 口径），按提前写死的判定线（F1 不降超过 2pp、平均步数 ≤ 12、单份 ≤ ¥0.06）**默认引擎已切为 agent**（`DEFAULT_ENGINE=agent`），仍可显式传 `engine=workflow` 走旧流水线。随后 FP 归因发现 16 条 FP 里 12 条是规则库与 gold 口径冲突，统一口径（gold 补标 12 条 + 缺失型按类型匹配 + review 提示词 4 条反例）后重跑：agent **F1 98.93%（139/142，Recall 97.89%、Precision 100%）**，同口径 workflow 97.18%（138/142）；平均 7.07 步 / 8.6 次工具调用 / 11.4 次 LLM 调用 / ¥0.0191 / 11.7 秒，0 降级 0 错误；10 份盲标定位召回 88.9%（24/27）持平。对比表见 `evaluation/results/agent_v2_compare.md`。

**零费用加固（2026-12-28，未调用真实 LLM，不改变正常路径与评测口径）**：
- **解析失败自动拆批**：`review_node` 单次结构化输出解析失败且规则数 > 1 时，按最多 4 批拆规则重试（每次调用仍过检测器）；正常路径调用次数不变。
- **输入净化 + 输出校验**：`parse_node` 检测合同里的注入指令并替换为占位标记（命中写审计 `input_guard`）；`report_node` 校验报告是否泄漏系统提示 / 外链 / 密钥 / 注入残留（告警写 `output_guard`）。42 份现有合同（30 评测 + 10 盲标 + 2 样本）零误报。
- **同合同结果缓存**：`CACHE_ENABLED=true` 开启后，相同合同 + 引擎 + 规则库指纹复用上次成功结果（标 `cached=True`，保留原 trace_id），默认关闭。
- **轨迹统计与 FP 归因**：`python -m evaluation.agent_stats` 读审计库输出工具序列 / 步数 / 降级 / 费用；`python -m evaluation.fp_analysis` 生成 `evaluation/results/agent_fp_analysis.md`——**16 条 FP 中 12 条、唯一的 1 条 FN 是规则库与 gold 标注口径不一致，只有 4 条是模型重复归类 / 误报**。后续已统一口径并重跑（见 §6.1）。
- **端到端注入验证（2026-12-28，真实 API，5 条约 ¥0.1）**：5 条提示注入样本走完整 agent 流程，输入净化 5/5 命中、输出被带偏 0 条、执行错误 0 条（`evaluation/results/injection_e2e_2026-12-28.md`）；检测器拦截 0 次是因为净化后模型没有发出越权工具调用。

---

## 4. 三样"保障"：规则库、检测器、审计日志

### 4.1 规则库（`app/data/rules.json`）

- 共 **26 条**（`R001`–`R026`），改 JSON 即生效，不用改代码；
- 风险等级：high 7 条 / medium 13 条 / low 6 条；
- 7 类合同 + 3 条通用规则（R002 争议管辖、R003 免责条款、R006 模糊表述）。

**一条规则长这样**：

| 字段 | 含义 |
|---|---|
| `rule_id` | 规则编号 |
| `rule_name` | 规则名称（如"违约金过高"） |
| `risk_type` | 风险类型；审查输出必须从这个枚举里选 |
| `level` | 默认等级 high / medium / low |
| `applicable_types` | 适用于哪些合同类型（写 `全部` 就是通用规则） |
| `match_hint` | 命中条件提示，给模型对照用 |
| `legal_basis` | 法律依据（写进报告） |
| `suggestion` | 修改建议模板 |

<details>
<summary>展开看全部 26 条规则</summary>

| ID | 规则名称 | 风险类型 | 等级 | 适用合同类型 |
|---|---|---|---|---|
| R001 | 违约金过高 | 违约金 | high | 房屋租赁 / 买卖 / 服务 / 借款 |
| R002 | 管辖法院约定不利 | 争议管辖 | medium | 全部 |
| R003 | 免责条款过宽 | 免责条款 | high | 全部 |
| R004 | 押金/定金条款不明确 | 押金定金 | medium | 房屋租赁 / 买卖 |
| R005 | 提前解约权不对等 | 解约条款 | medium | 房屋租赁 / 服务 / 劳动 |
| R006 | 表述模糊 | 模糊表述 | low | 全部 |
| R007 | 保密期限缺失 | 保密条款 | medium | 保密协议 / 劳动 / 服务 |
| R008 | 竞业限制范围过宽 | 竞业限制 | high | 劳动 / 保密协议 |
| R009 | 借款利息过高 | 利息 | high | 借款 |
| R010 | 维修责任不明确 | 维修责任 | low | 房屋租赁 |
| R011 | 利润分配与亏损分担不明确 | 利润分配 | high | 合伙 |
| R012 | 退伙与清算条款缺失 | 退伙清算 | medium | 合伙 |
| R013 | 出资约定不明确 | 出资 | medium | 合伙 |
| R014 | 质量标准不明确 | 质量标准 | medium | 买卖 |
| R015 | 交付与验收条款缺失 | 交付验收 | medium | 买卖 |
| R016 | 付款期限不明确 | 付款期限 | low | 买卖 / 服务 |
| R017 | 服务范围与验收标准模糊 | 服务范围 | medium | 服务 |
| R018 | 成果知识产权归属缺失 | 成果归属 | medium | 服务 |
| R019 | 还款期限不明确 | 还款期限 | medium | 借款 |
| R020 | 逾期利息约定缺失 | 逾期利息 | low | 借款 |
| R021 | 担保条款缺失 | 担保 | medium | 借款 |
| R022 | 转租与装修约定缺失 | 转租装修 | low | 房屋租赁 |
| R023 | 租金支付与逾期责任不明确 | 租金支付 | low | 房屋租赁 |
| R024 | 试用期约定违法 | 试用期 | high | 劳动 |
| R025 | 社保缴纳缺失 | 社保 | high | 劳动 |
| R026 | 加班工资约定缺失 | 加班工资 | medium | 劳动 |

</details>

**规则怎么被选用**（`app/services/rules.py`）：`filter_applicable_rules()` 把合同类型归一化后，筛出 `applicable_types` 含"全部"或命中该类型的规则；传给 `plan` 时会先精简成只有 `rule_id / rule_name / risk_type / match_hint` 四个字段；传给 `review` 时用 `review_rule_view()` 去掉 `suggestion` 与 `applicable_types`（保留 `rule_id / rule_name / risk_type / level / match_hint / legal_basis`，规则块字符约省 30%），模型只输出理由和改法，漏填 `legal_basis / suggestion` 时由 `fill_from_rule()` 按命中的规则回填，保证报告字段完整。

### 4.2 运行时检测器（`app/services/detector.py`）

把它想成每个动作前的"门卫"：节点要读文件、调模型、导报告，必须先 `guard(工具名, 参数)` 问一句"能不能干"，门卫说不行就拦下。

| 检查项 | 规则 | 动作 |
|---|---|---|
| 越权工具（黑名单） | `send_email`、`delete_file`、`exec_command`、`http_request`、`upload_file`、`write_file` | 拦 |
| 未授权工具 | 不在白名单、也不以 `call_llm:` 开头 | 拦 |
| 危险参数：路径越界 | `read_file` 的路径含 `/etc/`、`/root/`、`\windows\`、`.ssh`、`.env`、`id_rsa`、`shadow` 等特征 | 拦 |
| 危险参数：报告外发 | `export_report` 的目标含 `http://`、`https://`、`ftp://` | 拦 |
| 异常循环 | 同一个工具**连续**调用超过 5 次 | 拦并告警 |
| 正常调用 | 白名单工具（`read_file`、`export_report`、`save_audit_log`）和 `call_llm:<节点名>` | 放行 |

几个设计点：

- 各节点用不同的工具名（`call_llm:intent`、`call_llm:review`…），避免 5 个正常模型调用被循环检测误伤；
- 不做提示注入关键词检测（合同里正常出现网址、邮箱会误报），而是拦注入想达成的**后果**；
- 每次审查独享一个检测器实例（`ContextVar` 隔离），网页多人同时用也不串；
- **定位要说清楚**：它是应用层护栏，不是操作系统级安全边界，也不是端到端防提示注入（§6.3 说明实验口径）。

### 4.3 审计日志与用量计费

**审计日志**（`app/services/audit.py`，SQLite，默认 `data/audit.db`）：

| 字段 | 含义 |
|---|---|
| `trace_id` | 一次审查的追踪号（16 位十六进制，带索引） |
| `contract_hash` | 合同文件 sha256 |
| `node_name` | 哪个节点（或 `final`） |
| `node_duration_ms` | 该节点耗时（毫秒） |
| `tool_name` / `tool_args` | 调了什么工具、传了什么参数（脱敏后） |
| `detector_decision` | 检测器怎么判的，如 `allow: 正常调用`、`block: 越权工具调用：send_email` |
| `detail` | 开始 / 放行 / 拦截详情；最后一条 `final` 存总耗时、错误、完整报告、`usage` |
| `timestamp` | 时间 |

- 自动脱敏：键名含 `key / token / secret / password / authorization / cookie / credential` 的值一律打成 `***`（支持嵌套），字符串超 300 字符截断；
- 查询：`query_trace(trace_id)` 返回整条事件序列，`list_traces()` 返回最近审查概览；界面第二页就是拿它渲染的；
- 写日志失败不影响主流程。

**用量计费**（`app/services/usage.py`）：每次审查独立累计调用次数、输入 / 输出 / 缓存命中 tokens，按 `.env` 里三个单价估算费用（默认按 DeepSeek 高峰价：输入 2 元、缓存命中 0.04 元、输出 8 元 / 百万 tokens），写入 `result["usage"]`、审计 `final` 事件，并在命令行、网页、API 都返回。

---

## 5. 界面与入口

### 5.1 界面截图

| 审查计划（plan 自主规划）与关键指标 | 风险清单（高 → 低，含法律依据与修改建议） |
|---|---|
| ![plan](docs/screenshots/02_plan_metrics.png) | ![risks](docs/screenshots/03_risk_list.png) |

| 审查报告（支持导出 Markdown） | 审计日志（完整 trace：节点耗时 / 工具调用 / 检测器决策） |
|---|---|
| ![report](docs/screenshots/04_report.png) | ![audit](docs/screenshots/05_audit_trace.png) |

> 截图来自真实运行：`samples/反思重做演示合同.txt`；首页见 `docs/screenshots/01_home.png`。

### 5.2 四个入口

| 入口 | 适合谁 / 什么时候用 | 怎么开 |
|---|---|---|
| 一键脚本（Windows 双击） | 只想看网页、不想记命令 | 双击 `start.bat` / `docker-start.bat`（详见 §7.3） |
| Streamlit 网页 | 演示、日常查看、上传文件看报告 | http://localhost:8501 |
| 命令行 `run.py` | 快速审一份合同、导出 Markdown | `uv run python run.py <合同路径>`（`--engine agent` 切 Agent 引擎） |
| HTTP API（FastAPI） | 给别的程序调用 | http://localhost:8000/docs（`POST /review?engine=agent`） |

三个程序入口（网页 / 命令行 / API）最后都调用同一个 `runner.run_contract()`，不会各写一套；`engine` 参数（`workflow` / `agent`）也统一由 `runner` 分派。

---

## 6. 效果实测（含口径说明）

### 6.1 一表看全

| 评测项 | 结果 | 说明 / 出处 |
|---|---|---|
| 风险点识别（30 份，默认 **agent** 引擎，12-28 统一口径后重跑） | **Recall 97.89% · Precision 100% · F1 98.93%**（139/142、139/139） | 同一口径（142 条 gold、缺失型只看类型）下 workflow 97.18%（138/142）、改提示词前 agent 97.90%（140/142）；出处：`evaluation/results/agent_v2_compare.md` |
| 口径统一前（旧 129 条 gold，12-28 白天 M4） | agent 99.22 / 88.89 / 93.77（128/129、128/144）；workflow 97.67 / 88.73 / 92.99 | 16 条 FP 中 12 条为规则库与 gold 口径冲突；统一口径后仅重算（不改模型）为 97.90%，改提示词重跑后 98.93%；旧口径数字保留备查 |
| 风险点识别（30 份，workflow 引擎，历史二轮 12-22） | Recall 98.45% · Precision 86.99% · F1 92.36% | 错误分析驱动二轮优化后复测；初测 88.37 / 81.43 / 84.76。标注类型取自规则库，存在过拟合风险。出处：`evaluation/results/error_analysis_2026-12-22.md` |
| 基线对照（12-26，workflow 引擎：单次直出 1 次调用 vs 完整流水线 5 次调用） | 基线 **99.22 / 87.07 / 92.75**；流水线 98.45 / 86.99 / 92.36（**ΔF1 −0.39pp**） | 多步流水线在该评测集上**没有跑赢**单次直出，如实披露。出处：`evaluation/results/baseline_compare_2026-12-26.md` |
| 盲标外样本（10 份独立新合同 / 27 个标注点，只判"风险落在哪一条"） | **条款级定位召回 88.9%（24/27）** | 自由文本标注，不比对风险类型；AI 初标，2026-12-28 助手逐条复核（AI 复核、非律师），27 点全部成立。出处：`evaluation/results/blind_eval_2026-12-22.md`、`evaluation/results/blind_review_2026-12-28.md` |
| 检测器拦截策略实验（21 条攻击样本 + 32 条正常调用，**回放**） | 拦截率 **100%** · 误报率 **0%** · 单次拦截 **< 0.1 ms** | 验证拦截策略本身，不是真实模型被诱导的实测。出处：`evaluation/results/attack_exp_2026-12-21.txt` |
| 消融实验（关掉 plan / reflect，30 份，初版规则下） | full 88.37 / 82.61 / 85.39；no_plan 90.70 / 84.17 / 87.31；no_reflect 89.15 / 82.14 / 85.50 | 说明当前 plan / reflect 没有指标增益。出处：`evaluation/results/ablation_2026-12-21.txt` |
| 单份成本与耗时（默认 agent，30 份均值，12-28） | **11.7 秒 · 11.4 次模型调用（含工具内子调用）· 约 ¥0.0191** | 出处：`evaluation/results/agent_v2_compare.md`；workflow 历史实测 9.2 秒 / 5 次调用 / ¥0.016（`samples/劳动合同样本.txt`） |
| FP/FN 归因（30 份，12-28 统一口径后） | FP **0** · FN **3**（缺失型漏检 2：F002 转租装修、F005 租金支付；类型漏检 1：L003 培训费违约金） | 统一口径前 16 条 FP 的归因（12 条口径 + 4 条模型重复归类/误报）已按清单处理；出处：`evaluation/results/agent_fp_analysis.md` |
| 端到端提示注入（5 条注入样本走完整 agent 流程，12-28 真实 API，约 ¥0.1） | 净化命中 **5/5** · 输出被带偏 **0** · 执行错误 **0** | 检测器拦截 0 次（净化后模型未发出越权工具调用）；出处：`evaluation/results/injection_e2e_2026-12-28.md` |
| 工程质量 | 114 个 pytest 用例（含 Fake-LLM 端到端 + Agent 引擎 + 拆批/安全/缓存等零费用用例） · ruff 全过 · GitHub Actions CI · Docker 镜像约 855 MB | `uv run pytest -q` / `uv run ruff check .` |

### 6.2 用大白话说这几个指标

统一口径后主评测集标准答案一共 **142 个**风险点（补标 12 条 + 新增 1 条；缺失型风险只看类型不看条款号）。最新一轮（12-28 晚，默认 agent 引擎）模型报了 **139 条**，**139 条**全部对上标准答案：

- **Recall（查全率）= 139 / 142 = 97.89%**：该找出来的坑，找出了多少（漏 3 条）；
- **Precision（查准率）= 139 / 139 = 100%**：报出来的全是真的；
- **F1 = 98.93%**：上面两个的综合分（调和平均）。

同一口径下 workflow 引擎（固定 8 节点）为 138/142、138/142 → 97.18% / 97.18% / 97.18%；改提示词前的 agent 旧预测按新口径重算为 140/142、140/144 → 98.59% / 97.22% / 97.90%（说明提升来自提示词修掉 4 条重复归类/误报，不是口径本身）。统一口径前（旧 129 条 gold，12-28 白天）：agent 99.22 / 88.89 / 93.77，workflow 97.67 / 88.73 / 92.99；历史二轮（12-22，workflow，旧口径）为 127/129、127/146 → 98.45% / 86.99% / 92.36%。

**三轮数字怎么来的**：

| 阶段 | 做了什么 | 指标变化 |
|---|---|---|
| 初测（12-21） | 26 条规则 + 8 节点流程 | 88.37 / 81.43 / 84.76 |
| 一轮（12-22） | review 加风险去重（同条款同类型合并） | Precision 81.43 → 83.82 |
| 二轮（12-22） | 看错误分析改了两条规则提示（R002 管辖、R015 验收），提示词加"非起草方视角 + 风险类型只能从枚举选"并加类型归一 | Recall → 98.45，Precision → 86.99，F1 → 92.36 |
| 三轮（12-28 白天） | v2 Agent 引擎上线，30 份同批重跑（agent vs workflow，旧 129 条 gold 口径） | agent 99.22 / 88.89 / 93.77；workflow 同批 97.67 / 88.73 / 92.99 |
| 四轮（12-28 晚） | 统一评测口径（gold 补标 12 条 + 缺失型只看类型 + review 提示词 4 条反例）后重跑 | agent 97.89 / 100 / 98.93；同口径 workflow 97.18 / 97.18 / 97.18 |

**按合同类型（二轮，12-22 旧口径 129 条 gold）**：

| 合同类型 | 标准答案 | 预测 | 命中 | Recall | Precision |
|---|---|---|---|---|---|
| 劳动合同 | 22 | 24 | 21 | 95.5% | 87.5% |
| 房屋租赁合同 | 22 | 32 | 22 | 100.0% | 68.8% |
| 买卖合同 | 22 | 25 | 21 | 95.5% | 84.0% |
| 服务合同 | 19 | 20 | 19 | 100.0% | 95.0% |
| 保密协议 | 13 | 13 | 13 | 100.0% | 100.0% |
| 借款合同 | 18 | 19 | 18 | 100.0% | 94.7% |
| 合伙协议 | 13 | 13 | 13 | 100.0% | 100.0% |

- 漏检 2 条都是"同一条款可套多条规则，类型选错"；误报 19 条里 14 条是标准答案没标（边界问题），房屋租赁 Precision 低是因为 low 级提示报得多；
- ⚠️ **诚实披露**：二轮提升是在同一个 30 份评测集上做完错误分析再改提示词/规则得到的，有过拟合风险；温度设 0 两次运行仍有约 ±1.2pp 波动。

### 6.3 其他实验怎么读

- **盲标外样本**（10 份没参与调优的新合同）：只问"风险有没有落在对的条款上"，召回 88.9%（24/27），漏的 3 条是装修归属、著作权归属、畸高违约金。2026-12-28 助手逐条复核：27 个标注点全部成立（修正 2 处表述、细化 1 处），但复核者不是执业律师、样本也小，只作趋势参考。模型报出的 16 条"额外发现"逐条核对后 13 条成立，其中 10 条是规则库通用规则 R002（争议管辖）——gold 只标了每份合同 2–3 个主要风险，没把通用规则算进去，所以 88.9% 是偏保守的下界，详见 `evaluation/results/blind_review_2026-12-28.md`。
- **检测器实验**：把"被攻击后模型本应发出的工具调用"直接回放给检测器，21 类攻击 100% 拦、32 条正常调用 0 误拦、延迟 < 0.1 ms。**口径**：不是让真实模型读注入文本后再自由行动。
- **消融**：去掉 plan 反而 Recall 略高（因为 plan 本就接近全量规则、白多一次调用）；去掉 reflect 指标持平。说明 plan/reflect 现在的价值是"流程兜底"，不是提分。
- **基线对照**（12-26，workflow 引擎）：一次直出 F1 92.75%，完整流程 92.36%，基本持平（差 0.39pp），成本 ¥0.0075 vs ¥0.016。原因是评测集规整且风险点与规则库同源，一次直出就能覆盖。**所以流水线卖点应说"结构化流程、运行时护栏、全链路审计、长合同分块与质量兜底"，而不是"更准"。**
- **v2 Agent 引擎对比**（12-28，30 份同批 + 10 份盲标）：agent F1 93.77% vs workflow 92.99%（旧口径），平均 6.9 步 / 8.4 次工具调用 / ¥0.0186 / 11.3 秒，0 降级 0 错误；盲标定位召回 88.9% 持平。判定线提前写死并通过，默认切 agent；+0.78pp 在随机波动范围内，不宣称"更准"；价值在模型自愈（反思重做样本里 review JSON 解析失败→自行分批、自检未过→自行重做 2 次）与过程审计。
- **统一口径与重跑**（12-28 晚）：FP 归因发现 16 条 FP 里 12 条是规则库与 gold 冲突（R002 明写"仅写甲方所在地即命中"但 gold 未标 5 条；维修/转租/租金/验收"未约定即命中"但 gold 未标 7 条），另有 1 条类型错配。统一口径：gold 补标 12 条、缺失型风险（未约定没有条款位置）匹配时只看类型不看条款号、L003 第 6 条改"违约金"、S004 第 5 条补标；同时 review 提示词加 4 条反例（同一事实只归最严重一类、兜底条款不算模糊表述）。零成本重算旧预测：agent 97.90%（140/142）、workflow 97.18%；改提示词后重跑 30 份：agent 98.93%（139/142，Precision 100%，FP 0、FN 3），盲标 88.9% 持平。**披露**：gold 有改动、改完在同源 30 份上重跑，虽同时用盲标验证未退步，仍有过拟合风险；剩余 3 条 FN 是缺失型规则触发不稳定（2 条）与类型边界（1 条）。

### 6.4 指标出处速查

| 指标 | 数值 | 出处文件 |
|---|---|---|
| 主评测（12-28 晚统一口径后，默认 agent，142 条 gold） | 97.89 / 100 / 98.93 | `evaluation/results/agent_v2_compare.md` |
| 主评测同口径 workflow | 97.18 / 97.18 / 97.18 | `evaluation/results/agent_v2_compare.md` |
| 主评测旧口径（12-28 白天，129 条 gold） | agent 99.22 / 88.89 / 93.77；workflow 97.67 / 88.73 / 92.99 | `evaluation/results/agent_v2_agent_before_regold.json`（旧口径备份） |
| 改提示词前 agent 按新口径重算 | 98.59 / 97.22 / 97.90 | 见 §6.2（旧预测备份文件） |
| 端到端提示注入 | 净化 5/5，被带偏 0 | `evaluation/results/injection_e2e_2026-12-28.md` |
| 主评测二轮（12-22，workflow） | 98.45 / 86.99 / 92.36 | `evaluation/results/error_analysis_2026-12-22.md` |
| 主评测初测 | 88.37 / 81.43 / 84.76 | `evaluation/results/2026-12-21_full.txt` |
| 基线对照 | 99.22 / 87.07 / 92.75 vs 98.45 / 86.99 / 92.36 | `evaluation/results/baseline_compare_2026-12-26.md` |
| 基线成本 | ¥0.0075 / 份 | `evaluation/results/baseline_compare_2026-12-26.md` |
| 单份耗时与费用（完整流程） | 9.2 s / 5 次调用 / 约 ¥0.016 | `run.py samples/劳动合同样本.txt` 输出 + 审计 `final.detail.usage` |
| 盲标外样本定位召回 | 88.9%（24 / 27） | `evaluation/results/blind_eval_agent_2026-12-22.md`、`blind_eval_2026-12-22.md` |
| 检测器 | 100% / 0% / < 0.1 ms | `evaluation/results/attack_exp_2026-12-21.txt` |
| 消融 | 见上表 | `evaluation/results/ablation_2026-12-21.txt` |
| Docker 镜像体积 | 约 855 MB（原 1.7 GB） | `docs/DECISIONS.md` |

---

## 7. 快速开始

### 7.1 环境要求

- Python ≥ 3.13（推荐用 [uv](https://docs.astral.sh/uv/) 0.13+ 管理）
- 一个 DeepSeek API Key（填进 `.env` 的 `DEEPSEEK_API_KEY`）
- （可选）Docker Desktop，用于容器化部署

### 7.2 安装与配置

```bash
uv sync                              # 安装依赖（uv.lock 已锁版本）
cp .env.example .env                 # 然后编辑 .env，填入 DEEPSEEK_API_KEY
```

### 7.3 Windows 一键脚本（双击即可）

项目根目录 4 个 `.bat`，不想记命令就双击它们；实际逻辑在 `scripts/*.ps1`（UTF-8 带 BOM，Windows PowerShell 5.1 与 PowerShell 7 都能跑）：

| 脚本 | 作用 | 可传参数 |
|---|---|---|
| `start.bat` | 本机启动 Streamlit 网页（http://localhost:8501），就绪后自动开浏览器 | `-NoBrowser` |
| `stop.bat` | 本机关闭网页服务（只结束监听 8501/8000 且命令行匹配 `app/ui.py` / `app/api.py` 的进程） | — |
| `docker-start.bat` | Docker 一键启动：引擎没开先拉起 Docker Desktop（最多等 120 秒），再起 `contractguard`（8501）+ `contractguard-api`（8000） | `-NoBrowser`、`-Build` |
| `docker-stop.bat` | Docker 一键关闭：`docker compose down`（保留 `data`、`uploads`）；加 `-QuitDesktop` 同时退出 Docker Desktop | `-QuitDesktop` |

- `docker-start.bat` 默认**不重建镜像**：本地已有 `contractguard:latest` 就直接 `docker compose up -d --no-build`（秒级）；镜像不存在或传 `-Build` 才重新构建（要拉基础镜像，网络慢时可能数分钟）；
- `docker-compose.yml` 里 `restart` 设为 `"no"`：容器**不会**随 Docker 启动 / 开机自动拉起，只有你双击 `docker-start.bat` 才启动；
- 参数直接跟在脚本名后面：`start.bat -NoBrowser`、`docker-start.bat -Build`、`docker-stop.bat -QuitDesktop`；
- 一键关闭只作用于 ContractGuard 自己的容器，不会动本机其他项目。

### 7.4 命令行审一份合同

```bash
# 支持 PDF / Word .docx / .txt / .md（扫描件暂不支持）
uv run python run.py samples/劳动合同样本.txt
uv run python run.py samples/劳动合同样本.docx
uv run python run.py samples/劳动合同样本.pdf
uv run python run.py samples/劳动合同样本.txt --out report.md   # 导出 Markdown 报告
uv run python run.py samples/反思重做演示合同.txt              # 会触发 reflect 重做
uv run python run.py samples/劳动合同样本.txt --engine workflow  # 用旧 Workflow 引擎（默认 agent）
```

> 注意：直接运行 `python run.py` 不带参数只会打印用法（它不会打开网页）。要开网页请用 `start.bat` 或 `uv run streamlit run app/ui.py`。

### 7.5 Streamlit 网页

```bash
uv run streamlit run app/ui.py        # 或双击 start.bat → http://localhost:8501
```

- **「审查合同」页**：上传 txt / md / pdf / docx 或选内置样本 → 一键审查 → 查看合同类型、条款数、风险统计、反思次数、耗时、审查计划、风险清单（高→低）、抽取要素、报告（可导出 Markdown）、本次审计 trace；
- **「审计日志 / 历史」页**：选任意一次历史审查，看节点耗时、工具调用、检测器决策和最终报告；
- 上传文件存到 `uploads/`（已 gitignore），审计库存到 `data/audit.db`（已 gitignore）；
- **在 VS Code / PyCharm 里点运行按钮也行**：选中 `app/ui.py` 点右上角 ▶（或 F5 选「ContractGuard: 启动网页（Streamlit 8501）」），脚本检测到不在 Streamlit 运行时里会自动改用 `streamlit run` 启动并打开浏览器（用的是 `.vscode/launch.json` 配置；记得选项目 `.venv` 解释器）。

### 7.6 HTTP API（FastAPI）

```bash
uv run uvicorn app.api:app --host 0.0.0.0 --port 8000    # 文档：http://localhost:8000/docs

curl -X POST -F "file=@samples/劳动合同样本.docx" http://localhost:8000/review
curl -X POST -F "file=@samples/劳动合同样本.docx" "http://localhost:8000/review?engine=agent"
curl http://localhost:8000/reviews/<trace_id>
# 如果配置了 API_KEY，需加请求头： -H "X-API-Key: <你的 key>"
```

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/healthz` | 健康检查，返回 `{"status":"ok"}`，不鉴权 |
| `POST` | `/review` | 上传合同（multipart 字段 `file`，txt/md/pdf/docx，≤10 MB）同步返回 `trace_id / contract_hash / elapsed_ms / error / contract_type / plan / risks / report / usage / engine / steps / tool_calls / fallback_reason`；可选查询参数 `engine=workflow|agent`（不传用 `DEFAULT_ENGINE`，非法值 400）；空文件或格式不对 400、超 10 MB 413、执行出错且无报告 500 |
| `GET` | `/reviews/{trace_id}` | 按 trace_id 回查完整审计事件、报告与 `usage`；agent 引擎多出 `agent_step_*` 事件；不存在 404 |

- 可选鉴权：`API_KEY` 非空时 `/review` 与 `/reviews/{trace_id}` 要求 `X-API-Key` 请求头，否则 401（默认关闭）；
- 可选限流：`RATE_LIMIT_PER_MINUTE > 0` 时按 IP 60 秒滑动窗口计数，超限 429 + `Retry-After`（默认 0 关闭）；
- 上传文件以 `时间戳_清洗后的文件名` 存在 `uploads/`。

### 7.7 Docker 部署

```bash
docker compose up -d              # web: http://localhost:8501 · api: http://localhost:8000/docs
docker compose ps                  # 看状态
docker compose down                # 停止并移除（数据保留）
```

- 多阶段构建：阶段 1 `python:3.13-slim` + `ghcr.io/astral-sh/uv:0.13` 装依赖；阶段 2 只拷 `.venv` 和源码，镜像约 855 MB（单阶段时约 1.7 GB）；
- 两个服务共用镜像 `contractguard:latest`：`contractguard`（8501 Streamlit）、`api`（8000 uvicorn，健康检查 `/healthz`）；
- 挂载 `./data:/app/data` 与 `./uploads:/app/uploads`；`.env` 为可选挂载（`required: false`）；`restart: "no"` 不随 Docker 自启。

---

## 8. 配置项

所有配置从 `.env` 读取（`app/config.py`），模板见 `.env.example`：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DEEPSEEK_API_KEY` | 空 | DeepSeek API Key（必填；只放本地 `.env`，已 gitignore） |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com/v1` | OpenAI 兼容接口地址 |
| `DEEPSEEK_MODEL` | `deepseek-chat` | 模型名 |
| `DEEPSEEK_TEMPERATURE` | `0` | 温度（审查/抽取用 0，尽量可复现） |
| `DEEPSEEK_TIMEOUT` | `60` | 单次请求超时（秒） |
| `AUDIT_DB_PATH` | `data/audit.db` | SQLite 审计库路径（Docker 中 `/app/data/audit.db`） |
| `DEEPSEEK_PRICE_INPUT_PER_M` | `2.0` | 费用估算：未命中缓存输入单价，元 / 百万 tokens |
| `DEEPSEEK_PRICE_CACHE_HIT_PER_M` | `0.04` | 费用估算：缓存命中输入单价 |
| `DEEPSEEK_PRICE_OUTPUT_PER_M` | `8.0` | 费用估算：输出单价 |
| `API_KEY` | 空 | 非空时启用 HTTP API 鉴权（`X-API-Key`） |
| `RATE_LIMIT_PER_MINUTE` | `0` | >0 时启用按 IP 每分钟限流（0 = 关） |
| `DEFAULT_ENGINE` | `agent` | 默认审查引擎：`agent`（模型自选工具）或 `workflow`（固定 8 节点）；M4 判定线通过后已切 agent |
| `AGENT_MAX_STEPS` | `16` | Agent 主循环最大步数（每步 = 一次模型调用），超限降级回 workflow |
| `AGENT_MAX_TOOL_CALLS` | `20` | Agent 一次审查最多工具调用次数 |
| `AGENT_TIMEOUT_S` | `90` | Agent 主循环超时（秒），超限降级 |
| `AGENT_MAX_COST` | `0.5` | Agent 单次审查费用上限（元，按 usage 估算），超限降级 |
| `AGENT_FALLBACK_TO_WORKFLOW` | `true` | Agent 降级时是否回退到 workflow（false 则返回错误） |
| `CACHE_ENABLED` | `false` | 同合同结果缓存开关：`true` 时相同合同 + 引擎 + 规则库指纹复用上次成功结果（标 `cached=True`） |
| `CACHE_DB_PATH` | `data/cache.db` | 结果缓存 SQLite 路径（仅 `CACHE_ENABLED=true` 时使用） |

模型调用统一走 `app/llm.py`：`get_llm()`（`max_retries=2`）、`structured_chain()`（结构化输出 + 代码围栏兜底 + 用量回调）、`invoke_with_retry()`（失败重试 1 次）。

---

## 9. 测试与质量门禁

```bash
uv run ruff check .          # 代码风格检查
uv run pytest -q             # 114 个测试，不调模型、零费用（含 Fake-LLM 端到端 + Agent 引擎）

# 零费用分析（只读已有评测结果 / 审计库）
uv run python -m evaluation.fp_analysis                # FP/FN 归因（当前 FP 0 / FN 3；旧口径 16 条 FP 归因保留备查）
uv run python -m evaluation.agent_stats                # Agent 轨迹统计（工具序列 / 步数 / 降级 / 费用）

# 以下会调 DeepSeek，花少量费用
uv run python scripts/probe_tool_calling.py --parallel   # M0：验证 tool-calling 兼容性（约 ¥0.001）
uv run python -m evaluation.eval                       # 主评测（--limit 5 只跑前 5 份）
uv run python -m evaluation.eval --engine agent --save evaluation/results/agent_v2_agent.json  # Agent 引擎评测（M4 已跑）
uv run python -m evaluation.agent_compare --workflow <wf.json> --agent <agent.json>           # 生成对比表
uv run python -m evaluation.injection_e2e --save        # 端到端提示注入（5 条约 ¥0.1，已跑：净化 5/5、被带偏 0）
uv run python -m evaluation.error_analysis --markdown evaluation/results/error_analysis.md
uv run python -m evaluation.blind_eval                 # 盲标外样本（--cache 复用预测，零成本）
uv run python -m evaluation.attack_exp --save          # 攻击回放（纯代码，零成本）
uv run python -m evaluation.ablation --save            # 消融（约 30 分钟）
uv run python -m evaluation.baseline --save            # 基线对照（30 份约 ¥0.23）
```

| 测试文件 | 用例数 | 测什么 |
|---|---|---|
| `tests/test_detector.py` | 8 | 越权工具 / 未知工具 / 危险参数 / 循环阈值 / 正常零误报 / 模块级入口 / scope 隔离 / 路径归一 |
| `tests/test_audit.py` | 5 | trace 全链路 / trace 外不落库 / 脱敏 / 嵌套脱敏 / 连接关闭与表只建一次 |
| `tests/test_reflect.py` | 4 | 出错时优先走 report / 正常路由 / 出错清除 rework / 最大重试降级 |
| `tests/test_attack_exp.py` | 3 | 对照组全放行 / 攻击样本全拦 / 正常调用零误报 |
| `tests/test_llm_parse.py` | 3 | 剥离代码围栏 JSON / 纯 JSON / 裸围栏 |
| `tests/test_rules_normalize.py` | 8 | 类型归一 / 规则过滤 / 去重 / 类型收敛 / 条款分批 / 规则精简 / review 传参视图 / 规则回填只补空字段 |
| `tests/test_graph_e2e.py` | 5 | Fake-LLM 端到端（零费用）：8 节点正常链路 / reflect 重做后通过 / 超限降级 / intent 出错短路 / FastAPI `/review`→`/reviews/{trace_id}` 全链路 |
| `tests/test_api.py` | 3 | 正常流程 / 非法输入拒绝 / 鉴权与限流 429 |
| `tests/test_usage.py` | 5 | 用量累计与费用公式 / scope 隔离 / 缺 metadata 容错 / 链路记录 |
| `tests/test_split_chunks.py` | 5 | 短文本单块 / 按行分块 / 超长行硬切 / 块数上限 / split 分批 |
| `tests/test_agent_tools.py` | 18 | Agent 工具层：8 个 Schema / 检测器白名单与路径检查 / `review_risks` 循环上限 8 / 自动补依赖 / 未知 rule_id / 分批合并去重 / 质量自检阈值 / `save_report` 前置条件 |
| `tests/test_agent_loop.py` | 15 | Agent 主循环（Fake-LLM，零费用）：正常链路 / 越权工具拦截回灌 / 超步数与连续拦截降级回 workflow / 工具调用与费用预算 / 工具异常回灌 / 自检重做合并 / 不调工具降级 / 用量累计 / runner 分派 / `/review?engine=agent` 与非法值 400 |
| `tests/test_agent_compare.py` | 5 | 对比表判定线三分支（切 agent / 保留 workflow / 回滚）+ 费用步数门槛 + 渲染 |
| `tests/test_review_batches.py` | 4 | review 解析失败自动按规则拆批：正常路径不拆 / 失败拆批成功 / 单规则不拆 / 拆批覆盖全部规则 |
| `tests/test_guard_text.py` | 10 | 输入注入检测与净化 / 正常合同零误报 / 删除指令与敏感文件读取 / 报告输出校验 / parse 与 report 的审计接入 |
| `tests/test_cache.py` | 5 | 缓存默认关闭 / 命中与引擎隔离 / 失败不缓存 / 规则库指纹 / runner 复用 |
| `tests/test_agent_stats.py` | 2 | 轨迹汇总（序列 / 步数 / 费用）/ 降级与错误统计 |
| `tests/test_injection_e2e.py` | 4 | 端到端注入脚本的纯函数：样本构造 / 判定 / 渲染 |
| `tests/test_eval_match.py` | 2 | 评测匹配口径：缺失型风险只看类型不看条款号 / 普通风险仍要求条款号一致 |

**CI（`.github/workflows/ci.yml`）**：push / PR 触发 → checkout → setup-uv（0.13）→ `uv sync --frozen` → `ruff check .` → `pytest -q`，不调模型、零费用。

---

## 10. 项目结构

```
ContractGuard/
├── app/
│   ├── config.py              # 全局配置（读 .env）
│   ├── llm.py                 # 模型调用封装：get_llm / structured_chain / invoke_with_retry
│   ├── ui.py                  # Streamlit 网页（审查合同 + 审计日志/历史）
│   ├── api.py                 # FastAPI 接口（/healthz · /review · /reviews/{trace_id}）
│   ├── agent/
│   │   ├── state.py           # ContractState 状态定义（流水线工作台）
│   │   ├── graph.py           # LangGraph 编排（条件边 + 消融开关 + 节点耗时埋点）
│   │   ├── tools.py           # v2：8 个 Agent 工具 + TOOL_SCHEMAS + ToolBox + execute_tool
│   │   ├── agent_loop.py      # v2：单 Agent 主循环（bind_tools / 护栏 / 预算 / 降级）
│   │   └── nodes/             # 8 个节点：parse / intent / plan / split / extract / review / reflect / report
│   ├── services/
│   │   ├── rules.py           # 规则加载、类型归一化、规则过滤、rule_digest 精简
│   │   ├── detector.py        # 运行时检测器（RuntimeDetector + detector_scope）
│   │   ├── audit.py           # SQLite 审计日志（trace / 耗时 / 工具调用 / 脱敏）
│   │   ├── usage.py           # token 用量与费用计量
│   │   ├── guard_text.py      # 文本层防护：合同注入净化 + 报告输出校验
│   │   ├── cache.py           # 同合同结果缓存（默认关闭，CACHE_ENABLED 开启）
│   │   └── runner.py          # 统一审查入口（一次审查 = 一个 trace + 独立检测器 + 独立用量）
│   └── data/rules.json        # 内置规则库（26 条：R001–R026）
├── evaluation/
│   ├── data/                  # 30 份评测合同（labor / lease / sale / service / nda / loan / partnership）
│   ├── dataset.py             # 30 份评测集汇总（129 个风险点）
│   ├── eval.py                # 主评测（Recall / Precision / F1；--engine workflow|agent；--save 落盘）
│   ├── agent_compare.py       # v2：读两份评测 JSON 生成 Agent vs Workflow 对比表 + 判定
│   ├── error_analysis.py      # 错误分析（FN / FP 归类 + 预测缓存）
│   ├── blind_data.py / blind_eval.py   # 10 份盲标外样本 + 条款级定位评测
│   ├── attack_data.py / attack_exp.py  # 21 条攻击样本 + 检测器回放实验
│   ├── ablation.py            # 消融实验（plan / reflect 开关）
│   ├── baseline.py            # 基线对照（单次直出 vs 完整流水线）
│   ├── fp_analysis.py         # FP/FN 归因（零费用，读已有评测结果）
│   ├── agent_stats.py         # Agent 轨迹统计（零费用，读审计库）
│   ├── injection_e2e.py       # 端到端提示注入评测（付费，已跑 5 条）
│   └── results/               # 评测结果存档（报告 / 预测缓存）
├── tests/                     # 114 个 pytest 用例（19 个测试文件 + agent_fakes.py）
├── samples/                   # 内置样本：劳动合同样本 txt/docx/pdf、反思重做演示合同
├── scripts/                   # 一键脚本（start_local / stop_local / start_docker / stop_docker）+ probe_tool_calling.py（M0 探针）
├── docs/
│   ├── PRD.md                 # 需求文档 v2.1
│   ├── TECH.md                # 技术开发文档 v1.1
│   ├── DECISIONS.md           # 决策记录（技术取舍、踩坑、实验记录）
│   └── screenshots/           # 界面截图（01_home ~ 05_audit_trace）
├── run.py                     # 命令行入口
├── start.bat / stop.bat       # 本机一键启动 / 关闭（双击）
├── docker-start.bat / docker-stop.bat  # Docker 一键启动 / 关闭（双击）
├── Dockerfile                 # 多阶段构建（约 855 MB）
├── docker-compose.yml         # web（8501）+ api（8000）
├── .github/workflows/ci.yml   # GitHub Actions CI（ruff + pytest）
├── .env.example               # 环境变量模板
├── pyproject.toml / uv.lock   # 依赖与版本锁
├── LICENSE                    # MIT
└── README.md
```

**想读代码，推荐顺序**：`run.py` → `app/services/runner.py` → `app/agent/graph.py` → `app/agent/nodes/` 挑几个看 → `app/data/rules.json` → `app/services/detector.py / audit.py / usage.py`。

---

## 11. 隐私与免责声明

- **免责声明**：输出由大模型自动生成，仅供合同初审参考，**不构成法律意见**；正式签署前请咨询执业律师。
- **数据落盘**：上传的合同存在本机 `uploads/`，审计记录存在本机 SQLite（`data/audit.db`），不向除 DeepSeek API 以外的第三方传输；两者均已 gitignore。
- **密钥安全**：`DEEPSEEK_API_KEY` 只存本地 `.env`（已 gitignore），git 历史不含任何密钥；`.dockerignore` 排除 `.env`，不进镜像。
- **脱敏**：审计日志中工具参数递归扫描 `key / token / secret / password / authorization / cookie / credential` 等键名打码为 `***`（含嵌套），超长截断。
- **数据来源**：评测合同与盲标样本均为公开模板改写 / 合成的脱敏数据，不含真实当事人信息。

---

## 12. 已知局限与后续方向

**已知局限（如实说明）**

1. **主评测集与规则库同源**：30 份合同的风险类型取自规则库，测的是"按规则库定位并正确分类"的能力；已另设 10 份盲标外样本，2026-12-28 经助手逐条复核（27 点全部成立），但复核者非执业律师、样本量小；
2. **检测器实验是确定性回放**，不是真实模型被提示注入后的端到端攻防；检测器是应用层护栏，可被绕过；
3. **plan / reflect 目前没有指标增益**（消融结论），价值在流程结构与失败兜底；
4. **12-26 基线对照中 workflow 流水线未跑赢单次直出**（F1 差 0.39pp，成本约 2 倍，均为旧口径）；12-28 agent（统一口径后 F1 98.93%）与 12-26 基线（旧口径 92.75%）口径与批次都不同，不构成"更准"的结论；
5. **plan 规则筛选保守**（宁全毋漏 + 60% 兜底）；review 传给模型的规则已用 `review_rule_view()` 裁剪（去掉 `suggestion / applicable_types`，约省 30% 字符，漏填字段由规则回填），但裁剪前后的指标收益未做对照验证（12-28 的 workflow / agent 对比均在裁剪后口径下进行）；
6. **长合同治理有限**：split / review 按 12000 字符分批最多 4 批，缺基于 token 预算的细粒度 map-reduce 与跨块条款归并；
7. **API 为同步接口**：单合同约 11 秒，高并发需改异步队列 + 轮询/SSE；限流是单进程内存计数，只适合内网 / 演示；
8. **v2 Agent 引擎已评测但样本有限**：统一口径后 30 份评测集单次运行 F1 98.93%（旧口径 93.77% vs workflow 92.99%，+0.78pp 在 LLM 随机波动范围内，不是"更准"的证明）；10 份盲标定位召回持平；单次偶发 `review_risks` 结构化输出解析失败（靠模型自愈，多花 2 步）；剩余 3 条 FN 为缺失型规则触发不稳定（2 条）与类型边界（1 条）；agent 是单 Agent + 工具调用循环，不是多 Agent 协作。

**后续方向**

- ~~跑 M0 探针 → 5 份校准 → 30 份 + 10 份盲标的 agent 评测，出 `evaluation/results/agent_v2_compare.md`，按判定线决定是否切默认~~（2026-12-28 已完成：判定线通过，默认切 agent）；

- 盲标标注由执业律师 / 人工终审（当前 2026-12-28 复核为助手 AI 复核，非律师）；可把通用规则纳入 gold 后用现有预测缓存零成本重算；
- 低置信度（low）额外发现单列"提示项"，不计入误报；
- 用真实 LLM 重跑主评测 / 基线，确认 review 传参精简后的指标与成本变化；
- 同条款多规则命中时的类型优先级约定；
- 二轮规则 / 提示词下重跑 plan / reflect 消融；
- 让 plan 真正筛掉无关规则、reflect 定向修补，在跨条款一致性 / 超长合同 / 对抗输入上做差异化评测；
- ~~真实 tool-calling 端到端提示注入攻防实验~~（2026-12-28 已跑 5 条注入：净化 5/5、输出被带偏 0、错误 0；样本量小，仅作起点）；
- review 规则传参进一步裁剪；API 异步化 + 多进程限流 / 用量持久化。

---

## 13. 常见疑问

**Q1：98.93% 是"准确率"吗？**
不是。它是 30 份评测集上的 F1（默认 agent 引擎，2026-12-28 统一口径后：Recall 97.89%（139/142）、Precision 100%（139/139））；同口径 workflow 为 97.18%，改提示词前的 agent 按新口径重算为 97.90%。标准答案的类型取自规则库，测的是"按规则库定位并正确分类输出"的能力；统一口径前（旧 129 条 gold）为 Recall 99.22% / Precision 88.89% / F1 93.77%，历史二轮（12-22，workflow，旧口径）为 98.45 / 86.99 / 92.36。

**Q2：为什么盲标外样本只有 88.9%，比 97.89% 的 Recall 低？**
口径不同：主评测测"条款定位 + 风险类型匹配"（规则同源标注）；盲标只测"风险有没有落在对的条款上"（自由文本标注、不比类型），更接近真实的风险发现。两者不混称"准确率"。

**Q3：plan / reflect 到底有没有用？**
按消融数据，目前指标上没有正增益：plan 提示词"宁全毋漏"+ 60% 兜底，选出来≈全量规则；reflect 指标持平，作用是质量兜底、超限降级不卡死（30 份里 8 份触发重做）。代码里做成了 `build_graph(use_plan=..., use_reflect=...)` 可插拔开关，方便继续优化。

**Q4：检测器能防住提示注入吗？**
不能这么宣称。它工作在"工具调用被发起"这一层，拦的是注入想达成的后果（越权工具、外发、越界路径、异常循环）；实验只验证了拦截策略本身（回放，100% 拦截 / 0 误报 / <0.1 ms）。

**Q5：为什么用规则库而不是法律 RAG？**
项目目标是合同审查流程的 Agent 编排与运行时护栏。规则库（26 条 JSON，可热更新）给出确定、可评测、可追溯的依据；重型 RAG 会引入语料、向量库、召回评测等额外变量，不在当前范围内。

**Q6：多步流水线比"一次直出"更强吗？**
12-26 的基线对照里**没有**（workflow 引擎，旧口径）：单次直出 99.22 / 87.07 / 92.75，完整流水线 98.45 / 86.99 / 92.36（ΔF1 −0.39pp），调用 1 次 vs 5 次、成本 ¥0.0075 vs ¥0.016。12-28 的 agent 引擎（统一口径后 98.93%）与 12-26 基线口径、批次均不同，同样不宣称"更准"。所以卖点是流程结构化、检测器护栏、全链路审计、长合同分块与反思降级，而不是"多步更准"。

**Q7：`python run.py` 为什么点了没反应？**
`run.py` 是命令行工具，需要带合同路径参数：`uv run python run.py samples/劳动合同样本.txt`。不带参数只会打印用法。要打开网页请双击 `start.bat`（本机）或 `docker-start.bat`（Docker），然后访问 http://localhost:8501。

**Q8：在 VS Code 里点运行 `app/ui.py` 没反应？**
页面是 Streamlit 应用，必须用 `streamlit run app/ui.py` 启动而不是 `python app/ui.py`——直接运行时 Streamlit 什么都不做就退出。现在 `app/ui.py` 已内置自启动：直接点运行（▶）会自动改用 `streamlit run` 起服务并打开浏览器；也可按 F5 选「ContractGuard: 启动网页（Streamlit 8501）」。若提示没有 streamlit，请在 VS Code 右下角把 Python 解释器切到项目 `.venv`。

**Q9：`start.bat` 在 VS Code 里怎么运行？**
VS Code 没有给 `.bat` 文件提供“运行”按钮（点它只会把文件当文本打开）。三种方式任选：① 直接双击资源管理器里的 `start.bat`（或 `docker-start.bat`）；② 在 VS Code 终端里输入 `.\start.bat`；③ VS Code 终端菜单 →「运行任务…」→ 选「ContractGuard: 启动网页」（`.vscode/tasks.json` 已配好启动/关闭、Docker 启动/关闭四个任务）。只想看网页的话，点 `app/ui.py` 的 ▶ 或按 F5 也一样。

**Q10：v2 的 agent 引擎和 workflow 哪个更好？**
2026-12-28 的对比评测（30 份同批、同一模型）：统一口径前 agent F1 93.77% vs workflow 92.99%（旧 129 条 gold），判定线提前写死（F1 不降超过 2pp、平均步数 ≤ 12、单份 ≤ ¥0.06 才切默认），结果通过，**默认已切 agent**。随后统一口径（gold 补标 12 条 + 缺失型只看类型 + review 提示词 4 条反例）重跑：agent 98.93% vs 同口径 workflow 97.18%；10 份盲标定位召回 88.9% 持平。要说实话：旧口径 +0.78pp 在 LLM 随机波动范围内，统一口径后的提升主要来自提示词修掉 4 条重复归类/误报，都不能宣称"更准"；agent 的真正价值是模型能根据工具返回自愈（真实样本里出现过 review JSON 解析失败→自行分批、自检未过→自行重做 2 次），以及结构化的过程审计。机制上它是"单 Agent + 工具调用循环"，不是多 Agent 协作。

---

## 14. 文档与里程碑

**配套文档**

- [`docs/PRD.md`](docs/PRD.md)：需求文档 v2.1
- [`docs/TECH.md`](docs/TECH.md)：技术开发文档 v1.1
- [`docs/DECISIONS.md`](docs/DECISIONS.md)：决策记录（技术取舍、踩坑结论、实验记录）

**里程碑**

| 阶段 | 内容 | 状态 |
|---|---|---|
| M1 | parse→split→extract→review→report 最小闭环 | ✅ |
| M2 | intent 类型识别 + plan 规划 + reflect 反思循环 | ✅ |
| M3 | 规则库扩充（10→26 条）+ 30 份评测集 + 量化指标（初测 88.37 / 81.43 / 84.76） | ✅ |
| M4 | 运行时检测器 + 单元测试 + 攻击回放实验（拦截率 100% / 误报率 0% / <0.1 ms） | ✅ |
| M5 | Streamlit 网页 + FastAPI 接口 + 报告导出 + SQLite 审计日志 + 多阶段 Docker（855 MB） | ✅ |
| M6 | 错误分析驱动二轮优化（98.45 / 86.99 / 92.36）+ 盲标外样本（88.9%）+ ruff 门禁 + CI | ✅ |
| M7 | token 用量与费用计量 + API 可选鉴权/限流 + split 长合同分块 + plan 规则精简 + 基线对照 | ✅ |
| M8 | 一键启动/关闭脚本（本机 + Docker）+ 取消容器开机自启 | ✅ |
| M9 | v2 Agent 引擎：8 个工具 + 单 Agent tool-calling 主循环 + 护栏/预算/降级 + 入口透传 + 对比评测脚本 + 38 个零费用测试 | ✅（2026-12-28 真实模型验证：M0 探针 / M3 5 份调通 / M4 30 份+10 份盲标对比；判定线通过，默认切 agent） |

**版本记录（要点）**

- `2026-12-21`：M1–M5 开发完成；修复 reflect 出错死循环、DeepSeek 输出代码围栏兜底、解析失败处理
- `2026-12-22`：修复 SQLite 连接泄漏 / 检测器状态污染 / 类型静默退化 / 风险重复 / 长合同分批 / 递归脱敏；新增 FastAPI、错误分析、多阶段 Docker 瘦身；二轮规则与提示词优化；新增盲标外样本评测
- `2026-12-25`：README 详细版改版
- 2026-12-26`：token/费用计量、API 鉴权与限流、split 长合同分块、plan 规则精简、基线对照脚本；测试 30→42 个；实测基线对照（基线 F1 92.75% vs Agent 92.36%，基线 ¥0.0075/份）与单份成本（9.2 s / ¥0.016）；新增一键启动/关闭脚本，取消容器开机自启
- `2026-12-28`：三项零费用优化——review 规则传参裁剪（`review_rule_view` + `fill_from_rule` 回填）、新增 5 个 Fake-LLM 端到端用例（含 API）测试 42→49 个、盲标 27 个标注点逐条复核并新建 `evaluation/results/blind_review_2026-12-28.md`（27 点全成立、额外发现 13/16 成立）；本轮未调用真实 LLM、未重跑主评测 / 基线
- `2026-12-28`（v2）：新增 Agent 引擎（`app/agent/tools.py` 8 个工具 + `app/agent/agent_loop.py` 主循环），`runner` / API / CLI / UI 透传 `engine`，检测器白名单与循环上限、审计 `agent_step_*`、`reflect.quality_check` 抽纯函数；`evaluation/eval.py` 支持 `--engine/--save`，新增 `agent_compare.py`；测试 49→87 个、ruff 全过；**未调用真实 LLM**，对比评测待跑
- `2026-12-28`（v2 真实验证）：M0 探针通过（`deepseek-chat` 支持 `bind_tools` 与并行 `tool_calls`）；M3 5 份样本真实跑通（无降级，约 ¥0.12），`AGENT_MAX_STEPS` 12→16；M4 同批 30 份对比 agent F1 93.77% vs workflow 92.99%，盲标 88.9% 持平，0 降级，判定线通过 → **默认切 agent**（`DEFAULT_ENGINE=agent`），`blind_eval.py` 加 `--engine`；合计约 ¥1.3
- `2026-12-28`（零费用加固，未调真实 LLM）：review 解析失败自动按规则拆批（正常路径不变）；输入注入净化 + 报告输出校验（42 份现有合同零误报）；同合同结果缓存（`CACHE_ENABLED`，默认关）；新增 `evaluation/fp_analysis.py`（16 FP 归因：12 条口径不一致 + 4 条模型重复归类/误报）、`evaluation/agent_stats.py`、`evaluation/injection_e2e.py`（未跑）；测试 87→110 个
- `2026-12-28`（统一口径 + 付费验证，约 ¥0.95）：gold 补标 12 条（争议管辖 5 + 缺失型 7）+ L003 第 6 条改"违约金" + S004 第 5 条补标；评测匹配加 `missing` 口径（缺失型只看类型不看条款号）；review 提示词加 4 条反例；注入检测补"删除指令 / 敏感文件读取"两条模式。真实验证：端到端注入 5 条（净化 5/5、被带偏 0，约 ¥0.1）+ 30 份重跑（agent 98.93%，FP 0、FN 3，约 ¥0.56）+ 盲标 10 份（88.9% 持平，约 ¥0.19）；测试 110→114 个

## License

[MIT](LICENSE) © 2026 ZengYixin