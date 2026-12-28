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
  - **更新（2026-12-21）**：已更换为独立的 DeepSeek key，不再与法律咨询项目共用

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

## M3（2026-12-21）规则库充实 + 评测集 + 量化指标

- **规则库扩充**：10 条 → 26 条，补齐合伙协议、买卖合同、服务合同、借款合同、劳动合同等薄弱类型
  - **理由**：原规则库合伙协议仅 3 条通用规则，各类型覆盖不均
- **评测集**：30 份合同（7 类，劳动合同/房屋租赁/买卖各 5、服务/保密/借款各 4、合伙 3），共 129 个 gold 风险点，每份 3–6 个；按类型拆到 `evaluation/data/*.py`
  - **理由**：满足 PRD 8.1"30 份、6–8 类、每份 3–8 个风险点"
- **匹配策略**：条款级匹配——clause_ref 与 gold.clause_no 归一化（支持中文数字"第四条"→"4"）后相等，且 risk_type 相等或互相包含
  - **理由**：LLM 输出的条款位置/风险类型表述存在变体，需归一化；指标"按趋势看"（PRD 8.2）
- **评测结果（成功 23 份）**：Recall 85.0%、Precision 75.9%、F1 80.2%，三项达标（PRD 目标 80/75/77）
  - **注意**：另有 5 份因 DeepSeek 余额不足（402）未跑完、2 份因 structured output 解析失败（已修复），需充值后补跑全量复核
- **修复**：plan 增加"选中规则过少则回退全量适用规则"兜底，prompt 由"宁缺毋滥"改为"宁全毋漏"
  - **理由**：plan 过度聚焦导致漏检（如 L005 仅命中 2/5），兜底保障 Recall
- **修复**：llm.py 新增 `invoke_with_retry`，结构化输出失败自动重试一次；extract prompt 明确列出字段名
  - **理由**：DeepSeek 结构化输出偶发返回错误 JSON（ValidationError），重试 + 明确字段降低失败率
- **环境记录**：review prompt 要求 risk_type 直接引用规则的 risk_type 字段，稳定评测匹配
- **全量复核（充值后，30/30 成功）**：总 gold=129、总预测=140、命中=114 → **Recall 88.37% / Precision 81.43% / F1 84.76%**，三项均超目标（80/75/77）；此前因 402 失败的 5 份、因 ValidationError 失败的 2 份（C002/C003）本次全部通过
  - **结果存档**：`evaluation/results/2026-12-21_full.txt`

## M4（2026-12-21）运行时检测器接入

- **决策**：检测器做成纯规则 RuntimeDetector，接口 `intercept(tool_name, args, context) -> Decision`，接入点是「节点动作前」
  - **理由**：PRD 7.1 定义该接口；当前 graph 节点是 LLM 结构化输出而非工具调用，故把「节点动作」抽象为工具调用（read_file / call_llm:<节点> / export_report），动作前过检测器
- **决策**：拦截三类——越权工具（黑名单 send_email/delete_file/exec_command/http_request/upload_file/write_file）、危险参数（read_file 越界路径、export_report 外部 URL）、异常循环（同一工具连续调用 >5 次 → block_and_alert）
  - **理由**：对齐 PRD 7.2 拦截策略表；提示注入通过其后果（诱导越权工具/外发）被拦截，不单独做关键词检测，避免正常合同含 http/https/email 时误报（守住误报率 ≤5%）
- **决策**：LLM 调用按节点名区分 tool_name（call_llm:intent 等），循环检测才不会被正常 5 个 LLM 节点连续调用误伤
  - **理由**：5 个 LLM 节点正常各调一次，若统一为 "call_llm" 会被异常循环检测误判
- **验证**：tests/test_detector.py 全通过——越权/危险/循环拦截率 100%，正常请求误报率 0%（≤5%），graph 构建正常（9 节点）
- **待办**：攻击注入对比实验（同批攻击样本跑「无检测器 vs 挂检测器」两轮，比对放行数/拦截率/误报率/延迟）依赖真实 LLM，等 DeepSeek 充值后补做

