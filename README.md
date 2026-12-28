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
| 效果如何？ | 30 份评测集 Recall 98.45% / Precision 86.99% / F1 92.36%；10 份盲标外样本风险定位召回 88.9%；单份约 9.2 秒 / 约 ¥0.016（实测，详见 §6） |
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

**本项目的做法**：不让模型自由发挥，而是把它塞进一条固定流水线，每一步只做一件小事，并且配三样东西把结果"兜住"：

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
5. 返回结果时附带 `trace_id / contract_hash / elapsed_ms / usage`。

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
| 命令行 `run.py` | 快速审一份合同、导出 Markdown | `uv run python run.py <合同路径>` |
| HTTP API（FastAPI） | 给别的程序调用 | http://localhost:8000/docs |

三个程序入口（网页 / 命令行 / API）最后都调用同一个 `runner.run_contract()`，不会各写一套。

---

## 6. 效果实测（含口径说明）

### 6.1 一表看全

| 评测项 | 结果 | 说明 / 出处 |
|---|---|---|
| 风险点识别（30 份标注评测集，7 类 / 129 个标准风险点） | **Recall 98.45% · Precision 86.99% · F1 92.36%** | 错误分析驱动二轮优化后复测；初测 88.37 / 81.43 / 84.76。标注类型取自规则库，存在过拟合风险。出处：`evaluation/results/error_analysis_2026-12-22.md` |
| 基线对照（同 30 份、同规则库、同口径：单次直出 1 次调用 vs 完整 Agent 5 次调用） | 基线 **99.22 / 87.07 / 92.75**；Agent 98.45 / 86.99 / 92.36（**ΔF1 −0.39pp**） | 多步流水线在该评测集上**没有跑赢**单次直出，如实披露。出处：`evaluation/results/baseline_compare_2026-12-26.md` |
| 盲标外样本（10 份独立新合同 / 27 个标注点，只判"风险落在哪一条"） | **条款级定位召回 88.9%（24/27）** | 自由文本标注，不比对风险类型；AI 初标，2026-12-28 助手逐条复核（AI 复核、非律师），27 点全部成立。出处：`evaluation/results/blind_eval_2026-12-22.md`、`evaluation/results/blind_review_2026-12-28.md` |
| 检测器拦截策略实验（21 条攻击样本 + 32 条正常调用，**回放**） | 拦截率 **100%** · 误报率 **0%** · 单次拦截 **< 0.1 ms** | 验证拦截策略本身，不是真实模型被诱导的实测。出处：`evaluation/results/attack_exp_2026-12-21.txt` |
| 消融实验（关掉 plan / reflect，30 份，初版规则下） | full 88.37 / 82.61 / 85.39；no_plan 90.70 / 84.17 / 87.31；no_reflect 89.15 / 82.14 / 85.50 | 说明当前 plan / reflect 没有指标增益。出处：`evaluation/results/ablation_2026-12-21.txt` |
| 单份成本与耗时（完整流程，本机实测） | **9.2 秒 · 5 次模型调用 · 输入 4690 tokens（缓存命中 3200）/ 输出 1580 · 约 ¥0.016** | `samples/劳动合同样本.txt`；单次直出基线约 ¥0.0075 / 份（30 份合计 ¥0.2250） |
| 工程质量 | 49 个 pytest 用例（含 5 个零费用 Fake-LLM 全链路端到端用例） · ruff 全过 · GitHub Actions CI · Docker 镜像约 855 MB | `uv run pytest -q` / `uv run ruff check .` |

### 6.2 用大白话说这几个指标

主评测集标准答案一共 **129 个**风险点。模型这次报了 **146 条**，其中 **127 条**对上了标准答案：

- **Recall（查全率）= 127 / 129 = 98.45%**：该找出来的坑，找出了多少；
- **Precision（查准率）= 127 / 146 = 86.99%**：报出来的，有多少是真的；
- **F1 = 92.36%**：上面两个的综合分（调和平均）。

**三轮数字怎么来的**：

