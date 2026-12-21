# 决策记录（DECISIONS）

> 开发过程中的技术取舍、踩坑结论、方向调整都记在这里，每条带日期。开发前先读本文档与 PRD、TECH。

## 2026-12-21

- **决策**：项目方向定为"合同审查 Agent"，且从"6 节点固定流水线"升级为"plan 规划 + reflect 反思 + 检测器 + 评测"的 Agent 形态
  - **理由**：固定流水线"看不到亮点、不够 Agent"；加入规划与反思循环后体现 Agent 深度（会规划、会反思、有护栏、能量化）
- **决策**：前端用 Streamlit，不用 Vue
  - **理由**：法律系统已是 Vue，避免重复；时间投入 Agent 逻辑而非页面
- **决策**：单独做，不合并进法律咨询系统
  - **理由**：法律系统为 Flask+Vue+MySQL 传统全栈，本项目为 LangGraph+Python Agent 编排，技术栈两张皮；合并稀释亮点
- **决策**：用 uv 而非 venv
  - **理由**：本机已装 uv，锁版本干净、速度快
- **决策**：法规检索用内置规则库，不做重型 RAG
  - **理由**：避免与法律系统功能重叠
- **环境记录**：`uv sync` 解析到 CPython 3.15.3；关键依赖 langgraph 1.3.5 / langchain-openai 1.8.11 / langchain-core 1.9.6 / pypdf 7.4.2 / python-docx 1.2.0 / pydantic 2.14.4
- **环境记录**：DeepSeek key 从法律项目 `.env` 复用，写入本项目 `.env`（变量名映射 LLM_API_KEY→DEEPSEEK_API_KEY）