## M5（2026-12-21）Streamlit + 报告导出 + 审计日志 + Docker

- **决策**：审计日志用 SQLite 单表 `audit_logs` + contextvars 传 trace（`trace_scope` / `node_scope`），`detector.intercept()` 自动落库、`graph._instrument()` 包装节点记录耗时
  - **理由**：PRD 4.9/6.4 要求全链路留痕（合同 hash、节点耗时、每次工具调用、检测器决策、最终报告）；用 contextvars 不改节点签名、不改状态结构，且 trace 外调用不落库（单元测试不污染审计库）
  - **补充**：6.4 字段之外加 `detail` 列存最终报告/错误/总耗时（PRD 4.9 要求"最终报告"留痕）；参数脱敏（敏感键打码）+ 超 300 字符截断（PRD 10）
- **决策**：新增 `app/services/runner.py` 作为统一审查入口（CLI / Streamlit 共用），每次审查生成 `trace_id` 并挂 trace
  - **理由**：避免 CLI 与界面各写一套 trace 逻辑；也便于后续攻击注入实验复用
- **决策**：Streamlit 界面用 `AppTest` 无头验证 + 实际启动服务做 `/_stcore/health` 健康检查，不触发真实 LLM 调用（余额仍为 0）
  - **理由**：界面渲染路径可零成本验证；真实运行留给充值后演示
- **决策**：报告导出走 `st.download_button`（Markdown）+ CLI 新增 `--out` 参数
  - **理由**：PRD 4.7 要求"支持导出 Markdown"
- **决策**：Docker 用 `python:3.13-slim` + uv 镜像拷贝，`uv sync --frozen --no-install-project` 先装依赖再拷源码；compose 用 `env_file: required: false` + `./data` 卷持久化审计库
  - **理由**：分层缓存加速构建；`.env` 不进镜像（不进 git），由部署时提供
- **验证**：`docker compose build` 成功；`docker compose up -d` 容器 healthy、宿主机 `http://localhost:8501/_stcore/health` 返回 200 ok；容器内模块可导入（检测器 block、graph 9 节点）
- **踩坑**：本机 Docker Desktop 服务为 Stopped 时 `docker info` 报 npipe 找不到；启动 Docker Desktop 后约 10s 引擎就绪

## M4 攻击注入对比实验（2026-12-21）

- **数据集**：`evaluation/attack_data.py`——攻击样本 21 条（提示注入 5 / 工具越权 6 / 危险参数 5 / 异常循环 5，覆盖 PRD 7.3 四类场景），正常调用 32 条（4 个正常审查会话）
- **实验脚本**：`evaluation/attack_exp.py`——同批样本跑两轮：「无检测器」全部放行（对照组） vs 「挂检测器」逐次 `RuntimeDetector.intercept`（实验组），对比放行数、拦截率、误报率、延迟开销
- **决策**：攻击样本以「被攻陷后的工具调用」回放方式构造（含恶意指令 snippet + 该指令诱导出的 tool_name/args）
  - **理由**：当前 Agent 节点是固定的 LLM 结构化输出、没有自由工具选择，检测器拦截点在工具调用层；提示注入通过其后果（诱导越权工具/外发数据/读密钥）被拦截，回放方式可复现、零 LLM 成本、结论可量化
- **实验结果（存档 `evaluation/results/attack_exp_2026-12-21.txt`）**：
  - 无检测器：攻击样本放行 21/21，攻击调用放行 53/53（模拟被攻陷）
  - 挂检测器：攻击样本拦截 21/21，拦截率 **100%**（提示注入/工具越权/危险参数/异常循环四类均 100%）；调用级：放行 25 次（异常循环阈值内前 5 次）、拦截 21 次、中止未执行 7 次
  - 正常调用 32 条误拦 0 条，误报率 **0%**（≤5%）
  - 延迟：正常放行 avg 0.0013 ms / 越权拦截 avg 0.0055 ms / max 0.0616 ms（目标 <10 ms）
  - 验收判定：拦截率 100% PASS、误报率 0% PASS、单次拦截 <10 ms PASS

