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

## M2（2026-12-21）plan 规划 + reflect 反思循环

- **决策**：保留 M1 的 `intent` 节点负责合同类型识别，`plan` 节点置于其后做维度规划与规则子集选择
  - **理由**：plan 的输入含"合同类型"，需先有类型；intent 已在 M1 落地，不重复实现
- **决策**：plan 的候选规则只传入"适用于当前合同类型"的规则，`selected_rule_ids` 必须是候选子集，未选中时降级为全量适用规则
  - **理由**：避免 LLM 选中不适用的规则，同时满足 PRD 4.1"不同合同类型产出不同规则子集"
- **决策**：review 只审查 plan 选中的规则子集，且 `RiskItem` 补 `confidence` 字段
  - **理由**：对齐 PRD 4.5"只针对计划内规则审查"与 TECH 4.5 的风险项字段
- **决策**：reflect 用三条规则判断质量（条款数 <3 或 >50、要素"无"占比 >60%、风险平均置信度 <0.5），无 LLM
  - **理由**：TECH 4.6 规定 reflect 为规则判断，阈值按经验设定
- **决策**：重做循环最多 2 次，`needs_rework` 折叠"质量不足且未超限"的判定，超限强制走 report
  - **理由**：PRD 4.6 约束"最多重试 2 次，超限降级不卡死"；折叠后条件边只需判断 needs_rework 一个布尔量
- **决策**：反思回灌时把 `rework_reason` 传给 split/extract 的 prompt
  - **理由**：避免 temperature=0 下重跑结果不变，让循环真正有效

## 2026-12-21 代码质量审查（对照 PRD/TECH 契约）

- **修复**：parse 节点补异常捕获 + "换提取方式/编码重试"，解析失败返回 `error` 而非抛裸异常
  - **理由**：原实现对不存在的文件、损坏 PDF、GBK 编码文本均抛裸异常，违反 TECH §6.3 与 PRD 4.2"解析失败换解析器重试"
- **修复**：intent / split / extract / review 四个 LLM 节点补 try/except，调用失败写入 `state.error`
  - **理由**：原实现 LLM 超时或 structured output 解析失败会抛裸异常中断整个图，违反 TECH §6.3
- **修复**：reflect / report 补 error 短路（error 存在时返回 `{}`）
  - **理由**：对齐 TECH §6.3"error 存在时后续节点直接短路"
- **文档同步**：TECH.md 结构树补 intent.py；§3.2 条件边改为从 reflect 出发；§4 补 intent 节点节并重新编号
  - **理由**：M1 引入的 intent 节点此前未在 TECH 结构树与节点设计章节体现，条件边代码示例也停留在旧版（从 review 出发）