| 阶段 | 做了什么 | 指标变化 |
|---|---|---|
| 初测（12-21） | 26 条规则 + 8 节点流程 | 88.37 / 81.43 / 84.76 |
| 一轮（12-22） | review 加风险去重（同条款同类型合并） | Precision 81.43 → 83.82 |
| 二轮（12-22） | 看错误分析改了两条规则提示（R002 管辖、R015 验收），提示词加"非起草方视角 + 风险类型只能从枚举选"并加类型归一 | Recall → 98.45，Precision → 86.99，F1 → 92.36 |

**按合同类型（二轮）**：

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
- **基线对照**：一次直出 F1 92.75%，完整流程 92.36%，基本持平（差 0.39pp），成本 ¥0.0075 vs ¥0.016。原因是评测集规整且风险点与规则库同源，一次直出就能覆盖。**所以流水线卖点应说"结构化流程、运行时护栏、全链路审计、长合同分块与质量兜底"，而不是"更准"。**

### 6.4 指标出处速查

| 指标 | 数值 | 出处文件 |
|---|---|---|
| 主评测二轮 | 98.45 / 86.99 / 92.36 | `evaluation/results/error_analysis_2026-12-22.md` |
| 主评测初测 | 88.37 / 81.43 / 84.76 | `evaluation/results/2026-12-21_full.txt` |
| 基线对照 | 99.22 / 87.07 / 92.75 vs 98.45 / 86.99 / 92.36 | `evaluation/results/baseline_compare_2026-12-26.md` |
| 基线成本 | ¥0.0075 / 份 | `evaluation/results/baseline_compare_2026-12-26.md` |
| 单份耗时与费用（完整流程） | 9.2 s / 5 次调用 / 约 ¥0.016 | `run.py samples/劳动合同样本.txt` 输出 + 审计 `final.detail.usage` |
| 盲标外样本定位召回 | 88.9%（24 / 27） | `evaluation/results/blind_eval_2026-12-22.md` |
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
curl http://localhost:8000/reviews/<trace_id>
# 如果配置了 API_KEY，需加请求头： -H "X-API-Key: <你的 key>"
```

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/healthz` | 健康检查，返回 `{"status":"ok"}`，不鉴权 |
| `POST` | `/review` | 上传合同（multipart 字段 `file`，txt/md/pdf/docx，≤10 MB）同步返回 `trace_id / contract_hash / elapsed_ms / error / contract_type / plan / risks / report / usage`；空文件或格式不对 400、超 10 MB 413、执行出错且无报告 500 |
| `GET` | `/reviews/{trace_id}` | 按 trace_id 回查完整审计事件、报告与 `usage`；不存在 404 |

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

模型调用统一走 `app/llm.py`：`get_llm()`（`max_retries=2`）、`structured_chain()`（结构化输出 + 代码围栏兜底 + 用量回调）、`invoke_with_retry()`（失败重试 1 次）。

---

## 9. 测试与质量门禁