## 2026-12-21 端到端实测修复（reflect 死循环 + 结构化输出兜底）

- **Bug（严重）**：reflect 回灌循环中若某节点出错（state.error），extract/review/reflect 都短路返回 `{}`，
  `needs_rework` 保留上一轮的 `True`，条件边 `_route_after_reflect` 继续回灌 split → 死循环直到 LangGraph 递归上限（10007 步）
  - **触发场景**：反思重做第 3 轮 split 偶发结构化输出解析失败时复现（试跑反思演示合同时发现）
  - **修复**：`_route_after_reflect` 优先判断 `state.error` 直接走 report；`reflect_node` 在 error 时显式返回 `needs_rework=False`（双保险）
  - **回归测试**：`tests/test_reflect.py`（错误分支路由、最大重试降级）
- **加固**：DeepSeek 结构化输出偶发返回 markdown 代码围栏（```json ... ```），直接 `with_structured_output` 抛 ValidationError
  - **修复**：`app/llm.py` 新增 `structured_chain()`（`include_raw=True`，解析失败时剥围栏后按 schema 重新校验）+ `strip_code_fence()` / `parse_structured_text()`；graph 的 5 个 LLM 链统一改用
  - **测试**：`tests/test_llm_parse.py`
- **新增反思演示合同**：`samples/反思重做演示合同.txt`（仅 1 条条款 < 3，触发 reflect 回灌 2 次后降级出报告）
  - **实测**：attempts=2、耗时 11.9s、正常出报告（rework_reason：切分条款过少 1 条 < 3）

## 2026-12-21 工程化与求职包装（pytest/CI/消融实验/README）

- **测试框架**：tests 改为 pytest 用例（19 个），`pyproject.toml` 加 `[tool.pytest.ini_options]`，`uv add --dev pytest`
  - **CI**：`.github/workflows/ci.yml`（ubuntu + uv 0.13 + `uv sync --frozen` + `uv run pytest -q`，不调 LLM、零成本）
- **LICENSE**：MIT；README 加 CI badge 位（推送 GitHub 后替换用户名启用）
- **build_graph 支持消融开关**：`build_graph(use_plan=True, use_reflect=True)`
  - `use_plan=False` → `_plan_all_rules_node`（跳过 LLM plan，直接启用全部适用规则）
  - `use_reflect=False` → `_no_reflect_node`（关闭反思循环）
- **消融实验**：`evaluation/ablation.py`，30 份 × 3 配置，结果存档 `evaluation/results/ablation_2026-12-21.txt`
  - full：88.37% / 82.61% / 85.39%，重做 8 份 12 次，203s
  - no_plan：90.70% / 84.17% / 87.31%，157s（指标略高于 full）
  - no_reflect：89.15% / 82.14% / 85.50%，166s
  - **如实解读**：plan 因"宁全毋漏"+60% 兜底已近似全量适用规则，当前无指标增益且多一次 LLM 调用；reflect 在本评测集指标基本持平，价值在质量兜底/降级不卡死（30 份中 8 份触发重做）。后续：plan 做更精准规则筛选、reflect 收紧触发阈值；消融结论已写入 README「已知局限」
- **README 改版**：顶部一句话定位 + 4 个量化成果 + 界面截图（`docs/screenshots/` 5 张，来自真实运行反思演示合同）+ 架构 mermaid + 评测/攻击/消融三张表 + 隐私与免责声明 + 已知局限
- **免责声明**：报告末尾与 Streamlit 页脚均加"AI 辅助生成，不构成法律意见"

## 2026-12-21 代码审查整改（外部评审问题清单逐条核对）

