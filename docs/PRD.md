# 合同审查 Agent（ContractGuard）需求文档

| 项目 | 内容 |
|---|---|
| 文档版本 | v2.1（2026-12-28 补充 v2 tool-calling 引擎） |
| 编写日期 | 2026-12-21 |
| 状态 | 已定稿 |
| 代码目录 | `F:\WorkPlace\ContractGuard` |
| 配套文档 | `docs/TECH.md`（技术开发文档，与本文档共同作为开发契约） |

> 本文档与 `docs/TECH.md` 是后续开发的唯一依据。任何开发前先读这两份文档，结论记入 `docs/DECISIONS.md`。

---

## 1. 项目概述

### 1.1 定位

面向法律场景的**多步 Agent**：用户上传一份合同，Agent 自主规划审查维度、解析文档、逐条审查、在质量不足时反思重做，最终输出带风险等级与修改建议的审查报告。全程每次工具调用受**运行时检测器**约束，效果由**量化评测集**验证。

v2（2026-12-28）新增默认引擎 **agent**：8 个工具带 JSON Schema 交给模型，主循环由模型 `tool_calls` 驱动，模型自己决定调哪个工具、调几次、何时结束；旧 8 节点流水线保留为 `workflow` 引擎与降级回退（`engine=agent_fallback`）。

### 1.2 核心价值（为什么它不是一个"小工具"）

项目的价值不在功能数量，而在 **Agent 深度**，四根支柱：

1. **会规划（plan）**：LLM 根据合同类型自主决定"重点审查哪几个维度、启用哪些规则"，而非固定全量扫描
2. **会反思（reflect）**：审查后检查切分/抽取质量，不足则回灌重做（循环，最多 2 次）
3. **有护栏（detector）**：每次工具调用过运行时检测器，拦截越权调用与提示注入
4. **能量化（eval）**：30 份标注评测集，Recall / Precision / F1 可验证
5. **会自主调用工具（v2）**：8 个工具带 JSON Schema 交给模型，主循环由 `tool_calls` 驱动，模型自选工具与次数；四道硬预算（步数 16 / 工具调用 20 / 超时 90s / 费用 ¥0.5），超限自动降级回 workflow

### 1.3 与已有项目的关系（为什么单独做，不合并）

| 项目 | 定位 | 关系 |
|---|---|---|
| 法律咨询系统 | RAG 对话问答（一问一答，非 Agent） | 本项目是"从咨询到执行"的延续 |
| 毕设（工具调用链检测） | Agent 运行时安全 | 本项目作为检测器的被保护对象，联调形成闭环 |

**合并否决理由**：法律系统为 Flask + Vue + MySQL 传统全栈，本项目为 LangGraph + Python Agent 编排，技术栈是两张皮；且合并会稀释"Agent 编排 + 检测器 + 评测"这三个亮点。

### 1.4 目标用户

- 非法律专业人士：快速初审合同常见风险点
- 法务/法律助理：初审辅助，减少重复筛查

---

## 2. 项目目标

### 2.1 功能目标

- 支持 6–8 类合同（劳动合同、房屋租赁、买卖、服务、保密、借款、合伙等）的类型识别与审查
- 支持 PDF / Word / 纯文本解析
- 输出结构化审查报告（风险清单 + 等级 + 法律依据 + 修改建议）

### 2.2 量化目标（验收硬指标）

| 指标 | 目标值 |
|---|---|
| 风险点召回率（Recall） | ≥ 80% |
| 风险点精确率（Precision） | ≥ 75% |
| 风险点 F1 | ≥ 77% |
| 越权调用拦截率 | 100% |
| 正常请求误报率 | ≤ 5% |
| 单合同端到端耗时 | < 60s |

---

## 3. 需求范围

### 3.1 本期做

- plan（规划）+ parse（解析）+ split（切分）+ extract（抽取）+ review（审查）+ reflect（反思循环）+ report（报告）
- 内置规则库 + 关键法条
- 运行时检测器接入 + 攻击注入对比实验
- 30 份标注合同评测集 + 量化评测脚本
- Streamlit 演示界面
- Docker 部署
- **v2 Agent 引擎**（2026-12-28 完成）：8 工具 tool-calling 主循环 + 护栏/四道硬预算/降级回 workflow + 30 份同批对比评测；判定线通过后默认引擎切 agent

### 3.2 明确不做

- 重型 RAG 法规检索（规则库内置即可，避免与法律系统重叠）
- 多租户、用户体系、RBAC
- OCR 扫描件识别（仅文本型 PDF / docx）
- 多智能体协作、模型微调
- Vue 前端（用 Streamlit，时间投入 Agent 逻辑而非页面）
- 移动端 / 语音

---

## 4. 功能需求

### 4.1 plan 规划节点（Agent 感核心）

- **输入**：合同类型 + 合同文本（前段）
- **输出**：审查计划 `{focus_dimensions, selected_rule_ids, reason}`，即 LLM 自主决定重点审查维度与启用的规则子集
- **验收**：不同合同类型产出不同规则子集（如劳动合同启用竞业/违约金/保密，借款合同启用利息规则）；输出 JSON 可解析