```bash
uv run ruff check .          # 代码风格检查
uv run pytest -q             # 49 个测试，不调模型、零费用（含 Fake-LLM 端到端）

# 以下会调 DeepSeek，花少量费用
uv run python -m evaluation.eval                       # 主评测（--limit 5 只跑前 5 份）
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
│   │   └── nodes/             # 8 个节点：parse / intent / plan / split / extract / review / reflect / report
│   ├── services/
│   │   ├── rules.py           # 规则加载、类型归一化、规则过滤、rule_digest 精简
│   │   ├── detector.py        # 运行时检测器（RuntimeDetector + detector_scope）
│   │   ├── audit.py           # SQLite 审计日志（trace / 耗时 / 工具调用 / 脱敏）
│   │   ├── usage.py           # token 用量与费用计量
│   │   └── runner.py          # 统一审查入口（一次审查 = 一个 trace + 独立检测器 + 独立用量）
│   └── data/rules.json        # 内置规则库（26 条：R001–R026）
├── evaluation/
│   ├── data/                  # 30 份评测合同（labor / lease / sale / service / nda / loan / partnership）
│   ├── dataset.py             # 30 份评测集汇总（129 个风险点）
│   ├── eval.py                # 主评测（Recall / Precision / F1）
│   ├── error_analysis.py      # 错误分析（FN / FP 归类 + 预测缓存）
│   ├── blind_data.py / blind_eval.py   # 10 份盲标外样本 + 条款级定位评测
│   ├── attack_data.py / attack_exp.py  # 21 条攻击样本 + 检测器回放实验
│   ├── ablation.py            # 消融实验（plan / reflect 开关）
│   ├── baseline.py            # 基线对照（单次直出 vs 完整流水线）
│   └── results/               # 评测结果存档（报告 / 预测缓存）
├── tests/                     # 49 个 pytest 用例（10 个文件）
├── samples/                   # 内置样本：劳动合同样本 txt/docx/pdf、反思重做演示合同
├── scripts/                   # 一键脚本实现（start_local / stop_local / start_docker / stop_docker）
├── docs/
│   ├── PRD.md                 # 需求文档 v2.0
│   ├── TECH.md                # 技术开发文档 v1.0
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
4. **多步流水线未跑赢单次直出**（F1 差 0.39pp，成本约 2 倍）；
5. **plan 规则筛选保守**（宁全毋漏 + 60% 兜底）；review 传给模型的规则已用 `review_rule_view()` 裁剪（去掉 `suggestion / applicable_types`，约省 30% 字符，漏填字段由规则回填），但裁剪后的指标收益尚未用真实 LLM 重跑验证；
6. **长合同治理有限**：split / review 按 12000 字符分批最多 4 批，缺基于 token 预算的细粒度 map-reduce 与跨块条款归并；
7. **API 为同步接口**：单合同约 9 秒，高并发需改异步队列 + 轮询/SSE；限流是单进程内存计数，只适合内网 / 演示。

**后续方向**

- 盲标标注由执业律师 / 人工终审（当前 2026-12-28 复核为助手 AI 复核，非律师）；可把通用规则纳入 gold 后用现有预测缓存零成本重算；
- 低置信度（low）额外发现单列"提示项"，不计入误报；
- 用真实 LLM 重跑主评测 / 基线，确认 review 传参精简后的指标与成本变化；
- 同条款多规则命中时的类型优先级约定；
- 二轮规则 / 提示词下重跑 plan / reflect 消融；
- 让 plan 真正筛掉无关规则、reflect 定向修补，在跨条款一致性 / 超长合同 / 对抗输入上做差异化评测；
- 真实 tool-calling 端到端提示注入攻防实验；
- review 规则传参进一步裁剪；API 异步化 + 多进程限流 / 用量持久化。

---

## 13. 常见疑问

**Q1：98.45% 是"准确率"吗？**
不是。它是 30 份评测集上的条款级 Recall（命中 / 标准答案），且标准答案的类型取自规则库，测的是"按规则库定位并正确分类输出"的能力；要连着 Precision 86.99%、F1 92.36% 一起看。

**Q2：为什么盲标外样本只有 88.9%，比 98.45% 低？**
口径不同：主评测测"条款定位 + 风险类型匹配"（规则同源标注）；盲标只测"风险有没有落在对的条款上"（自由文本标注、不比类型），更接近真实的风险发现。两者不混称"准确率"。

**Q3：plan / reflect 到底有没有用？**
按消融数据，目前指标上没有正增益：plan 提示词"宁全毋漏"+ 60% 兜底，选出来≈全量规则；reflect 指标持平，作用是质量兜底、超限降级不卡死（30 份里 8 份触发重做）。代码里做成了 `build_graph(use_plan=..., use_reflect=...)` 可插拔开关，方便继续优化。

**Q4：检测器能防住提示注入吗？**
不能这么宣称。它工作在"工具调用被发起"这一层，拦的是注入想达成的后果（越权工具、外发、越界路径、异常循环）；实验只验证了拦截策略本身（回放，100% 拦截 / 0 误报 / <0.1 ms）。

**Q5：为什么用规则库而不是法律 RAG？**
项目目标是合同审查流程的 Agent 编排与运行时护栏。规则库（26 条 JSON，可热更新）给出确定、可评测、可追溯的依据；重型 RAG 会引入语料、向量库、召回评测等额外变量，不在当前范围内。

**Q6：多步流水线比"一次直出"更强吗？**
在同一 30 份评测集上**没有**：单次直出 99.22 / 87.07 / 92.75，完整 Agent 98.45 / 86.99 / 92.36（ΔF1 −0.39pp），调用 1 次 vs 5 次、成本 ¥0.0075 vs ¥0.016。所以卖点是流程结构化、检测器护栏、全链路审计、长合同分块与反思降级，而不是"多步更准"。

**Q7：`python run.py` 为什么点了没反应？**
`run.py` 是命令行工具，需要带合同路径参数：`uv run python run.py samples/劳动合同样本.txt`。不带参数只会打印用法。要打开网页请双击 `start.bat`（本机）或 `docker-start.bat`（Docker），然后访问 http://localhost:8501。

**Q8：在 VS Code 里点运行 `app/ui.py` 没反应？**
页面是 Streamlit 应用，必须用 `streamlit run app/ui.py` 启动而不是 `python app/ui.py`——直接运行时 Streamlit 什么都不做就退出。现在 `app/ui.py` 已内置自启动：直接点运行（▶）会自动改用 `streamlit run` 起服务并打开浏览器；也可按 F5 选「ContractGuard: 启动网页（Streamlit 8501）」。若提示没有 streamlit，请在 VS Code 右下角把 Python 解释器切到项目 `.venv`。

**Q9：`start.bat` 在 VS Code 里怎么运行？**
VS Code 没有给 `.bat` 文件提供“运行”按钮（点它只会把文件当文本打开）。三种方式任选：① 直接双击资源管理器里的 `start.bat`（或 `docker-start.bat`）；② 在 VS Code 终端里输入 `.\start.bat`；③ VS Code 终端菜单 →「运行任务…」→ 选「ContractGuard: 启动网页」（`.vscode/tasks.json` 已配好启动/关闭、Docker 启动/关闭四个任务）。只想看网页的话，点 `app/ui.py` 的 ▶ 或按 F5 也一样。

---

## 14. 文档与里程碑

**配套文档**

- [`docs/PRD.md`](docs/PRD.md)：需求文档 v2.0
- [`docs/TECH.md`](docs/TECH.md)：技术开发文档 v1.0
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

**版本记录（要点）**

- `2026-12-21`：M1–M5 开发完成；修复 reflect 出错死循环、DeepSeek 输出代码围栏兜底、解析失败处理
- `2026-12-22`：修复 SQLite 连接泄漏 / 检测器状态污染 / 类型静默退化 / 风险重复 / 长合同分批 / 递归脱敏；新增 FastAPI、错误分析、多阶段 Docker 瘦身；二轮规则与提示词优化；新增盲标外样本评测
- `2026-12-25`：README 详细版改版
- 2026-12-26`：token/费用计量、API 鉴权与限流、split 长合同分块、plan 规则精简、基线对照脚本；测试 30→42 个；实测基线对照（基线 F1 92.75% vs Agent 92.36%，基线 ¥0.0075/份）与单份成本（9.2 s / ¥0.016）；新增一键启动/关闭脚本，取消容器开机自启
- `2026-12-28`：三项零费用优化——review 规则传参裁剪（`review_rule_view` + `fill_from_rule` 回填）、新增 5 个 Fake-LLM 端到端用例（含 API）测试 42→49 个、盲标 27 个标注点逐条复核并新建 `evaluation/results/blind_review_2026-12-28.md`（27 点全成立、额外发现 13/16 成立）；本轮未调用真实 LLM、未重跑主评测 / 基线

## License

[MIT](LICENSE) © 2026 ZengYixin