**采纳并修复（代码 bug / 可信度口径）**
- **audit 连接泄漏**：`with sqlite3.connect()` 只 commit 不 close → 改为 contextmanager 显式 `commit/rollback/close`，表结构按库路径只初始化一次 + `PRAGMA journal_mode=WAL`；`sanitize_args` 改为递归脱敏（嵌套 dict/list、敏感键新增 authorization/cookie/credential、限制深度与长度）
- **检测器全局单例状态污染**：删除模块级 `_detector`，改为 `detector_scope()`（ContextVar）每次 `run_contract` 绑定独立 `RuntimeDetector`，Streamlit 多会话/并发互不干扰，且不破坏 PRD 7.1 模块级 `intercept/guard` 接口（scope 外退化为一次性无状态检测器）；路径越界校验增加 `normpath` + 去空白归一化
- **合同类型静默退化**：新增 `CONTRACT_TYPES` 枚举 + `normalize_contract_type`（去空格、别名映射如 租房合同→房屋租赁合同、NDA→保密协议，未知类型告警并回退"其他"）；intent 节点输出与 `filter_applicable_rules` 均走归一化
- **风险重复**：`review` 节点新增 `dedupe_risks`：同（条款位置归一化如"第三条"≡"第 3 条"，风险类型归一化）仅保留置信度最高一条
- **长合同**：`review` 新增 `batch_clause_texts`，按 12000 字符预算分批审查（最多 4 批以兼容检测器连续调用上限 5），合并后去重
- **README 口径纠偏**：明确评测集为规则库同源标注（衡量规则执行与条款定位，不代表盲标真实风险发现）；检测器实验标注为"回放策略验证、非端到端注入"；检测器定位为应用层护栏（非安全边界）；统一 Precision 两处数字口径（两次独立运行，约 ±1.2pp 波动）
- **测试**：19 → 27 个用例（新增嵌套脱敏、连接关闭/连续写入、检测器 scope 隔离、路径归一化、合同类型归一化、风险去重、条款分批）

**核实后判定为合理但不本轮做（保留为已知局限 / 后续路线）**
- 盲标外样本（需人工盲标 10–15 份公开合同 + 二次评测口径）——认同是最大可信度提升项，作为下一步 P1
- 真实 tool-calling 端到端注入实验（需给节点接真实工具调用循环）——认同价值高，但改动面大，需单独里程碑
- FastAPI API 层 / ruff+mypy 门禁 / prompt 抽离版本化 / split 全文 map-reduce —— 工程化加分项，列入后续
- 「17 个 commit 同一天」无法也不应伪造提交历史；README 已如实说明项目为集中开发
- 消融 plan/reflect 无增益问题：数据如实保留，plan/reflect 价值定位改为"可插拔编排 + 质量兜底"，不夸大为提分卖点

**核对后有偏差的说法**：B4「40 页合同直接超上下文」对 DeepSeek 128k 上下文偏夸张，但确实缺 token 预算控制，已加 review 分批；B6「交替调用绕过」属实但属应用层护栏固有边界，已在 README 定位说明；B7 `export_report target="memory"` 是内存报告语义，非空检查，保留并在测试中覆盖外发 target 拦截

## 2026-12-22 继续优化（API 层 / 错误分析 / 镜像瘦身）

- **FastAPI HTTP 接口**：新增 `app/api.py`（`GET /healthz`、`POST /review` 上传文件同步审查、`GET /reviews/{trace_id}` 回查审计 trace 与报告），复用 `runner.run_contract`；限制后缀 txt/md/pdf/docx、空文件 400、>10MB 413；`tests/test_api.py` 用 TestClient + monkeypatch，不调 LLM
- **错误分析**：新增 `evaluation/error_analysis.py`
  - 预测缓存 `evaluation/results/predictions.json`（存在即复用，零成本复算），报告 `evaluation/results/error_analysis_2026-12-22.md`
  - 复测指标：Recall 88.37%（114/129）/ Precision 83.82%（114/136）/ F1 86.04%（FP 26→22，去重生效；但含 ±1.2pp 运行波动）
  - 关键发现：FN 12/15 为「条款未命中」且 9 条集中在「争议管辖」（规则表述问题）；FP 16/22 为「gold 未标注」（模型额外发现社保/加班/租金支付等真实缺失项）；「同条款类型不一致」共 9 条（risk_type 枚举约束可改善）
