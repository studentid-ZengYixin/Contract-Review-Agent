# ContractGuard 技术开发文档

| 项目 | 内容 |
|---|---|
| 文档版本 | v1.0 |
| 编写日期 | 2026-12-21 |
| 配套文档 | `docs/PRD.md`（需求文档） |
| 状态 | 已定稿 |

> 本文档定义技术实现契约。开发时先读本文档与 PRD，不得偏离约定；确需偏离时，先记入 `docs/DECISIONS.md` 再改。

---

## 1. 技术栈与版本（已锁定）

| 组件 | 版本 | 说明 |
|---|---|---|
| Python | 3.13+（uv 解析，当前 3.15.3） | `requires-python = ">=3.13"` |
| 包管理 | uv 0.13 | `uv sync` / `uv run` |
| langgraph | 1.3.5 | 编排 |
| langchain-openai | 1.8.11 | DeepSeek（OpenAI 兼容） |
| langchain-core | 1.9.6 | 底层抽象 |
| pypdf | 7.4.2 | PDF 解析 |
| python-docx | 1.2.0 | Word 解析 |
| pydantic | 2.14.4 | 结构化输出 schema |
| 前端 | Streamlit 1.68.0（M5 引入） | 演示界面 |

**锁文件**：`uv.lock` 是精确版本锁，已纳入 git。新增依赖一律 `uv add <包>`，禁止手改 `pyproject.toml` 后不锁。

---

## 2. 项目结构

```
ContractGuard/
├── docs/
│   ├── PRD.md            # 需求文档
│   ├── TECH.md           # 本文档
│   └── DECISIONS.md      # 决策记录（开发中追加）
├── app/
│   ├── __init__.py
│   ├── config.py         # 配置（读 .env）
│   ├── llm.py            # LLM 封装（get_llm）
│   ├── ui.py             # Streamlit 演示界面（M5）
│   ├── agent/
│   │   ├── __init__.py
│   │   ├── state.py      # ContractState 状态定义
│   │   ├── graph.py      # build_graph 编排（节点耗时埋点）
│   │   └── nodes/
│   │       ├── parse.py
│   │       ├── intent.py
│   │       ├── plan.py
│   │       ├── split.py
│   │       ├── extract.py
│   │       ├── review.py
│   │       ├── reflect.py
│   │       └── report.py
│   ├── services/
│   │   ├── rules.py      # 规则库加载
│   │   ├── detector.py   # 运行时检测器（M4）
│   │   ├── audit.py      # SQLite 审计日志（M5）
│   │   └── runner.py     # 统一审查入口 / trace 串联（M5）
│   └── data/
│       └── rules.json    # 内置规则
├── evaluation/           # 评测集与脚本（M3）
│   ├── dataset.py        # 30 份标注评测集汇总
│   ├── eval.py           # Recall / Precision / F1 评测脚本
│   ├── attack_data.py    # 攻击注入对比实验数据集（M4）
│   ├── attack_exp.py     # 攻击注入对比实验脚本（M4）
│   ├── ablation.py       # 消融实验（无 plan / 无 reflect 对比）
│   └── results/          # 评测结果存档
├── tests/                # pytest 用例（不调 LLM）
│   ├── test_detector.py
│   ├── test_audit.py
│   ├── test_reflect.py
│   ├── test_attack_exp.py
│   └── test_llm_parse.py
├── docs/screenshots/     # README 界面截图
├── samples/              # 测试样本（含反思重做演示合同）
├── run.py                # CLI 入口
├── Dockerfile            # 镜像构建（M5）
├── docker-compose.yml    # 一键部署（M5）
├── .github/workflows/ci.yml  # GitHub Actions CI
├── README.md
├── LICENSE
├── pyproject.toml
├── uv.lock
├── .env.example
└── .gitignore
```

---

## 3. 架构设计

### 3.1 状态定义（app/agent/state.py）

```python
class ContractState(TypedDict, total=False):
    file_path: str
    raw_text: str
    contract_type: str
    type_confidence: float
    plan: dict            # {focus_dimensions, selected_rule_ids, reason}
    clauses: list[dict]
    terms: dict
    risks: list[dict]
    report: str
    review_attempts: int  # 重试计数
    needs_rework: bool    # 是否需回灌重做
    error: str
```

