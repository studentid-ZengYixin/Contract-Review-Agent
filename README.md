# ContractGuard 合同审查 Agent

面向法律场景的多步 Agent：上传一份合同，Agent 自主规划审查维度、解析文档、逐条审查、在质量不足时反思重做，最终输出带风险等级与修改建议的审查报告。全程每次工具调用受**运行时检测器**约束，效果由**量化评测集**验证。

**四根支柱**：会规划（plan）· 会反思（reflect）· 有护栏（detector）· 能量化（eval）

---

## 功能

- **全链路**：`parse → intent → plan → split → extract → review → reflect(条件边) → report`
- **plan 规划**：LLM 按合同类型自主选择重点审查维度与规则子集（8 类合同：劳动/房屋租赁/买卖/服务/保密/借款/合伙/其他）
- **reflect 反思循环**：条款数异常、要素"无"占比过高、置信度过低 → 回灌重做，最多 2 次，超限降级出报告
- **内置规则库**：`app/data/rules.json` 26 条规则（改 JSON 不改代码）
- **运行时检测器**：越权工具 / 危险参数 / 异常循环拦截，白名单放行（`app/services/detector.py`）
- **审计日志**：SQLite 记录每次审查完整 trace（合同 hash / 节点耗时 / 工具调用 / 检测器决策 / 最终报告）
- **量化评测**：30 份标注合同、7 类、129 个 gold 风险点，输出 Recall / Precision / F1
- **Streamlit 界面 + Markdown 导出 + Docker 部署**

## 快速开始

```bash
# 1. 安装依赖（uv）
uv sync

# 2. 配置密钥：复制 .env.example 为 .env，填入 DEEPSEEK_API_KEY
cp .env.example .env

# 3. 命令行审一份合同
uv run python run.py samples/劳动合同样本.txt
uv run python run.py samples/劳动合同样本.txt --out report.md   # 同时导出 Markdown

# 4. Streamlit 界面
uv run streamlit run app/ui.py          # 浏览器打开 http://localhost:8501

# 5. Docker 部署
docker compose up -d --build            # 浏览器打开 http://localhost:8501
```

## 评测与测试

```bash
# 全量评测（调用 DeepSeek，会产生费用；--limit 可只跑前 N 份）
uv run python -m evaluation.eval
uv run python -m evaluation.eval --limit 5

# M4 攻击注入对比实验（纯代码，不调 LLM，零成本；--save 存档）
uv run python -m evaluation.attack_exp --save

# 单元测试（纯代码，不调 LLM、不花钱）
uv run python tests/test_detector.py    # 检测器：拦截率 100% / 误报率 0%
uv run python tests/test_audit.py       # 审计日志：完整 trace 可查、参数脱敏
```

## 目录结构

```
ContractGuard/
├── docs/                  # PRD.md 需求 / TECH.md 技术 / DECISIONS.md 决策记录
├── app/
│   ├── config.py          # 配置（读 .env）
│   ├── llm.py             # LLM 封装（get_llm + invoke_with_retry）
│   ├── ui.py              # Streamlit 演示界面
│   ├── agent/
│   │   ├── state.py       # ContractState
│   │   ├── graph.py       # LangGraph 编排
│   │   └── nodes/         # parse / intent / plan / split / extract / review / reflect / report
│   ├── services/
│   │   ├── rules.py       # 规则库加载与按类型过滤
│   │   ├── detector.py    # 运行时检测器
│   │   ├── audit.py       # SQLite 审计日志
│   │   └── runner.py      # 统一审查入口（trace 串联）
│   └── data/rules.json    # 内置规则库（26 条）
├── evaluation/            # 30 份评测集与 Recall/Precision/F1 脚本
├── tests/                 # 检测器 / 审计日志单元测试
├── samples/               # 测试样本
├── run.py                 # CLI 入口
├── Dockerfile
└── docker-compose.yml
```

## 里程碑

| 片 | 内容 | 状态 |
|---|---|---|
| M1 | parse→split→extract→review→report 最小闭环 | ✅ |
| M2 | plan 规划 + reflect 反思循环 | ✅ |
| M3 | 规则库扩充 + 30 份评测集 + 量化指标 | ✅（30/30 全量跑通：Recall 88.37% / Precision 81.43% / F1 84.76%） |
| M4 | 运行时检测器接入 + 单元测试 + 攻击注入对比实验 | ✅（21 攻击样本拦截率 100% / 误报率 0% / 单次拦截 <0.1ms） |
| M5 | Streamlit + 报告导出 + 审计日志 + Docker | ✅ |

## 文档

- `docs/PRD.md`：需求文档 v2.0
- `docs/TECH.md`：技术开发文档 v1.0
- `docs/DECISIONS.md`：决策记录（技术取舍与踩坑结论）