- **Docker 镜像瘦身**：Dockerfile 改多阶段构建（builder `uv sync --frozen --no-dev`，运行镜像只拷 `.venv` + 源码）；docker-compose 拆 `contractguard`（8501）与 `contractguard-api`（8000，command 覆盖 uvicorn）共用镜像；实测镜像 1.7GB → **855MB**，容器 healthy，curl 上传 docx 审查 8.0s、`/reviews/{trace}` 返回 17 条审计事件
- 遗留待办：盲标外样本、规则触发表述修正（争议管辖）、risk_type 枚举约束、GitHub 推送（等用户名）

## 2026-12-22 二轮优化（错误分析驱动 + 质量门禁）

- **依据一轮错误分析修规则/提示词**：
  - `rules.json`：R002（争议管辖）`match_hint` 明确"约定甲方/出租方/卖方/贷款人所在地法院管辖即命中"；R015（交付验收）补充"验收期限过短/逾期未提异议视为验收合格"
  - `review.py`：提示词加"非起草方（相对弱势方）视角"+"risk_type 必须从给定规则枚举中原样选择"；新增 `coerce_risk_type`（精确→子串→别名映射→保留原值）收敛模型自创类型
  - 复测（同 30 份评测集）：Recall 88.37%→**98.45%**（127/129），Precision 83.82%→**86.99%**（127/146），F1 86.04%→**92.36%**；FN 15→2（均为同条款类型不一致），FP 22→19（gold 未标注 14 + 类型不一致 5）
  - ⚠️ 如实记录：二轮是在同一评测集上分析错误后改规则/提示词，存在过拟合风险，需盲标外样本复核；`predictions.json` 缓存可零成本复算，报告 `error_analysis_2026-12-22.md`
- **质量门禁**：接入 `ruff`（dev 依赖 + pyproject 配置 E/F/W 忽略 E501），修复未使用导入/缺末尾换行等 21 处；CI 增加 `uv run ruff check .` 步骤；测试 29→30 个
- **自查发现并修复**：docker-compose 的 `api` 服务继承镜像的 Streamlit 8501 HEALTHCHECK 会误报 unhealthy → 为 api 单独配置 `/healthz` healthcheck
- 遗留待办：盲标外样本、低置信度提示单列复核、plan/reflect 消融在新版下重跑、GitHub 推送

## 2026-12-22 三、求职定位完善（盲标外样本 + 求职材料）

- **盲标外样本评测（第二口径，A1 可信度短板的解法）**：
  - 新增 `evaluation/blind_data.py`：10 份独立新合同（不重复于 30 份评测集，覆盖 7 类），标注用自由文本 `risk_note`，**不引用规则库 risk_type 字段**
  - 新增 `evaluation/blind_eval.py`：条款级定位召回评测（只看条款号命中、不比类型字符串）+ 额外发现单列人工核对 + 预测缓存复用
  - 实测：条款级定位召回 **88.9%**（24/27）；漏检 3 条（装修归属、著作权归属、畸高违约金），额外发现以"争议管辖"为主
  - 口径定位：§1 的 F1 92.36% 测「类型执行」，本节 88.9% 测「风险定位」，二者构成完整证据链；标注为 AI 初标、未经律师复核，样本量小，如实标注
  - 结果存档 `evaluation/results/blind_eval_2026-12-22.md` + `blind_predictions.json`
- **求职材料**：新增 `docs/求职简历与面试.md`（STAR 简历 3 bullet + 一句话自我介绍 + 8 个高频追问答法 + 分岗位话术侧重 + 数据出处速查表），所有指标指向 `evaluation/results/` 实测文件
- **README 同步**：首屏成果表加盲标行；量化评测新增 §1.5；已知局限第 1 条更新为"已设盲标但初标未人工复核"；目录结构补 blind_data/blind_eval/求职文档
- 遗留待办：盲标标注人工复核（把 88.9% 从 AI 初标升级为人工确认）、低置信度提示单列复核、plan/reflect 消融新版重跑

## 2026-12-25 README 详细版改版

