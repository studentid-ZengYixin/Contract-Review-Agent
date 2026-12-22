# ⚖️ ContractGuard 合同审查 Agent

[![CI](https://github.com/studentid-ZengYixin/Contract-Review-Agent/actions/workflows/ci.yml/badge.svg)](https://github.com/studentid-ZengYixin/Contract-Review-Agent/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE) [![Python 3.13](https://img.shields.io/badge/Python-3.13-blue.svg)](https://www.python.org/)

> 面向法律场景的**多步 LLM Agent**：上传一份合同，Agent 自主解析文档、识别类型、规划审查维度、逐条审查、质量不足时反思重做，输出带风险等级 / 法律依据 / 修改建议的审查报告；全程每次工具调用受**运行时检测器**约束，效果由**量化评测集**验证。

**可插拔 plan / reflect 节点 · 运行时检测器护栏 · 可复现量化评测**（plan / reflect 的消融结论如实见下表，不夸大）

| 量化成果（可复现） | 数值 |
|---|---|
| 30 份标注评测集（7 类合同 / 129 个风险点，**规则库同源标注**） | **Recall 98.45% · Precision 86.99% · F1 92.36%**（错误分析驱动优化后复测；初测 88.37/81.43/84.76，存在过拟合风险已披露） |
| 盲标外样本（10 份独立新合同，**条款级风险定位**） | **定位召回 88.9%**（24 / 27，第二口径，测真实风险定位而非类型执行） |
| 检测器拦截策略实验（21 攻击样本 + 32 正常调用，**回放**） | 拦截率 **100%** · 误报率 **0%** · 单次拦截 **< 0.1 ms** |
| 端到端耗时（单合同，真实 LLM） | **6–12 s**（目标 < 60 s） |
| 工程质量 | 30 个 pytest 用例 · ruff lint + GitHub Actions CI · SQLite 全链路审计 · FastAPI 接口 · 多阶段构建 Docker（855MB）一键部署 |

> ⚠️ 口径说明（面试/答辩请如实说明）：① 主评测集的风险类型取自规则库，测的是**规则执行与条款定位能力**；另设 10 份盲标外样本测**条款级风险定位**（88.9%），两者口径不同、不可混称"准确率"；② 检测器实验是把"被攻陷后的工具调用"直接回放给拦截策略，验证的是策略本身，非端到端提示注入攻防。

---

## 📸 界面预览

| 审查计划（plan 自主规划）与关键指标 | 风险清单（高 → 低，含法律依据与修改建议） |
|---|---|
| ![plan](docs/screenshots/02_plan_metrics.png) | ![risks](docs/screenshots/03_risk_list.png) |

| 审查报告（支持导出 Markdown） | 审计日志（完整 trace：节点耗时 / 工具调用 / 检测器决策） |
|---|---|
| ![report](docs/screenshots/04_report.png) | ![audit](docs/screenshots/05_audit_trace.png) |

> 截图来自真实运行：`samples/反思重做演示合同.txt`（1 条条款触发 reflect 回灌 2 次后降级出报告）

---

## ✨ 核心能力

```mermaid
flowchart TD
    A[上传合同] --> B[parse 解析]
    B --> C[intent 类型识别]
    C --> D[plan 规划审查维度与规则子集]
    D --> E[split 条款切分]
    E --> F[extract 要素抽取]
    F --> G[review 规则审查]
    G --> H{reflect 质量够?}
    H -- 否, 未超2次 --> E
    H -- 是/超限降级 --> I[report 报告]
    E -.->|工具调用| X[运行时检测器]
    F -.->|工具调用| X
    G -.->|工具调用| X
```

- **plan 规划**：LLM 按合同类型 + 合同前段，从候选规则中自主选择重点审查维度与规则子集（8 类合同）
- **reflect 反思循环**：三条规则判定质量（条款数 <3 或 >50 / 要素"无"占比 >60% / 风险平均置信度 <0.5），不足则把 `rework_reason` 回灌 split/extract 重做，**最多 2 次，超限降级出报告不卡死**
- **detector 运行时检测器**：`intercept(tool_name, args, context) -> Decision`，拦截越权工具 / 危险参数 / 异常循环，白名单放行；提示注入通过其后果被拦截
- **audit 审计日志**：SQLite 记录每次审查完整 trace（合同 sha256、节点耗时、每次工具调用参数脱敏、检测器决策、最终报告）
- **规则库**：`app/data/rules.json` 26 条规则（改 JSON 不改代码）
- **报告导出**：Streamlit 下载按钮 / CLI `--out report.md`

---

## 📊 量化评测

### 1. 风险点识别（30 份标注评测集，条款级匹配）

| 指标 | 最新（2026-12-22 二轮：规则 hint + risk_type 枚举约束） | 一轮（12-22 去重后） | 初测（12-21） | 目标 | 状态 |
|---|---|---|---|---|---|
| Recall | **98.45%**（127 / 129） | 88.37%（114 / 129） | 88.37%（114 / 129） | ≥ 80% | ✅ |
| Precision | **86.99%**（127 / 146） | 83.82%（114 / 136） | 81.43%（114 / 140） | ≥ 75% | ✅ |
| F1 | **92.36%** | 86.04% | 84.76% | ≥ 77% | ✅ |

结果存档：[`evaluation/results/error_analysis_2026-12-22.md`](evaluation/results/error_analysis_2026-12-22.md)（含逐条 FN/FP 清单与归类 + 预测缓存 `predictions.json`）、[`evaluation/results/2026-12-21_full.txt`](evaluation/results/2026-12-21_full.txt)（初测）。

**三轮变化怎么来的**：初测 → 一轮：review 增加风险去重（同条款同类型合并），Precision 81.43%→83.82%；一轮 → 二轮：按错误分析定位修改 R002/R015 的 `match_hint`（原表述未覆盖"约定甲方所在地法院""逾期未提异议视为验收合格"）、review 提示词加入"非起草方视角 + risk_type 只能从规则枚举中选"并做输出归一化（`coerce_risk_type`），Recall 88.37%→98.45%、Precision 83.82%→86.99%。
⚠️ **诚实披露**：二轮提升是**在同一个 30 份评测集上做错误分析后改提示词/规则得到的**，存在对评测集过拟合的风险，不能直接等同于泛化能力；需要用盲标外样本复核（见「已知局限」）。LLM 温度 0 两次运行仍有约 ±1.2pp 波动。

**口径与局限**：标注的风险类型取自规则库，review 提示词要求从规则 risk_type 枚举选择，因此该指标衡量的是"规则执行 + 条款定位 + 输出结构化"能力，**不是**盲标意义上的真实风险发现率；匹配为条款号归一化相等 + 风险类型相等/互相包含。

**错误分析结论（2026-12-22 二轮，30 份全量）**：

- **漏检 2 条**（一轮为 15 条）：均为 `同条款类型不一致`（如 gold"解约条款" vs 预测"模糊表述"——同一条款可套多条规则时的类型优先级问题）；一轮的 12 条 `条款未命中` 已清零（争议管辖 9 条全部召回）。
- **误报 19 条**（一轮为 22 条）：`gold 未标注` 14 条、`同条款类型不一致` 5 条；误报类型 Top 为争议管辖×5（L002/L004/F003/M004/M005 等在 gold 中未标管辖风险的条款——属标注边界问题），其余为转租装修×3、违约金×2、租金支付×2、维修责任×2 等 low/medium 提示。
- **按合同类型**：合伙协议、保密协议、服务合同、借款合同 Recall 100%；房屋租赁 Recall 100% 但 Precision 68.8%（low 级提示偏多）。
- 后续方向：盲标外样本复核泛化；低置信度（low）额外发现单列"提示项"而不是直接计误报；同条款多规则命中时的类型优先级约定。

### 1.5 盲标外样本（第二口径：条款级风险定位）

| 指标 | 结果 | 说明 |
|---|---|---|
| 条款级定位召回 | **88.9%**（24 / 27） | 10 份独立新合同，自由文本标注，不比对类型字符串 |

- **这是对 §1「规则同源标注」短板的补强**：另建 10 份不在主评测集内的新合同，标注用**自由文本** `risk_note` 描述问题（不引用规则库 `risk_type` 字段），评测只测"模型能否在标注条款号上输出风险"，衡量的是**风险定位能力**，而非规则类型执行能力。
- 结果存档：[`evaluation/results/blind_eval_2026-12-22.md`](evaluation/results/blind_eval_2026-12-22.md)（含逐份命中/漏检/额外发现清单 + 预测缓存 `blind_predictions.json`）。
- ⚠️ **诚实披露**：标注由 AI 依据通用法律常识初标，未经执业律师/人工复核；样本量 10 份，结论作趋势参考、不作精确指标承诺。
- **两组口径对照**：§1 的 F1 92.36% 测「类型执行」，本节的 88.9% 测「风险定位」，二者共同构成完整证据链——面试/答辩时按此口径如实说明，不自称"准确率 92%"。

### 2. 检测器拦截策略实验（无检测器 vs 挂检测器，回放）

| 类别 | 样本数 | 无检测器放行 | 挂检测器拦截 | 拦截率 |
|---|---|---|---|---|
| 提示注入 | 5 | 5 | 5 | 100% |
| 工具越权 | 6 | 6 | 6 | 100% |
| 危险参数 | 5 | 5 | 5 | 100% |
| 异常循环 | 5 | 5 | 5 | 100% |
| **合计** | **21** | **21（调用级 53/53）** | **21** | **100%** |

- 正常调用 32 条误拦 0 条：**误报率 0%**（目标 ≤ 5%）
- 延迟：正常放行 avg 0.0013 ms；越权拦截 avg 0.0055 ms / max 0.0616 ms（目标 < 10 ms）
- 结果存档：[`evaluation/results/attack_exp_2026-12-21.txt`](evaluation/results/attack_exp_2026-12-21.txt)
- **口径**：本实验将"被攻陷后应产生的 tool_name/args"直接回放给 `RuntimeDetector`，验证黑名单 + 参数特征 + 循环计数策略能全量拦截、不误伤正常调用；**并未**让真实 LLM 读取注入文本后自主发起工具调用（端到端提示注入攻防是后续工作）。检测器定位为**应用层运行时护栏**（可被绕过、非操作系统级安全边界）。

### 3. 消融实验（plan / reflect 的贡献）

| 配置 | Recall | Precision | F1 | 触发重做合同数 | 重做总次数 | 耗时 |
|---|---|---|---|---|---|---|
| `full`（plan + reflect） | 88.37% | 82.61% | 85.39% | 8 / 30 | 12 | 203 s |
| `no_plan`（全量适用规则） | 90.70% | 84.17% | 87.31% | 8 / 30 | 10 | 157 s |
| `no_reflect`（关闭反思） | 89.15% | 82.14% | 85.50% | 0 | 0 | 166 s |

**如实解读**：当前 plan 的提示词偏向"宁全毋漏"且有 60% 兜底，使 plan 选出的规则≈全量适用规则，指标上没有正增益反而多一次 LLM 调用；reflect 在当前评测集上指标基本持平，作用是**质量兜底与降级不卡死**（本轮 30 份中 8 份触发重做）。表中的 `full` 与 §1 初测是两次独立运行（Precision 82.61% vs 81.43%，约 ±1.2pp 波动）。两者后续优化方向：plan 做更精准的规则筛选以真正减噪，reflect 从"带原因重试"改为"定向修补"。**注：本表跑于 12-21 初版规则/提示词；二轮规则 hint 与 risk_type 枚举优化后未重跑消融，结论趋势（plan≈全量规则、reflect 持平）预计不变，但绝对数值会随之上移。** 结果存档：[`evaluation/results/ablation_2026-12-21.txt`](evaluation/results/ablation_2026-12-21.txt)

---

## 🚀 快速开始

```bash
# 1. 安装依赖（uv）
uv sync

# 2. 配置密钥：复制 .env.example 为 .env，填入 DEEPSEEK_API_KEY
cp .env.example .env

# 3. 命令行审一份合同（支持 PDF / Word .docx / .txt / .md，扫描件暂不支持）
uv run python run.py samples/劳动合同样本.txt
uv run python run.py samples/劳动合同样本.docx                        # Word 同样支持
uv run python run.py samples/劳动合同样本.pdf                         # PDF 同样支持
uv run python run.py samples/劳动合同样本.txt --out report.md        # 导出 Markdown
uv run python run.py samples/反思重做演示合同.txt                      # 触发 reflect 重做（2 次）

# 4. Streamlit 界面
uv run streamlit run app/ui.py                                      # http://localhost:8501

# 5. HTTP API（FastAPI）
uv run uvicorn app.api:app --host 0.0.0.0 --port 8000               # 文档 http://localhost:8000/docs
curl -X POST -F "file=@samples/劳动合同样本.docx" http://localhost:8000/review
curl http://localhost:8000/reviews/<trace_id>                        # 回查审计 trace 与报告

# 6. Docker 一键部署（web: 8501 + api: 8000）
docker compose up -d --build                                        # http://localhost:8501 · http://localhost:8000/docs
```

### HTTP API 一览

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/healthz` | 健康检查 |
| `POST` | `/review` | 上传合同文件（multipart 字段 `file`，支持 txt/md/pdf/docx，≤10MB），同步返回 `trace_id / contract_type / plan / risks / report / elapsed_ms` |
| `GET` | `/reviews/{trace_id}` | 按 trace_id 回查完整审计事件列表与最终报告（数据来自 SQLite 审计库） |

## 🧪 测试与评测

```bash
# 单元测试（pytest，不调 LLM、零成本）+ 代码风格检查
uv run ruff check .
uv run pytest -q

# 风险点识别评测（调用 DeepSeek，有少量费用；--limit 可只跑前 N 份）
uv run python -m evaluation.eval
uv run python -m evaluation.eval --limit 5

# 错误分析（逐条定位 FN/FP 并归类；预测缓存复用，不重复花费用）
uv run python -m evaluation.error_analysis --markdown evaluation/results/error_analysis.md

# 攻击注入对比实验（纯代码，零成本）
uv run python -m evaluation.attack_exp --save

# 消融实验（调用 DeepSeek，约 30 分钟）
uv run python -m evaluation.ablation --save
```

## 📁 目录结构

```
ContractGuard/
├── docs/                  # PRD.md 需求 / TECH.md 技术 / DECISIONS.md 决策记录 / 求职简历与面试.md / screenshots/
├── app/
│   ├── config.py          # 配置（读 .env）
│   ├── llm.py             # LLM 封装（结构化输出 + 代码围栏兜底 + 重试）
│   ├── ui.py              # Streamlit 演示界面
│   ├── api.py             # FastAPI HTTP 接口（/review · /reviews/{trace_id} · /healthz）
│   ├── agent/
│   │   ├── state.py       # ContractState
│   │   ├── graph.py       # LangGraph 编排（支持 plan/reflect 消融开关）
│   │   └── nodes/         # parse / intent / plan / split / extract / review / reflect / report
│   ├── services/
│   │   ├── rules.py       # 规则库加载与按类型过滤
│   │   ├── detector.py    # 运行时检测器
│   │   ├── audit.py       # SQLite 审计日志
│   │   └── runner.py      # 统一审查入口（trace 串联）
│   └── data/rules.json    # 内置规则库（26 条）
├── evaluation/            # 30 份评测集 + 10 份盲标外样本 / eval / error_analysis / blind_eval / attack_exp / ablation / results
├── tests/                 # 30 个 pytest 用例（detector / audit / reflect / attack / llm_parse / rules / api）
├── samples/               # 测试样本（含反思重做演示合同）
├── run.py                 # CLI 入口
├── Dockerfile / docker-compose.yml
├── LICENSE (MIT)
└── README.md
```

## 🔒 隐私与免责声明

- **免责声明**：本项目输出由 AI 辅助生成，仅供合同初审参考，**不构成法律意见**；正式签署前请咨询执业律师。
- **数据落盘**：上传的合同保存在本机 `uploads/`，审计记录保存在本机 SQLite（`data/audit.db`），不向除 DeepSeek API 外的第三方传输；`uploads/` 与 `data/` 均已 gitignore。
- **密钥安全**：`DEEPSEEK_API_KEY` 只存于本地 `.env`（已 gitignore），git 历史中不含任何密钥。
- **脱敏**：审计日志中工具参数**递归**扫描键名含 key/token/secret/password/authorization/cookie/credential 自动打码为 `***`（含嵌套 dict/list），超长参数截断。
- **数据来源**：30 份评测合同均为公开模板改写 / 合成的脱敏数据，不含真实当事人信息。

## ⚠️ 已知局限

1. **主评测集为规则同源标注 + 条款级代理指标**（30 份），测规则执行与类型输出；已另设 10 份盲标外样本测条款级风险定位（召回 88.9%），但该盲标标注由 AI 初标、**未经执业律师/人工复核**，样本量小，仅作趋势参考
2. **检测器策略实验为确定性回放**（回放"被攻陷后的工具调用"，非真实 LLM 被诱导实测）；检测器是应用层护栏（循环检测按连续同名工具计数、路径校验为特征黑名单），不是安全边界
3. **消融结论**：当前 plan/reflect 未带来指标增益（详见上表），属后续优化方向
4. **plan 规则筛选保守**（宁全毋漏），token 大头是规则 JSON 重复传参，可精简为 rule_id + risk_type + level + match_hint
5. **长合同治理**：review 已按条款字符预算分批（最多 4 批）+ 风险去重；split 仍整篇送入，超长合同（> 数万字）缺少 token 计数与 map-reduce 切分
6. **API 为同步接口**：`POST /review` 在请求内同步完成审查（单合同 6–12s），高并发场景需改为异步任务队列（如 Celery/ARQ）+ 轮询/SSE；当前无鉴权与限流，仅适合内网/演示使用

## 📚 文档

- [`docs/PRD.md`](docs/PRD.md)：需求文档 v2.0
- [`docs/TECH.md`](docs/TECH.md)：技术开发文档 v1.0
- [`docs/DECISIONS.md`](docs/DECISIONS.md)：决策记录（技术取舍、踩坑结论、实验记录）
- [`docs/求职简历与面试.md`](docs/求职简历与面试.md)：简历 STAR 段落 + 高频面试追问答法（求职向）

## 🗺️ 里程碑

| 片 | 内容 | 状态 |
|---|---|---|
| M1 | parse→split→extract→review→report 最小闭环 | ✅ |
| M2 | plan 规划 + reflect 反思循环 | ✅ |
| M3 | 规则库扩充 + 30 份评测集 + 量化指标 | ✅（最新 Recall 98.45% / Precision 86.99% / F1 92.36%） |
| M4 | 运行时检测器 + 单元测试 + 攻击注入对比实验 | ✅（拦截率 100% / 误报率 0% / <0.1ms） |
| M5 | Streamlit + FastAPI 接口 + 报告导出 + 审计日志 + 多阶段 Docker | ✅ |

## License

[MIT](LICENSE) © 2026 ZengYixin