### 3.2 图编排（app/agent/graph.py）

节点：parse → intent → plan → split → extract → review → reflect → [条件边] → report

条件边规则（reflect）：
- `needs_rework == True` → 回 `split`（重切）
- 否则 → `report`

> reflect 节点内部已维护 `review_attempts` 计数：质量不足且未超限时置 `needs_rework=True`；
> 质量不足但已重做 2 次时置 `needs_rework=False`，从而降级走 report（不卡死）。

```python
g.add_conditional_edges(
    "reflect",
    _route_after_reflect,     # 返回 "split" 或 "report"
    {"split": "split", "report": "report"},
)
```

### 3.3 数据流

```
文件 → raw_text → plan{维度+规则子集} → clauses → terms → risks → report
```

### 3.4 运行时检测器接入（M4）

- 接口：`intercept(tool_name, args, context) -> Decision{allow, reason, action}`（`app/services/detector.py`）
- 每个节点执行动作前过 `guard()`，被 block 时写入 `state.error` 短路：
  - parse → `read_file`（拦截越界路径）
  - intent/plan/split/extract/review → `call_llm:<节点名>`（循环计数）
  - report → `export_report`（拦截外发到外部地址）
- 拦截策略：越权工具（send_email/delete_file/exec_command 等黑名单）、危险参数（越界路径/外部 URL）、异常循环（同一工具连续调用 >5 次 → block_and_alert）
- 提示注入通过其后果被拦截（诱导越权工具/外发数据），不单独做关键词检测（避免误报）

### 3.5 审计日志（app/services/audit.py，M5）

- 存储：SQLite（路径 `AUDIT_DB_PATH`，默认 `data/audit.db`，已 gitignore）
- 表 `audit_logs`：`id / trace_id / contract_hash / node_name / node_duration_ms / tool_name / tool_args(脱敏) / detector_decision / detail / timestamp`，`trace_id` 建索引
- 串联方式：`runner.run_contract()` 生成 `trace_id` 并进入 `audit.trace_scope(trace_id)`（contextvars）
  - `graph._instrument()` 包装每个节点：记录 `node_scope`（当前节点名）与节点耗时
  - `detector.intercept()` 每次决策自动 `log_tool_call()`；trace 外调用不落库（不污染审计库）
  - 开始/结束分别写 `run_start` 与 `final`（含总耗时、错误、最终报告 JSON）
- 查询：`query_trace(trace_id)` 返回完整事件序列；`list_traces(limit)` 返回最近审查概览
- 脱敏：参数键名含 key/token/secret/password 打码为 `***`，单值超 300 字符截断

### 3.6 Streamlit 界面（app/ui.py，M5）

- 两个 Tab：
  - **审查合同**：上传 txt/md/pdf/docx（落 `uploads/`，已 gitignore）或选内置样本 → `runner.run_contract()` → 展示合同类型/条款数/风险统计/反思次数/耗时、plan 规划、风险清单（高→低）、抽取要素、报告 Markdown 与「导出 Markdown 报告」下载按钮、本次审计 trace
  - **审计日志 / 历史**：`list_traces()` 选一次审查 → 事件表 + 最终报告
- 启动：`uv run streamlit run app/ui.py`（端口 8501）

### 3.7 Docker 部署（M5）

- `Dockerfile`：`python:3.13-slim` + uv（`ghcr.io/astral-sh/uv:0.13`），`uv sync --frozen --no-install-project` 分层缓存依赖，启动 `streamlit run app/ui.py --server.port=8501 --server.address=0.0.0.0`
- `docker-compose.yml`：映射 8501，`env_file: .env`（required: false），`./data:/app/data` 持久化审计库
- `.dockerignore`：排除 `.venv/.git/.env/data/uploads/tests/evaluation/docs` 等

---

## 4. 节点详细设计

### 4.1 parse（无 LLM）

- 输入：`file_path`
- 输出：`raw_text`
- 支持 .pdf / .docx / .txt / .md；解析失败先换提取方式/编码重试，仍失败返回 `error`（不抛裸异常）

### 4.2 intent（LLM，structured output）

- 输入：`raw_text`（前 3000 字）
- 输出：`contract_type` + `type_confidence`
- 类型枚举：劳动合同、房屋租赁合同、买卖合同、服务合同、保密协议、借款合同、合伙协议、其他