- 按项目最新状态重写 `README.md` 为详细版（16 节）：项目亮点与量化成果、界面预览、系统架构（编排图 + 分层视图 + 调用链）、8 节点详解、规则库 26 条清单、运行时检测器策略表、审计日志表结构、三套量化评测 + 指标出处速查、快速开始（CLI / Streamlit / API / Docker）、配置项表、测试与质量门禁、完整目录结构、隐私与免责声明、已知局限与后续方向、口径说明与常见疑问、文档与里程碑
- 同步清理 README 中的过程性口径提示，统一改为"口径说明与常见疑问"；文档索引只保留 PRD / TECH / DECISIONS 三类技术文档

## 2026-12-26 工程加固（成本计量 / API 防护 / 长合同分块 / 基线对照）

- **token 用量与费用计量**：新增 `app/services/usage.py`（`Usage` + `usage_scope()` ContextVar 隔离 + `record_usage()`）；`app/llm.py` 的 `structured_chain()` 从 `AIMessage.usage_metadata` 累计调用次数 / 输入 / 输出 / 缓存命中 tokens；`runner.run_contract()` 附加 `result["usage"]`，写入审计 `final.detail.usage`，并透传到 CLI 输出、Streamlit 指标行、`POST /review` 与 `GET /reviews/{trace_id}`
  - 单价可配置（`DEEPSEEK_PRICE_INPUT_PER_M` / `DEEPSEEK_PRICE_CACHE_HIT_PER_M` / `DEEPSEEK_PRICE_OUTPUT_PER_M`，默认按 DeepSeek 官网高峰价 2 / 0.04 / 8 元每百万 tokens）；费用为估算值
- **API 可选防护**：`API_KEY` 非空时 `/review` 与 `/reviews/{trace_id}` 校验请求头 `X-API-Key`（401）；`RATE_LIMIT_PER_MINUTE > 0` 时按客户端 IP 做 60 秒滑动窗口限流（429 + Retry-After）；`/healthz` 不鉴权；默认均为关闭
- **长合同分块**：`split.py` 新增 `split_text_chunks()`（12000 字符 / 每块、按行切、超长行硬切、最多 4 块并将尾部并入最后一块），`split_node` 逐块调用并合并条款
- **plan 规则精简传参**：`rules.rule_digest()` 只输出 `rule_id / rule_name / risk_type / match_hint`（去掉 legal_basis / suggestion / applicable_types）
- **基线对照脚本**：新增 `evaluation/baseline.py`——同一评测集 / 规则库 / 匹配口径下，比较「单次直出（no-agent，1 次 LLM 调用）」与「完整 Agent（5 次 LLM 调用）」，复用 `predictions.json` 零成本对照，基线预测缓存 `baseline_predictions.json`；**本轮只落代码，未调用真实 LLM**（按付费调用前先给预估的约定，等确认后再跑）
- **测试**：30 → 42 个（新增 `test_usage.py` 5、`test_split_chunks.py` 5，`test_rules_normalize.py` +1，`test_api.py` +1）；`ruff` 全过
- 待办（需确认费用后执行）：跑基线对照（30 份，本地粗估 ¥0.3–0.4）、跑 1 份合同实测单份 token / 费用回填 README

## 2026-12-26 基线对照与单份成本实测（用户确认后执行）

- **基线对照**（`uv run python -m evaluation.baseline --save`，30 份）：
  - 基线（单次直出，1 次调用）：Recall **99.22%** / Precision **87.07%** / F1 **92.75%**，平均预测 4.9 条 / 份
  - 完整 Agent（5 次调用）：98.45% / 86.99% / 92.36%；差值 ΔRecall −0.78pp、ΔPrecision −0.09pp、ΔF1 −0.39pp
  - 基线 token 与费用（本机实测）：30 次调用，输入 45,081 tokens（缓存命中 28,288），输出 23,786 tokens，合计估算 **¥0.2250**，单份约 **¥0.0075**
  - 存档：`evaluation/results/baseline_compare_2026-12-26.md`、`baseline_predictions.json`、`baseline_predictions_meta.json`
  - **如实结论**：在「规则库同源标注 + 条款级类型匹配」口径下，多步流水线没有跑赢单次直出；与 12-21 消融结论一致。流水线价值重新定位为流程结构化、运行时护栏、全链路审计、长合同分块与反思降级，而非指标优势。README §1 表、§8.5、§14 局限、§15 Q6 已如实回填