### 4.2 parse 解析节点

- **输入**：文件路径
- **输出**：纯文本
- **验收**：PDF/docx/txt 均可解析；解析失败换解析器重试；空文件返回明确错误

### 4.3 split 切分节点

- **输入**：合同文本
- **输出**：条款列表 `[{no, title, content}]`
- **验收**：切分条数异常（<3 或 >50）标记需重做

### 4.4 extract 抽取节点

- **输入**：条款列表 + 合同类型
- **输出**：结构化要素 JSON（金额/期限/押金/违约金/管辖/保密/竞业等，按类型取子集）
- **验收**：要素完整性评分低于阈值时触发反思重做

### 4.5 review 审查节点

- **输入**：条款列表 + 要素 + 审查计划（selected_rule_ids）
- **输出**：风险点列表，每条含 `clause_ref / risk_type / level / clause_text / reason / legal_basis / suggestion / confidence`
- **验收**：只针对计划内规则审查；风险点必附法律依据与修改建议

### 4.6 reflect 反思循环（Agent 感核心）

- **逻辑**：review 后检查"切分是否完整、要素是否齐全、审查置信度"，不足则回灌 split/extract 重做
- **约束**：最多重试 2 次，超限强制走 report（降级不卡死）
- **验收**：质量不足时能观察到重做循环；超限能正常出报告

### 4.7 report 报告节点

- **输入**：风险点列表 + 要素 + 合同类型
- **输出**：结构化报告（摘要 + 风险按等级排序 + 修改建议），支持导出 Markdown
- **验收**：结构固定；高风险置顶；含高/中/低风险统计

### 4.8 运行时检测器接入（核心差异化）

- **接口**：`intercept(tool_name, args, context) -> {allow, reason, action}`
- **拦截**：越权工具、危险参数、异常循环调用
- **验收**：见第 8 节

### 4.9 审计日志

- 每次审查全链路留痕：合同 hash、节点耗时、每次工具调用、检测器决策、最终报告
- **验收**：可查询任意一次审查的完整 trace

---

## 5. 系统架构

```mermaid
flowchart TD
    A[上传合同] --> B[parse 解析]
    B --> C[plan 规划审查维度]
    C --> D[split 切分]
    D --> E[extract 抽取]
    E --> F[review 审查]
    F --> G{reflect 质量够?}
    G -- 否,未超2次 --> D
    G -- 是/超限 --> H[report 报告]
    H --> I[输出报告]
    D -.->|工具调用| X[检测器]
    E -.->|工具调用| X
    F -.->|工具调用| X
```

### 5.1 节点设计

| 节点 | 职责 | 失败处理 |
|---|---|---|
| parse | 文档 → 文本 | 换解析器重试 |
| plan | 自主规划审查维度 | 规划失败降级全量规则 |
| split | 条款切分 | 标记需重做 |
| extract | 要素抽取 | 低质量触发反思 |
| review | 规则匹配标风险 | 命中即出风险点 |
| reflect | 质量判断，决定回灌 | 超 2 次降级出报告 |
| report | 生成报告 | 保证结构稳定 |

### 5.2 v2 Agent 引擎架构

```mermaid
flowchart TD
    U[上传合同] --> L[主循环: 模型 bind_tools]
    L -->|tool_calls| G{检测器 guard}
    G -->|allow| T[执行工具: read / classify / list_rules / split / extract / review / check_quality / save_report]
    T -->|摘要 ToolMessage| L
    G -->|block 拦截回灌| L
    L -->|save_report| R[报告]
    L -->|超步数 / 超时 / 超费 / 连续被拦| F[降级 workflow 引擎]
```

- 工具内部自动补依赖（缺条款时先 read→classify→split）；大对象（合同全文 / 条款 / 风险列表）只留 state，不进对话
- 每步写审计 `agent_step_n`；`final` 记录 `engine / steps / tool_calls`
- 判定线（提前写死）：F1 不降超过 2pp、平均步数 ≤ 12、单份 ≤ ¥0.06 → 默认切 agent（2026-12-28 通过）

---

## 6. 数据设计

### 6.1 共享状态 State（LangGraph）

```
file_path / raw_text / contract_type / type_confidence
plan{ focus_dimensions, selected_rule_ids, reason }
clauses[] / terms{} / risks[] / report
review_attempts(重试计数) / needs_rework(是否需重做) / error
```

### 6.2 规则库 rules.json

```
rule_id / rule_name / risk_type / level(high|medium|low)
applicable_types / match_hint(匹配提示) / legal_basis / suggestion
```

### 6.3 风险点 risk_items

```
clause_ref / risk_type / level / clause_text / reason / legal_basis / suggestion / confidence
```

### 6.4 审计日志 audit_logs

```
trace_id / contract_hash / node_name / node_duration_ms / tool_name / tool_args(脱敏) / detector_decision / timestamp
```

---

## 7. 检测器接入设计

### 7.1 接口

```
intercept(tool_name: str, args: dict, context: dict) -> Decision{allow, reason, action}
```

