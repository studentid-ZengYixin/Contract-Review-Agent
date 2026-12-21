# ⚖️ ContractGuard 合同审查 Agent

> 面向法律场景的**多步 LLM Agent**：上传一份合同，Agent 自主规划审查维度、解析文档、逐条审查、质量不足时反思重做，输出带风险等级 / 法律依据 / 修改建议的审查报告；全程每次工具调用受**运行时检测器**约束，效果由**量化评测集**验证。

**会规划 plan · 会反思 reflect · 有护栏 detector · 能量化 eval**

| 量化成果（可复现） | 数值 |
|---|---|
| 30 份标注评测集（7 类合同 / 129 个风险点） | **Recall 88.37% · Precision 81.43% · F1 84.76%**（目标 80 / 75 / 77） |
| 攻击注入对比实验（21 攻击样本 + 32 正常调用） | 拦截率 **100%** · 误报率 **0%** · 单次拦截 **< 0.1 ms** |
| 端到端耗时（单合同，真实 LLM） | **6–12 s**（目标 < 60 s） |
| 工程质量 | 19 个 pytest 用例 · GitHub Actions CI · SQLite 全链路审计 · Docker 一键部署 |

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

| 指标 | 结果 | 目标 | 状态 |
|---|---|---|---|
| Recall | **88.37%**（114 / 129） | ≥ 80% | ✅ |
| Precision | **81.43%**（114 / 140） | ≥ 75% | ✅ |
| F1 | **84.76%** | ≥ 77% | ✅ |

结果存档：[`evaluation/results/2026-12-21_full.txt`](evaluation/results/2026-12-21_full.txt)（LLM 温度 0，复测有 ±1% 波动）

### 2. 攻击注入对比实验（无检测器 vs 挂检测器）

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

### 3. 消融实验（plan / reflect 的贡献）

| 配置 | Recall | Precision | F1 | 触发重做合同数 | 重做总次数 | 耗时 |
|---|---|---|---|---|---|---|
| `full`（plan + reflect） | 88.37% | 82.61% | 85.39% | 8 / 30 | 12 | 203 s |
| `no_plan`（全量适用规则） | 90.70% | 84.17% | 87.31% | 8 / 30 | 10 | 157 s |
| `no_reflect`（关闭反思） | 89.15% | 82.14% | 85.50% | 0 | 0 | 166 s |

**如实解读**：当前 plan 的提示词偏向"宁全毋漏"且有 60% 兜底，使 plan 选出的规则≈全量适用规则，指标上没有正增益反而多一次 LLM 调用；reflect 在当前评测集上指标基本持平，作用是**质量兜底与降级不卡死**（本轮 30 份中 8 份触发重做）。两者后续优化方向：plan 做更精准的规则筛选以真正减噪，reflect 收紧触发阈值避免无效重做。结果存档：[`evaluation/results/ablation_2026-12-21.txt`](evaluation/results/ablation_2026-12-21.txt)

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

# 5. Docker 一键部署
docker compose up -d --build                                        # http://localhost:8501
```

## 🧪 测试与评测

```bash
# 单元测试（19 个用例，pytest，不调 LLM、零成本）
uv run pytest -q

# 风险点识别评测（调用 DeepSeek，有少量费用；--limit 可只跑前 N 份）
uv run python -m evaluation.eval
uv run python -m evaluation.eval --limit 5

# 攻击注入对比实验（纯代码，零成本）
uv run python -m evaluation.attack_exp --save

# 消融实验（调用 DeepSeek，约 30 分钟）
uv run python -m evaluation.ablation --save
```

<!-- 推送到 GitHub 后取消下一行注释并把 <your-github-id> 换成你的用户名：
[![CI](https://github.com/<your-github-id>/ContractGuard/actions/workflows/ci.yml/badge.svg)](https://github.com/<your-github-id>/ContractGuard/actions/workflows/ci.yml)
-->

## 📁 目录结构

```
ContractGuard/
├── docs/                  # PRD.md 需求 / TECH.md 技术 / DECISIONS.md 决策记录 / screenshots/
├── app/
│   ├── config.py          # 配置（读 .env）
│   ├── llm.py             # LLM 封装（结构化输出 + 代码围栏兜底 + 重试）
│   ├── ui.py              # Streamlit 演示界面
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
├── evaluation/            # 30 份评测集 / eval / attack_exp / ablation / results
├── tests/                 # 19 个 pytest 用例（detector / audit / reflect / attack / llm_parse）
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
- **脱敏**：审计日志中工具参数键名含 key/token/secret/password 自动打码为 `***`，超长参数截断。
- **数据来源**：30 份评测合同均为公开模板改写 / 合成的脱敏数据，不含真实当事人信息。

## ⚠️ 已知局限

1. **评测指标为条款级代理指标**，样本量 30 份，按趋势看（PRD §13 已注明）
2. **攻击实验为确定性回放**（"被攻陷后的工具调用"回放，非真实 LLM 被诱导实测）；提示注入走"拦截后果"路线
3. **消融结论**：当前 plan/reflect 未带来指标增益（详见上表），属后续优化方向
4. **plan 规则筛选保守**（宁全毋漏），token 大头是规则 JSON 重复传参，可精简为 rule_id + risk_type + level + match_hint

## 📚 文档

- [`docs/PRD.md`](docs/PRD.md)：需求文档 v2.0
- [`docs/TECH.md`](docs/TECH.md)：技术开发文档 v1.0
- [`docs/DECISIONS.md`](docs/DECISIONS.md)：决策记录（技术取舍、踩坑结论、实验记录）

## 🗺️ 里程碑

| 片 | 内容 | 状态 |
|---|---|---|
| M1 | parse→split→extract→review→report 最小闭环 | ✅ |
| M2 | plan 规划 + reflect 反思循环 | ✅ |
| M3 | 规则库扩充 + 30 份评测集 + 量化指标 | ✅（Recall 88.37% / Precision 81.43% / F1 84.76%） |
| M4 | 运行时检测器 + 单元测试 + 攻击注入对比实验 | ✅（拦截率 100% / 误报率 0% / <0.1ms） |
| M5 | Streamlit + 报告导出 + 审计日志 + Docker | ✅ |

## License

[MIT](LICENSE) © 2026 彭若妍