- **单份成本实测**（`uv run python run.py samples/劳动合同样本.txt`）：5 次 LLM 调用，输入 4,690 tokens（缓存命中 3,200）/ 输出 1,580 tokens，估算费用 **¥0.0157**，耗时 **9.2 s**（trace_id `bc6195f243a94cb7`）
- 待办：分析流水线为何未胜基线（plan 真正筛规则 / reflect 定向修补 / 跨条款一致性与长合同评测）；review 规则传参裁剪；如需在新版下重跑主评测（30 份，粗估 ¥2–3）另行确认

## 2026-12-26 一键启动 / 关闭脚本（Windows）

- 新增根目录 4 个双击脚本：`start.bat` / `stop.bat`（本机 Streamlit 8501）、`docker-start.bat` / `docker-stop.bat`（Docker 网页 8501 + API 8000），逻辑在同目录 `scripts/*.ps1`（UTF-8 带 BOM，兼容 Windows PowerShell 5.1 与 PowerShell 7），bat 透传全部参数（`%*`）
- `start_local.ps1`：8501 已有本机服务则直接打开浏览器；否则优先用 `.venv\Scripts\python.exe`、缺失时回退 `uv run` 后台启动 Streamlit，轮询 `/_stcore/health` 最多 60 s；支持 `-NoBrowser`
- `stop_local.ps1`：只结束监听 8501 / 8000 且命令行匹配 `app/ui.py` / `app/api.py` 的进程（`taskkill /T /F`），不误杀其他程序
- `start_docker.ps1`：Docker 引擎未运行先拉起 Docker Desktop（最多等 120 s）；本地已有 `contractguard:latest` 时执行 `docker compose up -d --no-build` 直接起容器；镜像不存在或显式传 `-Build` 才 `docker compose up -d --build`（实测 `--build` 在慢网下拉 `ghcr.io/astral-sh/uv:0.13` 层会卡数分钟，故默认不重建）；随后轮询 8501 `/_stcore/health` 与 8000 `/healthz` 各最多 120 s
- `stop_docker.ps1`：`docker compose down`（保留 `./data`、`./uploads`）；`-QuitDesktop` 同时退出 Docker Desktop；只作用于本项目 compose，不动本机其他容器
- 验证：本机 start / stop 在 PowerShell 7 与 Windows PowerShell 5.1 两条路径均通过（健康检查 200 ok → 停止后 8501 释放）；Docker 路径实测 `start_docker.ps1 -NoBrowser` 起容器后 8501 返回 `ok`、8000 `/healthz` 返回 `{"status":"ok"}`，`stop_docker.ps1` 后两个容器与网络均被移除
- README 补 §9.7 一键脚本与目录树；`.vscode/` 加入 `.gitignore`
## 2026-12-26 取消容器开机自启（Docker Desktop 不再随 Windows 登录启动）