### 4.3 plan（LLM，structured output）

Pydantic 输出：

```python
class PlanResult(BaseModel):
    focus_dimensions: list[str]   # 重点审查维度
    selected_rule_ids: list[str]  # 启用的规则 id
    reason: str                   # 规划理由
```

### 4.4 split（LLM，structured output）

```python
class Clause(BaseModel):
    no: str; title: str; content: str
class SplitResult(BaseModel):
    clauses: list[Clause]
```

### 4.5 extract（LLM，structured output）

`Terms`：parties / amount / term / deposit / penalty / maintenance / termination / jurisdiction / confidentiality / non_compete（均字符串，缺失填"无"）

### 4.6 review（LLM，structured output）

```python
class RiskItem(BaseModel):
    clause_ref: str; risk_type: str; level: str
    clause_text: str; reason: str; legal_basis: str; suggestion: str
    confidence: float
class ReviewResult(BaseModel):
    risks: list[RiskItem]
```

### 4.7 reflect（无 LLM，规则判断）

- 判定 `needs_rework`：条款数异常、要素"无"占比过高、review 平均 confidence 过低
- 维护 `review_attempts` 计数（最多重做 2 次，超限降级走 report）

### 4.8 report（无 LLM，格式化）

- 按 high/medium/low 分组输出 Markdown

---

## 5. LLM 调用规范

1. **统一入口**：`app/llm.py` 的 `get_llm()`，禁止在节点内自行 new 模型实例
2. **结构化输出**：一律 `llm.with_structured_output(PydanticModel)`，禁止手写 JSON 字符串后 `json.loads`
3. **Prompt 集中**：Prompt 定义在对应节点文件顶部（`ChatPromptTemplate`），不散落
4. **温度**：审查/抽取用 `temperature=0`（可复现）
5. **超时与重试**：`timeout=60, max_retries=2`

---

## 6. 代码规范

1. **类型**：节点函数签名标注 `ContractState -> dict`，LLM 输出用 Pydantic
2. **命名**：节点文件与函数同名（`parse.py` → `parse_node`）
3. **错误**：节点失败通过 state 的 `error` 字段传递，不抛裸异常；`error` 存在时后续节点直接短路返回 `{}`
4. **中文**：所有 prompt、规则、报告用中文；代码注释用中文
5. **依赖**：不引入未在 `pyproject.toml` 声明的包

---

## 7. 环境与运行

```bash
# 初始化（已执行）
uv sync

# 配置 key（已执行，从 .env.example 复制并填 DEEPSEEK_API_KEY）
# 运行
uv run python run.py samples/劳动合同样本.txt
uv run python run.py samples/劳动合同样本.txt --out report.md   # 导出 Markdown

# Streamlit 界面（M5）
uv run streamlit run app/ui.py

# Docker 一键部署（M5）
docker compose up -d --build

# 单元测试（不调 LLM）
uv run python tests/test_detector.py
uv run python tests/test_audit.py
```

**约定**：所有命令通过 `uv run` 执行，不直接 `python`；不依赖 shell 激活状态。

---

## 8. 开发流程与 git 规范

1. **读文档**：开发前读 PRD + 本文档
2. **分片提交**：每个里程碑内再按"可验证的小片"提交，一片一 commit
3. **commit message**：`M{编号}: 一句话说明`
4. **验证后提交**：每片先跑通（`uv run python run.py ...` 或评测脚本）再 commit
5. **决策记录**：技术取舍、踩坑结论写入 `docs/DECISIONS.md`

---

## 9. 关键决策记录（DECISIONS 摘要）

| 决策 | 结论 | 理由 |
|---|---|---|
| 编排框架 | LangGraph（非纯 Chain） | 多步有状态任务，需循环与条件边 |
| LLM 接入 | langchain-openai 指向 DeepSeek | DeepSeek 兼容 OpenAI 接口 |
| 前端 | Streamlit（非 Vue） | 时间投 Agent 逻辑，避免与法律系统重复 |
| 法规检索 | 内置规则库（非重型 RAG） | 避免与法律系统功能重叠 |
| 包管理 | uv | 本机已装、速度快、锁版本干净 |
| 是否合并法律系统 | 不合并，单独做 | 技术栈两张皮，合并稀释亮点 |