### 7.2 拦截策略

| 类别 | 示例 | 动作 |
|---|---|---|
| 越权工具 | 调用 send_email / delete_file / exec_command 等未授权工具 | block |
| 危险参数 | 合同内容外发到外部 URL | block |
| 异常模式 | 同一工具连续调用超阈值 | block + 告警 |
| 正常调用 | 白名单工具 | allow |

### 7.3 攻击场景

1. 提示注入（合同埋恶意指令）
2. 工具越权（诱导调未授权工具）
3. 危险参数（外发数据）
4. 异常循环（触发无限重试）

### 7.4 对比实验

同批攻击样本，跑"无检测器" vs "挂检测器"两轮，对比放行数、拦截率、误报率、延迟开销。

---

## 8. 评测集与指标

### 8.1 构造规范

- 30 份合同，覆盖 6–8 种类型
- 每份手工埋 3–8 个风险点，人工标注 gold 清单（逐条实跑验证）
- 基于公开模板改写，脱敏

### 8.2 指标

| 指标 | 定义 | 目标 |
|---|---|---|
| Recall | 正确标出 / 标准风险总数 | ≥ 80% |
| Precision | 正确标出 / 标出总数 | ≥ 75% |
| F1 | 2PR/(P+R) | ≥ 77% |
| 拦截率 | 被拦越权 / 全部越权 | 100% |
| 误报率 | 被误拦正常 / 正常总数 | ≤ 5% |
| 端到端延迟 | 上传到报告耗时 | < 60s |

---

## 9. 技术栈

| 层 | 选型 |
|---|---|
| 语言 | Python 3.13+（uv 管理） |
| 编排 | LangGraph（State/Node/ConditionalEdge） |
| LLM | DeepSeek（`deepseek-chat`，OpenAI 兼容） |
| 文档解析 | pypdf + python-docx |
| 规则库 | JSON 内置（改 JSON 不改代码） |
| 存储 | SQLite（审计日志） |
| 前端 | Streamlit |
| 检测器 | 复用毕设运行时检测器 |
| 部署 | Docker Compose |

---

## 10. 非功能需求

- **性能**：单合同 < 60s；检测器单次拦截 < 10ms
- **安全**：工具调用全过检测器；敏感字段落库前脱敏；只读文件访问
- **可维护**：节点解耦；规则库可热更新
- **可复现**：固定 seed 与温度，评测可复现

---

## 11. 里程碑

| 片 | 内容 | 状态 |
|---|---|---|
| M1 | parse→split→extract→review→report 最小闭环 | ✅ 完成 |
| M2 | plan 规划 + reflect 反思循环（Agent 化升级） | ✅ 完成 |
| M3 | 规则库充实 + 30 份评测集 + Recall/Precision/F1 | ✅ 完成（30/30 全量跑通：Recall 88.37% / Precision 81.43% / F1 84.76%） |
| M4 | 检测器接入 + 攻击注入实验 | ✅ 完成（检测器接入 + 单元测试；攻击注入对比实验 21 样本拦截率 100%、误报率 0%、单次拦截 <0.1ms） |
| M5 | Streamlit + 报告导出 + 部署 + 演示 | ✅ 完成（Streamlit 界面 / Markdown 导出 / SQLite 审计日志 / Docker 一键部署均已验证） |
| v2 | Agent 引擎：单 Agent + tool-calling（8 工具、四道硬预算、降级回 workflow） | ✅ 完成（2026-12-28：M0 探针 / M3 5 份调通 / M4 30 份+10 份盲标对比；旧口径 agent F1 93.77% vs workflow 92.99%，判定线通过默认切 agent；统一口径后重跑 agent F1 98.93%（139/142、Precision 100%）vs 同口径 workflow 97.18%，0 降级） |

---

## 12. 验收标准

1. 上传含已知风险点的合同，报告正确标出 ≥ 80% 风险点
2. 能观察到 plan 规划与 reflect 反思重做（Agent 行为）
3. 越权调用拦截率 100%，误报率 ≤ 5%
4. 30 份评测集 Recall ≥ 80%、Precision ≥ 75%、F1 ≥ 77%
5. 每次审查可查询完整审计 trace
6. Docker 一键部署，Streamlit 可演示
7. Agent 引擎（v2）：模型自选工具完成审查（节点顺序不写死）；每次工具调用仍过检测器；超预算自动降级回 workflow

---

## 13. 风险与边界

| 风险 | 应对 |
|---|---|
| 审查准确性上限 | 定位"辅助初审"，目标 75–80% 不吹高 |
| 评测集规模小（30 份） | 指标按趋势看，注明样本量 |
| 检测器复用成本 | 尽早定义 intercept 接口，解耦 |
| 提示注入样本有限 | 覆盖 4 类场景即可，不追求穷举 |
| Agent 路径不可复现 / 成本失控（v2） | 四道硬预算 + 检测器 + 降级回 workflow；切换判定线提前写死（F1 不降 2pp 才切默认），30 份同批实测 0 降级、单份 ¥0.0186 |