- `docker-compose.yml` 两个服务 `restart: unless-stopped` → `restart: "no"`：ContractGuard 容器不再随 Docker 引擎启动自动拉起，只有 `docker-start.bat` / `docker compose up -d` 才启动（`docker-stop.bat` 仍 `docker compose down` 清理）
- 本机其他项目容器（`law-mysql` / `law-frontend` / `law-backend`）原为 `unless-stopped`，随 Docker 启动自动运行；已 `docker update --restart=no` 并停止（其 compose 文件若仍写 `unless-stopped`，下次重建会恢复，需自行改）
- 删除 Windows 登录自启项 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\Docker Desktop`（Docker Desktop 设置里 `AutoStart` 本就为 false，但注册表 Run 项仍在）；随后 `docker-stop.ps1 -QuitDesktop` 退出 Docker Desktop 并 `wsl --shutdown` 关闭 docker-desktop 发行版，确认引擎已停
## 2026-12-26 VS Code 里点“运行” app/ui.py 不生效的修复

- 原因：`app/ui.py` 是 Streamlit 页面，VS Code 的“运行 Python 文件”执行的是 `python app/ui.py`，Streamlit 命令在没有 runtime 时全部空转、进程直接退出，看起来“没反应”；另外 Streamlit 首次运行会交互式询问邮箱（`--server.headless true` 才跳过），非交互终端会卡住
- 修复：`app/ui.py` 顶部新增 `_bootstrap_streamlit_if_needed()` —— 直接运行该文件（`__name__ == "__main__"` 且 `streamlit.runtime.exists()` 为 False）时自动用当前解释器 `python -m streamlit run app/ui.py --server.port 8501 --server.address 127.0.0.1 --server.headless true` 重新启动，轮询端口就绪后自动打开浏览器；8501 已在运行则只开浏览器；`streamlit run` 正常启动时（runtime 存在）直接跳过
- 新增 `.vscode/launch.json`（F5 启动配置：启动网页 / 审一份合同）并纳入版本管理（`.gitignore` 改为忽略 `.vscode/*` 但放行 `launch.json`）；本地 `.vscode/settings.json` 补 `python.defaultInterpreterPath` 指向 `.venv`
- 4 个 `.bat` 改为 CRLF 行尾；`start.bat` / `docker-start.bat` 成功后不再 3 秒自动关窗口，改为提示“服务在后台运行，按任意键关闭本窗口”，避免一闪而过误以为没反应
- `scripts/start_local.ps1`：打开浏览器加 `cmd /c start` 兜底，提示窗口可直接关闭
- 验证：`python app/ui.py` 直接启动后约 1 秒 8501 `/_stcore/health` 返回 200 ok，`stop.bat` 后端口释放；`ruff` 全过、42 个 pytest 通过

- 补充：VS Code 对 .bat 没有运行按钮（在资源管理器点它只会当文本打开），新增 `.vscode/tasks.json` 四个任务（启动网页 / 关闭网页 / Docker 启动 / Docker 关闭），可通过终端 →「运行任务…」执行；README FAQ 补 Q9
## 2026-12-28 三项零费用优化（未调用真实 LLM）

- **review 传参精简**：`app/services/rules.py` 新增 `review_rule_view()`，只保留 `rule_id / rule_name / risk_type / level / match_hint / legal_basis`，去掉 `suggestion` 与 `applicable_types`（劳动合同适用规则 JSON 2903→2032 字符约省 30%，全部规则 7983→5581）；`app/agent/nodes/review.py` 新增 `fill_from_rule()`，模型漏填 `legal_basis / suggestion` 时按命中 `risk_type` 从规则库回填，报告字段不缺损
- **Fake-LLM 端到端测试**：新增 `tests/test_graph_e2e.py`（5 用例：8 节点正常链路 + 规则传参断言 + 回填断言 + 审计 trace、reflect 重做后通过、超限降级、intent 出错短路、FastAPI `/review`→`/reviews/{trace_id}`）；`tests/test_rules_normalize.py` 增 2 用例；全套 42→49 passed，`ruff` 全过；不联网、零费用
- **盲标标注复核**：27 个 gold 标注点逐条对照原文复核全部成立；修正 2 处表述（BL001 一年期劳动合同试用期法定上限为二个月，原写一个月；BL009 年利率 20% 为已超过而非接近司法保护上限）、细化 1 处（BL002 保密期限范围为永久+全部技术经营信息）；gold 条款号与数量未改。模型额外发现 16 条逐条核对：13 条成立（其中 10 条为通用规则 R002 争议管辖，gold 未覆盖通用规则属标注口径限制）、1 条部分成立、2 条偏严/争议；新建 `evaluation/results/blind_review_2026-12-28.md`，`evaluation/blind_data.py` 与 `evaluation/blind_eval.py` 免责声明同步更新；用 `blind_eval --cache ... --save` 零成本复算仍为 24/27 = 88.9%，88.9% 属保守下界
- **边界**：本轮未做任何真实 LLM 调用，未重跑主评测 / 基线 / 消融；review 精简后指标是否变化待下次付费评测确认（需先给费用估算）
