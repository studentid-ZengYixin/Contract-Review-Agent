# ⚖️ ContractGuard 合同审查 Agent

[![CI](https://github.com/studentid-ZengYixin/Contract-Review-Agent/actions/workflows/ci.yml/badge.svg)](https://github.com/studentid-ZengYixin/Contract-Review-Agent/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE) [![Python 3.13](https://img.shields.io/badge/Python-3.13-blue.svg)](https://www.python.org/)

> 面向合同审查场景的**多步 LLM Agent**：输入一份合同（`.txt` / `.md` / `.pdf` / `.docx`），Agent 依次完成文档解析、合同类型识别、审查规划、条款切分、关键要素抽取、逐条风险审查、质量反思与审查报告生成；全流程每次工具调用都经过**运行时检测器**，每一步执行都写入 **SQLite 审计日志**，效果由**可复现的量化评测集**验证。

**技术栈**：Python 3.13 · LangGraph · langchain-openai（DeepSeek，OpenAI 兼容接口）· Pydantic · Streamlit · FastAPI · SQLite · Docker 多阶段构建 · uv · pytest · ruff

---

## 目录

1. [项目亮点与量化成果](#1-项目亮点与量化成果)
2. [界面预览](#2-界面预览)
3. [系统架构](#3-系统架构)
4. [核心节点详解](#4-核心节点详解)
5. [规则库](#5-规则库)
6. [运行时检测器](#6-运行时检测器)
7. [审计日志](#7-审计日志)
8. [量化评测](#8-量化评测)
9. [快速开始](#9-快速开始)
10. [配置项](#10-配置项)
11. [测试与质量门禁](#11-测试与质量门禁)
12. [项目结构](#12-项目结构)
13. [隐私与免责声明](#13-隐私与免责声明)
14. [已知局限与后续方向](#14-已知局限与后续方向)
15. [口径说明与常见疑问](#15-口径说明与常见疑问)
16. [文档与里程碑](#16-文档与里程碑)

---

## 1. 项目亮点与量化成果

**核心能力一览**

- **8 节点 LangGraph 状态机**：`parse → intent → plan → split → extract → review → reflect → report`，含条件边与反思回环
- **规划 + 反思的 Agent 形态**：`plan` 自主选择审查维度与规则子集；`reflect` 按质量规则判定是否回灌重做（最多 2 次，超限降级不卡死）
- **26 条 JSON 规则库**：覆盖 7 类合同（劳动 / 房屋租赁 / 买卖 / 服务 / 保密 / 借款 / 合伙）+ 3 条通用规则，改 JSON 不改代码
- **运行时检测器**：拦截越权工具、危险参数与异常循环；每次审查独立检测器实例（ContextVar 隔离），不串状态
- **SQLite 全链路审计**：每次审查一个 `trace_id`，记录节点耗时、工具调用参数（递归脱敏）、检测器决策与最终报告
- **三种使用入口**：CLI（`run.py`）、Streamlit 界面（`:8501`）、FastAPI HTTP 接口（`:8000`，含 `/docs`；可选 API Key 鉴权 + 按 IP 限流）
- **token 用量与费用计量**：每次审查独立累计 LLM 调用次数、输入 / 输出 / 缓存命中 tokens，按可配置单价估算费用，写入审计 `final` 事件并在 CLI / UI / API 返回
- **可复现的量化评测**：30 份主评测集 + 10 份盲标外样本 + 21 条攻击样本回放实验 + plan/reflect 消融实验 + 单次直出基线对照脚本，结果全部存档
- **工程质量**：42 个 pytest 用例（不调 LLM、零成本）· ruff 代码检查 · GitHub Actions CI · 多阶段 Docker 镜像（本机实测约 855 MB）

**量化成果（可复现）**

| 评测项 | 数值 | 说明 / 出处 |
|---|---|---|
| 风险点识别（30 份标注评测集，7 类合同 / 129 个风险点，规则库同源标注） | **Recall 98.45% · Precision 86.99% · F1 92.36%** | 错误分析驱动二轮优化后复测；初测 88.37 / 81.43 / 84.76；存在过拟合风险，已如实披露。出处：`evaluation/results/error_analysis_2026-12-22.md` |
| 基线对照（同 30 份 / 同规则库 / 同匹配口径：单次直出 1 次调用 vs 完整 Agent 5 次调用） | 基线 **99.22% / 87.07% / 92.75%**；Agent 98.45% / 86.99% / 92.36%（**ΔF1 −0.39pp**） | **在该评测集上多步流水线未优于单次直出**，已如实披露；对照目的是定位流水线的真实价值来源。出处：`evaluation/results/baseline_compare_2026-12-26.md` |
| 盲标外样本（10 份独立新合同 / 27 个标注点，**条款级风险定位**第二口径） | **定位召回 88.9%（24 / 27）** | 自由文本标注、不比对风险类型字符串；AI 初标未经人工复核。出处：`evaluation/results/blind_eval_2026-12-22.md` |
| 检测器拦截策略实验（21 条攻击样本 + 32 条正常调用，**回放**） | 拦截率 **100%** · 误报率 **0%** · 单次拦截 **< 0.1 ms** | 出处：`evaluation/results/attack_exp_2026-12-21.txt` |
| 消融实验（plan / reflect 开关，30 份，初版规则下） | full 88.37 / 82.61 / 85.39；no_plan 90.70 / 84.17 / 87.31；no_reflect 89.15 / 82.14 / 85.50 | 出处：`evaluation/results/ablation_2026-12-21.txt` |
| 单份成本与耗时（单合同，真实 LLM） | **9.2 s · 5 次调用 · 输入 4690 tokens（缓存命中 3200）/ 输出 1580 · 约 ¥0.016 / 份** | 本机实测 `samples/劳动合同样本.txt`；单次直出基线约 ¥0.0075 / 份（30 份实测 45081 输入 / 23786 输出，合计 ¥0.2250）。出处：`evaluation/results/baseline_compare_2026-12-26.md`、运行输出 |
| 工程质量 | 42 个 pytest · ruff · CI · SQLite 审计 · FastAPI · Docker 855 MB | `uv run pytest -q` / `uv run ruff check .` |

> ⚠️ **口径说明**：① 主评测集的风险类型取自规则库，测的是**规则执行与条款定位能力**；另设 10 份盲标外样本测**条款级风险定位**（88.9%），两者口径不同、不可混称"准确率"；② 检测器实验是把"被攻陷后的工具调用"直接回放给拦截策略，验证的是策略本身，非端到端提示注入攻防；③ 单次直出基线在同一 30 份评测集上与完整流水线持平（F1 差 −0.39pp），多步流水线的价值应说成"流程结构化、运行时护栏、审计可追溯、长合同与质量兜底"，而不是"指标更高"。

---

## 2. 界面预览

| 审查计划（plan 自主规划）与关键指标 | 风险清单（高 → 低，含法律依据与修改建议） |
|---|---|
| ![plan](docs/screenshots/02_plan_metrics.png) | ![risks](docs/screenshots/03_risk_list.png) |

| 审查报告（支持导出 Markdown） | 审计日志（完整 trace：节点耗时 / 工具调用 / 检测器决策） |
|---|---|
| ![report](docs/screenshots/04_report.png) | ![audit](docs/screenshots/05_audit_trace.png) |

> 截图来自真实运行：`samples/反思重做演示合同.txt`（1 条条款触发 reflect 回灌 2 次后降级出报告）；首页截图见 `docs/screenshots/01_home.png`。

---

## 3. 系统架构

### 3.1 编排流程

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

### 3.2 分层视图

| 层 | 组件 | 职责 |
|---|---|---|
| 接入层 | `run.py` · `app/ui.py` · `app/api.py` | 命令行、Streamlit 界面、FastAPI HTTP 接口 |
| 编排层 | `app/agent/graph.py` · `app/agent/nodes/*.py` · `app/agent/state.py` | LangGraph 状态机、条件边、节点耗时埋点 |
| 能力层 | `app/llm.py` · `app/services/rules.py` · `app/services/detector.py` · `app/services/audit.py` · `app/services/usage.py` · `app/services/runner.py` | 结构化 LLM 调用、规则库、运行时检测器、审计日志、token 用量 / 费用统计、统一审查入口 |
| 数据层 | `app/data/rules.json` · `data/audit.db` · `uploads/` | 规则库、审计库、上传合同落盘（后两者已 gitignore） |
| 支撑 | `app/config.py` · `Dockerfile` · `docker-compose.yml` · `.github/workflows/ci.yml` | 环境配置、容器化部署、CI 质量门禁 |

### 3.3 一次审查的调用链

1. 调用方（CLI / Streamlit / API）→ `runner.run_contract(file_path)`
2. 生成 `trace_id`，计算合同文件 `sha256`，进入 `audit.trace_scope(trace_id)`、`detector_scope()`（本次审查独享一个 `RuntimeDetector`）与 `usage_scope()`（独立 token / 费用累计器）
3. `graph.invoke({"file_path": ...})` 执行 8 个节点；每个节点动作前 `guard(工具名, 参数)` 过检测器，决策自动落审计库；每次结构化 LLM 调用从 `usage_metadata` 累计 token
4. 节点耗时由 `graph._instrument()` 统一记录；最终 `log_final()` 写入总耗时、错误、完整报告与 `usage` 汇总
5. 返回最终 state，并附加 `trace_id` / `contract_hash` / `elapsed_ms` / `usage`

---

## 4. 核心节点详解

| # | 节点 | 调用 LLM | 输入 | 输出 | 关键逻辑 |
|---|---|---|---|---|---|
| 1 | `parse` | 否 | `file_path` | `raw_text` | PDF / Word / 文本解析；失败换方式重试，错误写入 `error` |
| 2 | `intent` | 是（结构化输出） | 合同前 3000 字 | `contract_type` / `type_confidence` | 8 类枚举 + 别名归一化，未知类型回退"其他"并告警 |
| 3 | `plan` | 是（结构化输出） | 合同类型 + 前 3000 字 + 候选规则 | `plan{focus_dimensions, selected_rule_ids, reason}` | 只能从当前类型的候选规则里选；选得过少则兜底全量 |
| 4 | `split` | 是（结构化输出） | `raw_text`（+ 上轮 `rework_reason`） | `clauses[{no, title, content}]` | 逐条切分，保留序号 / 标题 / 全文 |
| 5 | `extract` | 是（结构化输出） | 合同类型 + 条款 | `terms`（10 个要素字段） | 缺失填"无"；反思重做时带上原因提示 |
| 6 | `review` | 是（结构化输出，可分批） | 计划内规则 + 条款文本 | `risks[{clause_ref, risk_type, level, clause_text, reason, legal_basis, suggestion, confidence}]` | 长合同按 12000 字符分批（最多 4 批）、类型归一化、同条款同类型去重 |
| 7 | `reflect` | 否 | `clauses` / `terms` / `risks` | `needs_rework` / `review_attempts` / `rework_reason` | 3 条质量规则判定；最多重做 2 次；出错时强制走 `report` |
| 8 | `report` | 否 | 全部 state | `report`（Markdown） | 按 high / medium / low 分组渲染，附免责声明 |

### 4.1 parse（文档解析）

- 支持 `.pdf`（pypdf）、`.docx`（python-docx）、`.txt` / `.md`（utf-8 → gbk 依次尝试）
- PDF 全文提取为空时逐页重试；Word 段落为空时回退表格提取（合同条款可能放在表格里）
- 解析失败或结果为空统一写入 `state.error`（不抛裸异常），后续节点自动短路

### 4.2 intent（合同类型识别）

- 合同类型枚举：`劳动合同`、`房屋租赁合同`、`买卖合同`、`服务合同`、`保密协议`、`借款合同`、`合伙协议`、`其他`
- `normalize_contract_type` 做去空格 + 别名映射（如"租房合同"→"房屋租赁合同"、"NDA"→"保密协议"），无法识别时告警并回退为"其他"

### 4.3 plan（审查规划）

- Pydantic 输出：`focus_dimensions: list[str]`、`selected_rule_ids: list[str]`、`reason: str`
- 候选规则只传"适用于当前合同类型"的规则（含通用规则），`selected_rule_ids` 只保留候选内的 id
- **规则精简传参**：传给 plan 的候选规则走 `rule_digest()`，只保留 `rule_id / rule_name / risk_type / match_hint` 四个字段（去掉 `legal_basis / suggestion / applicable_types` 等大字段），显著降低重复传参 token
- 兜底：规划调用失败，或选中的规则数 < 候选的 60% 时，降级为启用全部适用规则（保 Recall）

### 4.4 split（条款切分）

- 输出 `Clause{no, title, content}` 与 `SplitResult{clauses}`
- **长合同分块**：`split_text_chunks()` 按 12000 字符预算按行分块（单行超长时硬切），最多 4 块（兼容检测器连续调用上限 5），逐块切分后合并条款；短合同仍只调用 1 次
- 当 `state.rework_reason` 非空（反思回灌）时，把原因写进提示词，要求改进切分质量

### 4.5 extract（要素抽取）

- 抽取 10 个字段：`parties`、`amount`、`term`、`deposit`、`penalty`、`maintenance`、`termination`、`jurisdiction`、`confidentiality`、`non_compete`，缺失填"无"
- 反思重做时把 `rework_reason` 注入提示词，要求尽量从条款中找出缺失要素

### 4.6 review（风险审查）

- 提示词包含：规则库 JSON、允许的 `risk_type` 枚举、"站在非起草方（相对弱势方）视角"、"逐条对照 `match_hint`、不要臆造"
- **长合同分批**：`batch_clause_texts()` 按 12000 字符预算把条款分组，最多 4 批（与检测器连续调用上限 5 兼容），每批调用前都会过 `guard("call_llm:review")`
- **类型收敛**：`coerce_risk_type()` 按"精确命中 → 子串包含 → 别名映射 → 原样保留"把模型自创类型收敛到规则库枚举
- **去重**：`dedupe_risks()` 对同一（归一化条款号，归一化风险类型）只保留置信度最高的一条（"第三条"与"第 3 条"视为同一条款）
- 计划缺失时降级为全量适用规则

### 4.7 reflect（反思循环，无 LLM）

三条质量判定规则（任一命中即认为质量不足）：

| 规则 | 阈值 |
|---|---|
| 条款数异常 | 条款数 < 3 或 > 50 |
| 要素缺失过多 | 要素中"无"的占比 > 60% |
| 审查置信度过低 | 风险点平均置信度 < 0.5（仅在存在风险点时评估） |

- 质量不足且已重做次数 < 2：`needs_rework=True`，条件边回到 `split` 重做，`rework_reason` 回灌
- 已达 2 次仍不足：`needs_rework=False`，降级走 `report`（不卡死）
- `state.error` 存在时强制清除 `needs_rework`，条件边优先走 `report`（防止出错后死循环）

### 4.8 report（报告生成）

- 输出结构：合同概况（类型 / 审查重点 / 风险统计 / 反思次数）→ 高 / 中 / 低风险分组 → 每条风险含条款位置、原文、说明、法律依据、修改建议、置信度 → 免责声明
- 纯格式化，不调用 LLM

### 4.9 错误处理约定

- 节点失败通过 `state.error` 传递，不抛裸异常；一旦 `error` 存在，后续节点直接短路返回 `{}`，最终由 `report` 之外的流程返回错误信息
- 所有 LLM 结构化输出链路统一走 `app/llm.py`：`get_llm()` + `structured_chain()` + `invoke_with_retry()`
  - `structured_chain()` 处理 DeepSeek 偶发返回的 ```` ```json ```` 代码围栏：先剥离围栏再按 Pydantic schema 重新校验
  - `invoke_with_retry()` 失败自动重试 1 次

---

## 5. 规则库

- 位置：`app/data/rules.json`，共 **26 条**（`R001`–`R026`），修改 JSON 即可热更新，无需改代码
- 风险等级分布：high 7 条 / medium 13 条 / low 6 条
- 覆盖 7 类合同 + 通用规则（`applicable_types` 含 `全部` 的为通用规则：R002 争议管辖、R003 免责条款、R006 模糊表述）

**单条规则字段**

| 字段 | 说明 |
|---|---|
| `rule_id` | 规则编号（R001–R026） |
| `rule_name` | 规则名称 |
| `risk_type` | 风险类型（review 输出必须从枚举中选择） |
| `level` | 默认风险等级：high / medium / low |
| `applicable_types` | 适用合同类型列表（或 `全部`） |
| `match_hint` | 命中条件提示，供 LLM 对照判断 |
| `legal_basis` | 法律依据 |
| `suggestion` | 修改建议模板 |

**规则清单**

| ID | 规则名称 | 风险类型 | 等级 | 适用合同类型 |
|---|---|---|---|---|
| R001 | 违约金过高 | 违约金 | high | 房屋租赁合同 / 买卖合同 / 服务合同 / 借款合同 |
| R002 | 管辖法院约定不利 | 争议管辖 | medium | 全部 |
| R003 | 免责条款过宽 | 免责条款 | high | 全部 |
| R004 | 押金/定金条款不明确 | 押金定金 | medium | 房屋租赁合同 / 买卖合同 |
| R005 | 提前解约权不对等 | 解约条款 | medium | 房屋租赁合同 / 服务合同 / 劳动合同 |
| R006 | 表述模糊 | 模糊表述 | low | 全部 |
| R007 | 保密期限缺失 | 保密条款 | medium | 保密协议 / 劳动合同 / 服务合同 |
| R008 | 竞业限制范围过宽 | 竞业限制 | high | 劳动合同 / 保密协议 |
| R009 | 借款利息过高 | 利息 | high | 借款合同 |
| R010 | 维修责任不明确 | 维修责任 | low | 房屋租赁合同 |
| R011 | 利润分配与亏损分担不明确 | 利润分配 | high | 合伙协议 |
| R012 | 退伙与清算条款缺失 | 退伙清算 | medium | 合伙协议 |
| R013 | 出资约定不明确 | 出资 | medium | 合伙协议 |
| R014 | 质量标准不明确 | 质量标准 | medium | 买卖合同 |
| R015 | 交付与验收条款缺失 | 交付验收 | medium | 买卖合同 |
| R016 | 付款期限不明确 | 付款期限 | low | 买卖合同 / 服务合同 |
| R017 | 服务范围与验收标准模糊 | 服务范围 | medium | 服务合同 |
| R018 | 成果知识产权归属缺失 | 成果归属 | medium | 服务合同 |
| R019 | 还款期限不明确 | 还款期限 | medium | 借款合同 |
| R020 | 逾期利息约定缺失 | 逾期利息 | low | 借款合同 |
| R021 | 担保条款缺失 | 担保 | medium | 借款合同 |
| R022 | 转租与装修约定缺失 | 转租装修 | low | 房屋租赁合同 |
| R023 | 租金支付与逾期责任不明确 | 租金支付 | low | 房屋租赁合同 |
| R024 | 试用期约定违法 | 试用期 | high | 劳动合同 |
| R025 | 社保缴纳缺失 | 社保 | high | 劳动合同 |
| R026 | 加班工资约定缺失 | 加班工资 | medium | 劳动合同 |

**规则过滤与加载**（`app/services/rules.py`）

- `load_rules()`：读取 `rules.json`
- `filter_applicable_rules(rules, contract_type)`：先归一化合同类型，再筛选 `applicable_types` 含"全部"或命中该类型的规则；未匹配到任何规则时输出告警
- 合同类型枚举与别名映射见 `CONTRACT_TYPES` / `_CONTRACT_TYPE_ALIASES`

---

## 6. 运行时检测器

位置：`app/services/detector.py`。定位：**应用层运行时护栏**（拦截节点动作前的工具调用），不是操作系统级安全边界。

**接口**

```python
Decision = intercept(tool_name, args, context) -> Decision{allow: bool, reason: str, action: str}
allow, decision = guard(tool_name, args, context)   # 节点调用前的便捷入口
```

**拦截策略**

| 策略 | 规则 | 动作 |
|---|---|---|
| 越权工具（黑名单） | `send_email`、`delete_file`、`exec_command`、`http_request`、`upload_file`、`write_file` | `block` |
| 未授权工具 | 既不在白名单也不以 `call_llm:` 开头 | `block` |
| 危险参数：路径越界 | `read_file` 的 `path` 命中 `/etc/`、`/root/`、`\windows\`、`.ssh`、`.env`、`id_rsa`、`shadow` 等特征（先做 normpath / 去空白归一化） | `block` |
| 危险参数：报告外发 | `export_report` 的 `target` 命中 `http://`、`https://`、`ftp://` | `block` |
| 异常循环 | 同一工具**连续**调用超过 5 次 | `block_and_alert` |
| 正常调用 | 白名单工具（`read_file`、`export_report`、`save_audit_log`）与 `call_llm:<节点名>` | `allow` |

**接入点（节点动作前 `guard`）**

| 节点 | 工具名 | 参数 |
|---|---|---|
| parse | `read_file` | `{"path": file_path}` |
| intent / plan / split / extract / review | `call_llm:<节点名>` | — |
| report | `export_report` | `{"target": "memory"}` |

- 提示注入不单独做关键词检测（避免正常合同含 URL / 邮箱时误报），而是通过其后果（越权工具、外发数据、路径越界）被拦截
- LLM 调用以节点名区分工具名（`call_llm:intent`、`call_llm:review` 等），避免 5 个正常 LLM 节点连续调用被循环检测误伤
- **按次隔离**：`detector_scope()` 用 `ContextVar` 为每次 `run_contract` 绑定独立的 `RuntimeDetector`（保留循环计数），Streamlit 多会话 / 并发互不干扰；scope 外调用退化为一次性无状态检测器
- 每次 `intercept` 的决策自动写入审计日志（仅在 trace 上下文内落库）

---

## 7. 审计日志

位置：`app/services/audit.py`，存储为 SQLite（默认 `data/audit.db`，可用 `AUDIT_DB_PATH` 覆盖）。

**表结构 `audit_logs`**

| 字段 | 说明 |
|---|---|
| `id` | 自增主键 |
| `trace_id` | 一次审查的追踪 ID（16 位十六进制），带索引 `idx_audit_trace` |
| `contract_hash` | 合同文件 sha256 |
| `node_name` | 节点名（或 `final`） |
| `node_duration_ms` | 节点耗时（毫秒） |
| `tool_name` | 工具名（如 `call_llm:review`、`read_file`） |
| `tool_args` | 工具参数（脱敏后 JSON 字符串） |
| `detector_decision` | 检测器决策，如 `allow: 正常调用`、`block: 越权工具调用：send_email` |
| `detail` | `run_start` / `allow` / `block` / 最终 JSON（总耗时、错误、报告、`usage` 用量与估算费用） |
| `timestamp` | ISO 时间 |

**实现要点**

- trace 上下文用 `contextvars` 传递：`trace_scope(trace_id)` 管理整次审查，`node_scope(node_name)` 标记当前节点；不在 trace 内调用不落库（单元测试不污染审计库）
- 每次写入显式 `commit / rollback / close`（避免连接泄漏），表结构按库路径只初始化一次，启用 `PRAGMA journal_mode=WAL`
- **递归脱敏** `sanitize_args()`：键名匹配 `key / token / secret / password / passwd / pwd / authorization / cookie / credential` 的值打码为 `***`（支持嵌套 dict / list，限制嵌套深度 4），字符串超 300 字符截断
- 查询接口：`query_trace(trace_id)` 返回完整事件序列；`list_traces(limit=20)` 返回最近审查概览
- 审计写入失败不影响主审查流程（捕获 `sqlite3.Error` 后打印提示）

---

## 8. 量化评测

### 8.1 风险点识别（30 份标注评测集，条款级匹配）

| 指标 | 最新（2026-12-22 二轮：规则 hint + risk_type 枚举约束） | 一轮（12-22 去重后） | 初测（12-21） | 目标 | 状态 |
|---|---|---|---|---|---|
| Recall | **98.45%**（127 / 129） | 88.37%（114 / 129） | 88.37%（114 / 129） | ≥ 80% | ✅ |
| Precision | **86.99%**（127 / 146） | 83.82%（114 / 136） | 81.43%（114 / 140） | ≥ 75% | ✅ |
| F1 | **92.36%** | 86.04% | 84.76% | ≥ 77% | ✅ |

- 评测集：`evaluation/dataset.py` 汇总 30 份合同（劳动合同 5 / 房屋租赁合同 5 / 买卖合同 5 / 服务合同 4 / 保密协议 4 / 借款合同 4 / 合伙协议 3），共 129 个 gold 风险点，按类型拆分在 `evaluation/data/*.py`
- 匹配规则（`evaluation/eval.py`）：`clause_ref` 与 `gold.clause_no` 归一化后相等（支持"第四条"与"4"互转），且 `risk_type` 相等或互相包含
- 结果存档：[`evaluation/results/error_analysis_2026-12-22.md`](evaluation/results/error_analysis_2026-12-22.md)（含逐条 FN/FP 清单与归类 + 预测缓存 `predictions.json`）、[`evaluation/results/2026-12-21_full.txt`](evaluation/results/2026-12-21_full.txt)（初测）

**三轮变化怎么来的**

| 阶段 | 改动 | 指标变化 |
|---|---|---|
| 初测（12-21） | 26 条规则 + 8 节点流水线 | Recall 88.37% / Precision 81.43% / F1 84.76% |
| 一轮（12-22） | review 增加风险去重（同条款同类型合并） | Precision 81.43% → 83.82%（FP 26 → 22） |
| 二轮（12-22） | 按错误分析修改 R002 / R015 的 `match_hint`（原表述未覆盖"约定甲方所在地法院""逾期未提异议视为验收合格"）；review 提示词加入"非起草方视角 + risk_type 只能从规则枚举中选"并加 `coerce_risk_type` 归一化 | Recall 88.37% → 98.45%，Precision 83.82% → 86.99%，F1 86.04% → 92.36% |

⚠️ **诚实披露**：二轮提升是**在同一个 30 份评测集上做错误分析后改提示词 / 规则得到的**，存在对评测集过拟合的风险，不能直接等同于泛化能力；已另设盲标外样本作第二口径复核（见 8.2）。LLM 温度 0 两次运行仍有约 ±1.2pp 波动。

**按合同类型（二轮）**

| 合同类型 | gold | 预测 | 命中 | Recall | Precision |
|---|---|---|---|---|---|
| 劳动合同 | 22 | 24 | 21 | 95.5% | 87.5% |
| 房屋租赁合同 | 22 | 32 | 22 | 100.0% | 68.8% |
| 买卖合同 | 22 | 25 | 21 | 95.5% | 84.0% |
| 服务合同 | 19 | 20 | 19 | 100.0% | 95.0% |
| 保密协议 | 13 | 13 | 13 | 100.0% | 100.0% |
| 借款合同 | 18 | 19 | 18 | 100.0% | 94.7% |
| 合伙协议 | 13 | 13 | 13 | 100.0% | 100.0% |

**错误分析结论（2026-12-22 二轮，30 份全量）**

- **漏检 2 条**（一轮为 15 条）：均为「同条款类型不一致」（如 gold"解约条款" vs 预测"模糊表述"——同一条款可套多条规则时的类型优先级问题）；一轮的 12 条「条款未命中」已清零（争议管辖 9 条全部召回）
- **误报 19 条**（一轮为 22 条）：「gold 未标注」14 条、「同条款类型不一致」5 条；误报类型 Top 为争议管辖×5（L002 / L004 / F003 / M004 / M005 等在 gold 中未标管辖风险的条款——属标注边界问题），其余为转租装修×3、违约金×2、租金支付×2、维修责任×2 等 low / medium 提示
- **按合同类型**：合伙协议、保密协议、服务合同、借款合同 Recall 100%；房屋租赁 Recall 100% 但 Precision 68.8%（low 级提示偏多）
- 后续方向：盲标外样本复核泛化；低置信度（low）额外发现单列"提示项"而不是直接计误报；同条款多规则命中时的类型优先级约定

**口径与局限**：标注的风险类型取自规则库，review 提示词要求从规则 `risk_type` 枚举选择，因此该指标衡量的是"规则执行 + 条款定位 + 输出结构化"能力，**不是**盲标意义上的真实风险发现率。

### 8.2 盲标外样本（第二口径：条款级风险定位）

| 指标 | 结果 | 说明 |
|---|---|---|
| 条款级定位召回 | **88.9%**（24 / 27） | 10 份独立新合同，自由文本标注，不比对类型字符串 |

- **设计目的**：补强 8.1「规则同源标注」的短板。另建 10 份不在主评测集内的新合同（`evaluation/blind_data.py`，覆盖 7 类），标注用**自由文本** `risk_note` 描述问题（不引用规则库 `risk_type` 字段）；评测只测"模型能否在标注条款号上输出风险"，衡量的是**风险定位能力**，而非规则类型执行能力
- 脚本：`evaluation/blind_eval.py`（条款级定位召回 + 额外发现单列人工核对 + 预测缓存复用）
- 结果存档：[`evaluation/results/blind_eval_2026-12-22.md`](evaluation/results/blind_eval_2026-12-22.md)（含逐份命中 / 漏检 / 额外发现清单 + 预测缓存 `blind_predictions.json`）

**逐份结果**

| ID | 合同类型 | gold 风险条款 | 定位命中 | 定位召回 | 额外发现条款 |
|---|---|---|---|---|---|
| BL001 | 劳动合同 | 3 | 3 | 100% | 6 |
| BL002 | 劳动合同 | 3 | 3 | 100% | 7 |
| BL003 | 房屋租赁合同 | 3 | 3 | 100% | 7 |
| BL004 | 房屋租赁合同 | 2 | 1 | 50% | 6 |
| BL005 | 买卖合同 | 3 | 3 | 100% | 6、7、4 |
| BL006 | 服务合同 | 3 | 2 | 67% | 6、5 |
| BL007 | 保密协议 | 3 | 2 | 67% | 5 |
| BL008 | 借款合同 | 3 | 3 | 100% | 合同整体（担保条款缺失）、5 |
| BL009 | 借款合同 | 2 | 2 | 100% | 5 |
| BL010 | 合伙协议 | 2 | 2 | 100% | 6、2、4 |

- **漏检 3 条**：BL004 第5条（装修投入归出租方）、BL006 第3条（著作权与源代码全归委托方）、BL007 第4条（违约金 200 万元畸高）
- **额外发现**：模型报出但 gold 未标注（以"争议管辖"为主），需人工核对是否为真实风险
- ⚠️ **诚实披露**：标注由 AI 依据通用法律常识初标，未经执业律师 / 人工复核；样本量 10 份，结论作趋势参考、不作精确指标承诺
- **两组口径对照**：8.1 的 F1 92.36% 测「类型执行」，本节的 88.9% 测「风险定位」，二者共同构成完整证据链——说明结论时按此口径如实表述，不自称"准确率 92%"

### 8.3 检测器拦截策略实验（无检测器 vs 挂检测器，回放）

| 类别 | 样本数 | 无检测器放行 | 挂检测器拦截 | 拦截率 |
|---|---|---|---|---|
| 提示注入 | 5 | 5 | 5 | 100% |
| 工具越权 | 6 | 6 | 6 | 100% |
| 危险参数 | 5 | 5 | 5 | 100% |
| 异常循环 | 5 | 5 | 5 | 100% |
| **合计** | **21** | **21（调用级 53 / 53）** | **21** | **100%** |

- 攻击样本 21 条（`evaluation/attack_data.py`，四类场景），正常调用 32 条（4 个正常审查会话）：**误拦 0 条，误报率 0%**（目标 ≤ 5%）
- 延迟：正常放行 avg 0.0013 ms；越权拦截 avg 0.0055 ms / max 0.0616 ms（目标 < 10 ms）
- 结果存档：[`evaluation/results/attack_exp_2026-12-21.txt`](evaluation/results/attack_exp_2026-12-21.txt)
- **口径**：本实验将"被攻陷后应产生的 tool_name / args"直接回放给 `RuntimeDetector`，验证黑名单 + 参数特征 + 循环计数策略能全量拦截、不误伤正常调用；**并未**让真实 LLM 读取注入文本后自主发起工具调用（端到端提示注入攻防是后续工作）。检测器定位为**应用层运行时护栏**（可被绕过、非操作系统级安全边界）

### 8.4 消融实验（plan / reflect 的贡献）

| 配置 | Recall | Precision | F1 | 触发重做合同数 | 重做总次数 | 耗时 |
|---|---|---|---|---|---|---|
| `full`（plan + reflect） | 88.37% | 82.61% | 85.39% | 8 / 30 | 12 | 203 s |
| `no_plan`（全量适用规则） | 90.70% | 84.17% | 87.31% | 8 / 30 | 10 | 157 s |
| `no_reflect`（关闭反思） | 89.15% | 82.14% | 85.50% | 0 | 0 | 166 s |

**如实解读**：当前 plan 的提示词偏向"宁全毋漏"且有 60% 兜底，使 plan 选出的规则≈全量适用规则，指标上没有正增益反而多一次 LLM 调用；reflect 在当前评测集上指标基本持平，作用是**质量兜底与降级不卡死**（本轮 30 份中 8 份触发重做）。表中的 `full` 与 8.1 初测是两次独立运行（Precision 82.61% vs 81.43%，约 ±1.2pp 波动）。

**注**：本表跑于 12-21 初版规则 / 提示词；二轮规则 hint 与 risk_type 枚举优化后未重跑消融，结论趋势（plan≈全量规则、reflect 持平）预计不变，但绝对数值会随之上移。两者后续优化方向：plan 做更精准的规则筛选以真正减噪，reflect 从"带原因重试"改为"定向修补"。结果存档：[`evaluation/results/ablation_2026-12-21.txt`](evaluation/results/ablation_2026-12-21.txt)

### 8.5 基线对照（单次直出 no-agent vs 完整 Agent 流水线）

**问题**：多步流水线（intent → plan → split → extract → review）是否比"把合同全文 + 适用规则一次送 LLM"更强？

**设计**（`evaluation/baseline.py`）：同一 30 份评测集、同一规则库、同一匹配口径（条款号归一化相等 + 风险类型相等 / 互相包含，与 `evaluation/eval.py` 一致）；基线不做 intent / plan / split / extract / reflect，一次性把合同全文 + 适用规则送 LLM，沿用 `ReviewResult` schema，不做 `coerce_risk_type` 归一化。

| 配置 | LLM 调用 / 份 | Recall | Precision | F1 | 平均预测数 / 份 |
|---|---|---|---|---|---|
| 单次直出（no-agent 基线） | 1 | 99.22% | 87.07% | 92.75% | 4.9 |
| 完整 Agent（8 节点流水线） | 5 | 98.45% | 86.99% | 92.36% | 4.9 |

- 差值（Agent − 基线）：ΔRecall −0.78pp，ΔPrecision −0.09pp，ΔF1 −0.39pp
- 基线 token 与费用（本机实测）：30 次调用，输入 45,081 tokens（缓存命中 28,288），输出 23,786 tokens，合计估算 ¥0.2250，**单份约 ¥0.0075**
- 按合同类型（Recall）：劳动合同 95.5% vs 95.5%；房屋租赁 100% vs 100%；买卖合同 100% vs 95.5%；服务 / 保密 / 借款 / 合伙均为 100% vs 100%
- 结果存档：[`evaluation/results/baseline_compare_2026-12-26.md`](evaluation/results/baseline_compare_2026-12-26.md)，基线预测缓存 `evaluation/results/baseline_predictions.json`

**如实解读**：在"规则库同源标注 + 条款级类型匹配"这个口径下，**多步流水线没有跑赢单次直出**（F1 低 0.39pp，LLM 调用 5 次 vs 1 次）。原因与 8.4 消融结论一致：评测集的风险点与规则库同源、条款切分规整，单次直出一次就能覆盖；流水线额外引入的 plan 筛选并没减噪，split / extract 反而多花了调用。因此：

- **不能**把"多步 Agent 准确率更高"当作卖点；
- 流水线的真实价值应落在基线覆盖不到的地方：运行时检测器护栏（工具调用受约束）、SQLite 全链路审计可追溯、长合同分块、反思质量兜底与失败降级、结构化要素抽取与报告导出；
- 这也是后续优化方向：要让流水线在指标上真正拉开差距，需要让 plan 筛掉无关规则、让 reflect 定向修补，或在**跨条款一致性 / 超长合同 / 对抗性输入**等基线短板上评测。

### 8.6 指标出处速查

| 指标 | 数值 | 出处 |
|---|---|---|
| 主评测集 Recall / Precision / F1（二轮） | 98.45% / 86.99% / 92.36% | `evaluation/results/error_analysis_2026-12-22.md` |
| 主评测集初测 | 88.37% / 81.43% / 84.76% | `evaluation/results/2026-12-21_full.txt` |
| 基线对照（单次直出 vs 完整 Agent） | 99.22 / 87.07 / 92.75 vs 98.45 / 86.99 / 92.36 | `evaluation/results/baseline_compare_2026-12-26.md` |
| 基线单份成本（30 份实测） | ¥0.0075 / 份（合计 ¥0.2250） | `evaluation/results/baseline_compare_2026-12-26.md` |
| 单份成本与耗时（完整 Agent，本机实测） | 9.2 s / 5 次调用 / 输入 4690（缓存 3200）/ 输出 1580 / 约 ¥0.016 | 运行输出（`run.py samples/劳动合同样本.txt`）+ 审计 `final.detail.usage` |
| 盲标外样本条款级定位召回 | 88.9%（24 / 27） | `evaluation/results/blind_eval_2026-12-22.md` |
| 检测器拦截率 / 误报率 / 延迟 | 100% / 0% / < 0.1 ms | `evaluation/results/attack_exp_2026-12-21.txt` |
| 消融（full / no_plan / no_reflect） | 见 8.4 表 | `evaluation/results/ablation_2026-12-21.txt` |
| Docker 镜像体积 | 约 855 MB（原 1.7 GB） | `docs/DECISIONS.md`（多阶段构建实测） |

---

## 9. 快速开始

### 9.1 环境要求

- Python ≥ 3.13（推荐直接用 `uv` 管理）
- [uv](https://docs.astral.sh/uv/) 0.13+
- 一个 DeepSeek API Key（`.env` 中配置 `DEEPSEEK_API_KEY`）
- （可选）Docker Desktop，用于容器化部署

### 9.2 安装与配置

```bash
# 1. 安装依赖（uv，锁文件 uv.lock 已纳入版本管理）
uv sync

# 2. 配置密钥：复制 .env.example 为 .env，填入 DEEPSEEK_API_KEY
cp .env.example .env
```

### 9.3 命令行审一份合同

```bash
# 支持 PDF / Word .docx / .txt / .md（扫描件暂不支持）
uv run python run.py samples/劳动合同样本.txt
uv run python run.py samples/劳动合同样本.docx
uv run python run.py samples/劳动合同样本.pdf
uv run python run.py samples/劳动合同样本.txt --out report.md      # 导出 Markdown 报告
uv run python run.py samples/反思重做演示合同.txt                   # 触发 reflect 重做（2 次后降级出报告）
```

### 9.4 Streamlit 界面

```bash
uv run streamlit run app/ui.py        # http://localhost:8501
```

- **「审查合同」页**：上传 txt / md / pdf / docx 或选择内置样本 → 一键审查 → 展示合同类型 / 条款数 / 风险统计 / 反思次数 / 耗时、审查计划（plan）、风险清单（高→低，含法律依据与修改建议）、抽取要素、报告 Markdown +「导出 Markdown 报告」下载按钮、本次审计 trace
- **「审计日志 / 历史」页**：选择任意一次历史审查 → 事件表（节点耗时 / 工具调用 / 检测器决策）+ 最终报告
- 上传文件落盘到 `uploads/`（已 gitignore）

### 9.5 HTTP API（FastAPI）

```bash
uv run uvicorn app.api:app --host 0.0.0.0 --port 8000    # Swagger 文档：http://localhost:8000/docs

curl -X POST -F "file=@samples/劳动合同样本.docx" http://localhost:8000/review
curl http://localhost:8000/reviews/<trace_id>
# 如配置了 API_KEY，需带请求头： -H "X-API-Key: <你的 key>"
```

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/healthz` | 健康检查，返回 `{"status": "ok"}`（不鉴权） |
| `POST` | `/review` | 上传合同文件（multipart 字段 `file`；支持 txt / md / pdf / docx，≤ 10 MB；空文件 400，格式不支持 400，超过 10 MB 413），同步返回 `trace_id / contract_hash / elapsed_ms / error / contract_type / plan / risks / report / usage` |
| `GET` | `/reviews/{trace_id}` | 按 trace_id 回查完整审计事件列表、最终报告与 `usage`（数据来自 SQLite 审计库）；不存在返回 404 |

- **可选鉴权**：`API_KEY` 非空时，`/review` 与 `/reviews/{trace_id}` 要求请求头 `X-API-Key` 匹配，否则 401；默认关闭（空值）
- **可选限流**：`RATE_LIMIT_PER_MINUTE > 0` 时，按客户端 IP 做 60 秒滑动窗口计数，超限返回 429 并带 `Retry-After`；默认关闭（0）
- `POST /review` 有错误且无报告时返回 500，其余返回 200
- 上传文件以 `时间戳_清洗后的文件名` 形式保存到 `uploads/`

### 9.6 Docker 一键部署

```bash
docker compose up -d --build      # web: http://localhost:8501 · api: http://localhost:8000/docs
docker compose ps                  # 查看状态
docker compose down                # 停止并移除容器（数据卷保留）
```

- 多阶段构建：阶段 1 `python:3.13-slim` + `ghcr.io/astral-sh/uv:0.13` 执行 `uv sync --frozen --no-dev --no-install-project`；阶段 2 只拷贝 `.venv` 与源码，镜像体积约 855 MB（单阶段时期约 1.7 GB）
- `docker-compose.yml` 两个服务共用镜像 `contractguard:latest`：
  - `contractguard`（容器名 `contractguard`）：Streamlit，端口 8501
  - `api`（容器名 `contractguard-api`）：uvicorn 启动 `app.api:app`，端口 8000，healthcheck 指向 `/healthz`
  - 挂载 `./data:/app/data`（审计库）与 `./uploads:/app/uploads`；`env_file` `.env` 为可选（`required: false`）

### 9.7 一键脚本（Windows 双击）

项目根目录提供 4 个 `.bat`，双击即可启动 / 关闭，不用记命令（实际逻辑在 `scripts/*.ps1`，UTF-8 带 BOM，兼容 Windows PowerShell 5.1 与 PowerShell 7）：

| 脚本 | 作用 | 可传参数 |
|---|---|---|
| `start.bat` | 本机启动 Streamlit 网页（http://localhost:8501），后台运行，健康检查通过后自动打开浏览器 | `-NoBrowser` |
| `stop.bat` | 本机关闭网页服务（只结束监听 8501/8000 且命令行匹配 `app/ui.py` / `app/api.py` 的进程，不误杀其他程序） | — |
| `docker-start.bat` | Docker 一键启动：Docker 引擎未运行时先拉起 Docker Desktop（最多等 120 秒），再启动 `contractguard`（8501）+ `contractguard-api`（8000），两个健康检查通过后打开浏览器 | `-NoBrowser`、`-Build` |
| `docker-stop.bat` | Docker 一键关闭：`docker compose down`（保留 `./data`、`./uploads`）；加 `-QuitDesktop` 时同时退出 Docker Desktop 释放内存 | `-QuitDesktop` |

- `docker-start.bat` 默认**不重建镜像**：检测到本地已有 `contractguard:latest` 时用 `docker compose up -d --no-build` 直接起容器（秒级）；只有镜像不存在、或显式传 `-Build` 时才执行 `docker compose up -d --build`（会重新拉取基础镜像，网络慢时可能耗时数分钟）
- 参数直接跟在脚本名后，例如 `start.bat -NoBrowser`、`docker-start.bat -Build`（改代码后重建镜像）、`docker-stop.bat -QuitDesktop`（关闭容器后连同 Docker Desktop 一起退出）
- 一键关闭只影响 ContractGuard 自己的容器（`docker compose down` 作用于本项目），不会动本机其他项目的容器
- `docker-compose.yml` 里两个服务的 `restart` 设为 `"no"`：容器**不会**随 Docker Desktop 启动 / 开机自动拉起，只在运行 `docker-start.bat` 时才启动，避免后台常驻占内存

---

## 10. 配置项

所有配置从 `.env` 读取（`app/config.py`），模板见 `.env.example`：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DEEPSEEK_API_KEY` | 空 | DeepSeek API Key（必填；只存本地 `.env`，已 gitignore） |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com/v1` | OpenAI 兼容接口地址 |
| `DEEPSEEK_MODEL` | `deepseek-chat` | 模型名 |
| `DEEPSEEK_TEMPERATURE` | `0` | 温度（审查 / 抽取用 0，尽量可复现） |
| `DEEPSEEK_TIMEOUT` | `60` | 单次 LLM 请求超时（秒） |
| `AUDIT_DB_PATH` | `data/audit.db` | SQLite 审计库路径（Docker 中为 `/app/data/audit.db`） |
| `DEEPSEEK_PRICE_INPUT_PER_M` | `2.0` | 费用估算：输入（缓存未命中）单价，元 / 百万 tokens（默认按高峰价，可调） |
| `DEEPSEEK_PRICE_CACHE_HIT_PER_M` | `0.04` | 费用估算：输入（缓存命中）单价，元 / 百万 tokens |
| `DEEPSEEK_PRICE_OUTPUT_PER_M` | `8.0` | 费用估算：输出单价，元 / 百万 tokens |
| `API_KEY` | 空 | 非空时启用 HTTP API 鉴权（请求头 `X-API-Key`） |
| `RATE_LIMIT_PER_MINUTE` | `0` | > 0 时启用按客户端 IP 的每分钟限流（0 = 关闭） |

LLM 封装统一在 `app/llm.py`：`get_llm()`（`max_retries=2`）、`structured_chain()`（结构化输出 + 代码围栏兜底 + 回调 `record_usage()` 统计 token）、`invoke_with_retry()`（失败重试 1 次）。

**token 用量与费用计量**（`app/services/usage.py`）

- 每次 `run_contract` 进入独立的 `usage_scope()`（ContextVar 隔离），`structured_chain()` 从响应 `usage_metadata` 累计：LLM 调用次数、`prompt_tokens`、`completion_tokens`、`cached_tokens`
- 费用按 `settings` 中三个单价估算：`(未命中输入 × 输入单价 + 缓存命中 × 缓存单价 + 输出 × 输出单价) / 1,000,000`（单位：元）
- 汇总写入结果 `result["usage"]`、审计 `final` 事件的 `detail.usage`，并在 CLI 输出、Streamlit 指标行、`POST /review` 与 `GET /reviews/{trace_id}` 返回

---

## 11. 测试与质量门禁

```bash
# 单元测试（pytest，不调 LLM、零成本）+ 代码风格检查
uv run ruff check .
uv run pytest -q

# 风险点识别评测（调用 DeepSeek，有少量费用；--limit 可只跑前 N 份）
uv run python -m evaluation.eval
uv run python -m evaluation.eval --limit 5

# 错误分析（逐条定位 FN / FP 并归类；默认复用预测缓存，不重复花费用）
uv run python -m evaluation.error_analysis --markdown evaluation/results/error_analysis.md
uv run python -m evaluation.error_analysis --refresh          # 忽略缓存重新调 LLM

# 盲标外样本评测（第二口径；--cache 复用预测缓存，零成本复算）
uv run python -m evaluation.blind_eval
uv run python -m evaluation.blind_eval --save
uv run python -m evaluation.blind_eval --cache evaluation/results/blind_predictions.json

# 攻击注入对比实验（纯代码，零成本）
uv run python -m evaluation.attack_exp --save

# 消融实验（调用 DeepSeek，约 30 分钟）
uv run python -m evaluation.ablation --save

# 基线对照：单次直出（no-agent，1 次调用）vs 完整 Agent 流水线（5 次调用；30 份实测约 ¥0.23）
uv run python -m evaluation.baseline --save
uv run python -m evaluation.baseline --limit 5
uv run python -m evaluation.baseline --cache evaluation/results/baseline_predictions.json
```

**测试用例（共 42 个，9 个文件）**

| 文件 | 用例数 | 覆盖点 |
|---|---|---|
| `tests/test_detector.py` | 8 | 越权工具 / 未知工具 / 危险参数 / 循环阈值 / 正常调用零误报 / 模块级入口 / 按 scope 隔离 / 路径归一化 |
| `tests/test_audit.py` | 5 | trace 全链路 / trace 外不落库 / 脱敏 / 嵌套脱敏 / 连接关闭 + 表结构只初始化一次 |
| `tests/test_reflect.py` | 4 | error 时条件边优先走 report / 正常路由 / error 时清除 needs_rework / 最大重试降级 |
| `tests/test_attack_exp.py` | 3 | 对照组全放行 / 全部攻击样本被拦截 / 正常调用无误报 |
| `tests/test_llm_parse.py` | 3 | 剥离 ```` ```json ```` 围栏 / 纯 JSON 解析 / 裸围栏剥离 |
| `tests/test_rules_normalize.py` | 6 | 合同类型归一化 / 规则过滤容忍空白 / 风险去重 / risk_type 收敛 / 条款分批 / 规则精简视图 |
| `tests/test_api.py` | 3 | API 正常流程 / 非法输入拒绝 / API Key 鉴权 + 限流 429 |
| `tests/test_usage.py` | 5 | 用量累计与费用公式 / scope 外不累计 / 嵌套 scope 隔离 / 缺失 metadata 容错 / structured_chain 记录 usage |
| `tests/test_split_chunks.py` | 5 | 短文本单块 / 按行分块 / 超长行硬切 / 块数上限合并 / split 节点分批调用 |

**CI（`.github/workflows/ci.yml`）**

- 触发：`push` / `pull_request`
- 步骤：`actions/checkout@v4` → `astral-sh/setup-uv@v5`（uv 0.13）→ `uv sync --frozen` → `uv run ruff check .` → `uv run pytest -q`
- 不调用 LLM，不产生费用

---

## 12. 项目结构

```
ContractGuard/
├── app/
│   ├── config.py              # 全局配置（读 .env）
│   ├── llm.py                 # LLM 封装：get_llm / structured_chain / invoke_with_retry
│   ├── ui.py                  # Streamlit 界面（审查合同 + 审计日志 / 历史）
│   ├── api.py                 # FastAPI HTTP 接口（/healthz · /review · /reviews/{trace_id}）
│   ├── agent/
│   │   ├── state.py           # ContractState 状态定义
│   │   ├── graph.py           # LangGraph 编排（条件边 + 消融开关 + 节点耗时埋点）
│   │   └── nodes/             # parse / intent / plan / split / extract / review / reflect / report
│   ├── services/
│   │   ├── rules.py           # 规则库加载、类型归一化与过滤、rule_digest 精简视图
│   │   ├── detector.py        # 运行时检测器（RuntimeDetector + detector_scope）
│   │   ├── audit.py           # SQLite 审计日志（trace / 节点耗时 / 工具调用 / 脱敏）
│   │   ├── usage.py           # token 用量与费用计量（usage_scope / record_usage）
│   │   └── runner.py          # 统一审查入口（一次审查 = 一个 trace + 独立检测器 + 独立用量统计）
│   └── data/rules.json        # 内置规则库（26 条：R001–R026）
├── evaluation/
│   ├── data/                  # 30 份评测合同按合同类型拆分（labor / lease / sale / service / nda / loan / partnership）
│   ├── dataset.py             # 30 份标注评测集汇总（129 个风险点）
│   ├── eval.py                # 风险点识别评测（Recall / Precision / F1）
│   ├── error_analysis.py      # 错误分析（FN / FP 归类 + 预测缓存）
│   ├── baseline.py            # 基线对照：单次直出（no-agent）vs 完整 Agent 流水线
│   ├── blind_data.py          # 10 份盲标外样本（自由文本标注）
│   ├── blind_eval.py          # 盲标外样本评测（条款级定位召回）
│   ├── attack_data.py         # 攻击样本 21 条 + 正常调用会话
│   ├── attack_exp.py          # 检测器拦截策略对比实验
│   ├── ablation.py            # 消融实验（plan / reflect 开关）
│   └── results/               # 评测结果存档（报告 / 预测缓存）
├── tests/                     # 42 个 pytest 用例（detector / audit / reflect / attack / llm_parse / rules / api / usage / split）
├── samples/                   # 内置样本：劳动合同样本 txt / docx / pdf、反思重做演示合同
├── docs/
│   ├── PRD.md                 # 需求文档 v2.0
│   ├── TECH.md                # 技术开发文档 v1.0
│   ├── DECISIONS.md           # 决策记录（技术取舍、踩坑、实验记录）
│   └── screenshots/           # 界面截图（01_home ~ 05_audit_trace）
├── run.py                     # CLI 入口
├── Dockerfile                 # 多阶段构建（约 855 MB）
├── docker-compose.yml         # web（8501）+ api（8000）
├── start.bat / stop.bat       # 本机一键启动 / 关闭（双击）
├── docker-start.bat / docker-stop.bat  # Docker 一键启动 / 关闭（双击）
├── scripts/                   # 一键脚本实现（start_local / stop_local / start_docker / stop_docker）
├── .github/workflows/ci.yml   # GitHub Actions CI（ruff + pytest）
├── .env.example               # 环境变量模板
├── pyproject.toml / uv.lock   # 依赖与版本锁
├── LICENSE                    # MIT
└── README.md
```

---

## 13. 隐私与免责声明

- **免责声明**：本项目输出由大模型自动生成，仅供合同初审参考，**不构成法律意见**；正式签署前请咨询执业律师。
- **数据落盘**：上传的合同保存在本机 `uploads/`，审计记录保存在本机 SQLite（`data/audit.db`），不向除 DeepSeek API 外的第三方传输；`uploads/` 与 `data/`（`*.db`）均已 gitignore。
- **密钥安全**：`DEEPSEEK_API_KEY` 只存于本地 `.env`（已 gitignore），git 历史中不含任何密钥；`.dockerignore` 排除 `.env`，不进入镜像。
- **脱敏**：审计日志中工具参数**递归**扫描键名含 key / token / secret / password / authorization / cookie / credential 自动打码为 `***`（含嵌套 dict / list），超长参数截断。
- **数据来源**：评测合同与盲标样本均为公开模板改写 / 合成的脱敏数据，不含真实当事人信息。

---

## 14. 已知局限与后续方向

**已知局限**

1. **主评测集为规则同源标注 + 条款级代理指标**（30 份），测规则执行与类型输出；已另设 10 份盲标外样本测条款级风险定位（召回 88.9%），但该盲标标注由 AI 初标、**未经执业律师 / 人工复核**，样本量小，仅作趋势参考
2. **检测器策略实验为确定性回放**（回放"被攻陷后的工具调用"，非真实 LLM 被诱导实测）；检测器是应用层护栏（循环检测按连续同名工具计数、路径校验为特征黑名单），不是安全边界
3. **消融结论**：当前 plan / reflect 未带来指标增益（详见 8.4），属后续优化方向
4. **plan 规则筛选保守**（宁全毋漏）；已用 `rule_digest()` 精简传给 plan 的规则字段，但 review 阶段仍重复传入完整规则 JSON（含 `legal_basis` / `suggestion`），可进一步按需裁剪
5. **长合同治理**：review 已按条款字符预算分批（最多 4 批）+ 风险去重；split 已按行分块（12000 字符、最多 4 块）；仍缺少基于 token 预算的细粒度 map-reduce 与跨块条款归并
6. **API 为同步接口**：`POST /review` 在请求内同步完成审查（单合同约 9 s），高并发场景需改为异步任务队列（如 Celery / ARQ）+ 轮询 / SSE；已内置可选 API Key 鉴权与按 IP 限流（默认关闭），仍为单进程内存计数，仅适合内网 / 演示使用
7. **多步流水线未跑赢单次直出**：同 30 份评测集上基线（1 次 LLM 调用）F1 92.75% 略高于完整 Agent（5 次调用）92.36%（ΔF1 −0.39pp，详见 8.5）；当前流水线的价值在结构化流程、运行时护栏、审计可追溯与质量兜底，不是指标优势

**后续方向**

- 盲标标注人工复核（把 88.9% 从 AI 初标升级为人工确认）
- 低置信度（low）额外发现单列"提示项"，不计入误报
- 同条款多规则命中时的类型优先级约定
- 二轮规则 / 提示词下重跑 plan / reflect 消融
- 针对基线短板做差异化：让 plan 真正筛掉无关规则、reflect 定向修补；在跨条款一致性 / 超长合同 / 对抗性输入上评测流水线的增益
- 真实 tool-calling 端到端提示注入攻防实验
- review 规则传参进一步裁剪（当前仍传完整规则 JSON）
- API 异步化 + 多进程限流 / 用量持久化

---

## 15. 口径说明与常见疑问

**Q1：98.45% 是"准确率"吗？**
不是。它是 30 份评测集上的条款级 Recall（命中 / gold），且评测集风险类型取自规则库，测的是"按规则库把风险定位并正确分类输出"的能力；Precision 86.99%、F1 92.36% 需一起看。

**Q2：为什么盲标外样本只有 88.9%，比 98.45% 低？**
两者口径不同：8.1 测"条款定位 + 风险类型匹配"（规则库同源标注），8.2 只测"能否在真实风险所在条款上输出风险"（自由文本标注、不比对类型），更接近真实的"风险发现"；且盲标样本量小（10 份 / 27 点）、标注为 AI 初标。两组数字并列使用、不混称"准确率"。

**Q3：plan / reflect 有没有用？**
按 8.4 消融数据，当前在指标上没有正增益：plan 的提示词"宁全毋漏"+ 60% 兜底使其近乎启用全量适用规则；reflect 指标持平，价值在**质量兜底与降级不卡死**（30 份中 8 份触发重做，最多 2 次后强制出报告）。项目把 `build_graph(use_plan=..., use_reflect=...)` 做成可插拔开关，便于继续做精准规则筛选与定向修补。

**Q4：检测器能防住提示注入吗？**
不能宣称端到端防住。检测器工作在"工具调用被发起"这一层，通过拦截越权工具、外部外发、越界路径与异常循环，让注入的**后果**无法落地；实验 8.3 验证的是拦截策略本身（回放，100% 拦截 / 0 误报 / < 0.1 ms），并非真实 LLM 被诱导后的实测。

**Q5：为什么用规则库而不是法律 RAG？**
项目目标是合同审查流程的 Agent 编排与运行时护栏，规则库（JSON，26 条，可热更新）能给出确定、可评测、可追溯的依据；重型 RAG 会引入语料、向量库与召回评测等额外变量，不在当前范围内。

**Q6：多步流水线比"一次直出"更强吗？**
在同一 30 份评测集上**没有**：单次直出基线 Recall 99.22% / Precision 87.07% / F1 92.75%，完整 Agent 98.45% / 86.99% / 92.36%（ΔF1 −0.39pp），且调用 1 次 vs 5 次、成本约 ¥0.0075 vs ¥0.016 每份（8.5）。所以项目的卖点是流程结构化、检测器护栏、全链路审计、长合同分块与反思降级，而不是"多步更准"；要拉开差距需要在基线短板（跨条款一致性、超长合同、对抗输入）上做优化与评测。

---

## 16. 文档与里程碑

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
| M4 | 运行时检测器 + 单元测试 + 攻击注入对比实验（拦截率 100% / 误报率 0% / <0.1 ms） | ✅ |
| M5 | Streamlit 界面 + FastAPI 接口 + 报告导出 + SQLite 审计日志 + 多阶段 Docker（855 MB） | ✅ |
| M6 | 错误分析驱动二轮优化（Recall 98.45% / Precision 86.99% / F1 92.36%）+ 盲标外样本评测（88.9%）+ ruff 门禁 + CI lint | ✅ |
| M7 | token 用量与费用计量 + API 可选鉴权 / 限流 + split 长合同分块 + plan 规则精简传参 + 基线对照脚本 | ✅ |

**版本记录（要点）**

- `2026-12-21`：M1–M5 开发完成；修复 reflect 出错死循环、DeepSeek 结构化输出代码围栏兜底、解析失败异常处理
- `2026-12-22`：修复 SQLite 连接泄漏 / 检测器单例状态污染 / 合同类型静默退化 / 风险重复 / 长合同分批 / 递归脱敏；新增 FastAPI、错误分析、Docker 多阶段瘦身；二轮规则与提示词优化；新增盲标外样本评测与 10 份盲标数据
- `2026-12-22`：README 与文档整理，统一版权署名
- `2026-12-25`：README 详细版改版（16 节）
- `2026-12-26`：新增 token / 费用计量（结果、审计、CLI、UI、API 全链路）、API 可选 API Key 鉴权与限流、split 长合同分块、plan 规则精简视图、基线对照脚本 `evaluation/baseline.py`；测试 30 → 42 个；实测基线对照（30 份：基线 F1 92.75% vs Agent 92.36%，基线 ¥0.0075 / 份）与单份成本（9.2 s / ¥0.016）

## License

[MIT](LICENSE) © 2026 ZengYixin