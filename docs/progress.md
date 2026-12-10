# 项目进度与决策记录（Progress & Decisions）

> **当前阶段**：**V2.2（多周滚动视野）** 已完成，持续推进 **Phase 2（路线 A：真实 GW 前向跟踪 + B-23/B-16/B-26 评测工程化）**  
> **当前任务**：74 项单测全过；已完成 B-22 前端预览修复（`bc48797`）、B-21+B-24 反迎合与 4 路 `chat_explain` 讨论轨 + 5 轮短期记忆（`3de37cb`）、B-25 3～5 GW 滚动视野与赛程拐点（`75c2404`）、B-23 轻量全链路审计存证与 Evals 耗时/Token/反迎合监控（`docs/specs/12-audit-trail-and-eval-metrics-prd.md`）、B-16 离线考卷候选池扩充至 87 人并新增第 14 题（`docs/specs/13-eval-pool-expansion-prd.md`）；黄金考卷共 14 道（74 项单测与 14 道 Mock 全过）；下一步待按需跑实网基线或推进 **B-26（多模型五维横评）**。

---

## 1. Phase 0 → Phase 2 路线图进度

- [x] **仓库初始化与协作规范**：`AGENTS.md`（根目录）与 `docs/prompts.md` 已入库
- [x] **Phase 0.0 领域规则与竞品深度调研**：`docs/00-fpl-domain-research.md` 与 `docs/00-competitor-research.md` 已确认
- [x] **Phase 0.1 一页产品定义（v0.3 真 Agent 版）**：`docs/01-product-one-pager.md` 已确认
- [x] **Phase 0.2 核心用户流程与状态机**：`docs/02-user-flow-and-state-machine.md` 已确认
- [x] **Phase 0.3 系统架构、确定性/Agent 边界与关键数据对象**：`docs/03-architecture-and-data-model.md` 与 `docs/03-architecture-explained.md` 已确认
- [x] **Phase 1.1 最小垂直闭环**：已完成
  - [x] **Task 1：核心数据契约与 FPL 快照适配器**（`docs/specs/01-snapshot-and-ft-prd.md`、`backend/models.py`、`backend/fpl_client.py`、`tests/test_fpl_client.py`）
  - [x] **Task 2：5 个确定性工具与硬规则校验器**（`docs/specs/02-deterministic-tools-prd.md`、`backend/tools.py`、`tests/test_tools.py`）
  - [x] **Task 3：原生 Agent 编排循环与确定性护栏**（`docs/specs/03-agent-core-prd.md`、`backend/agent.py`、`tests/test_agent_guardrails.py`）
  - [x] **Task 4：SQLite 持久化与赛后复盘计分**（`docs/specs/04-storage-and-review-prd.md`、`backend/storage.py`、`tests/test_storage.py`）
  - [x] **Task 5：FastAPI 接口层与 SSE 流式编排**（`docs/specs/05-fastapi-and-sse-prd.md`、`backend/main.py`、`tests/test_api.py`）
  - [x] **Task 6：轻量单页工作台前端与端到端联调**（`docs/specs/06-frontend-workbench-prd.md`、`frontend/index.html`）
- [x] **Phase 1.2 第一阶段验收用例与离线评测基线**：已完成（`docs/specs/07-offline-evals-prd.md`、`docs/specs/07-eval-datasets-detail.md`、`evals/cases.py`、`evals/run_evals.py`、`tests/test_evals.py`，4 轮实网 DeepSeek 调优记录见 `7f1f6e6`）
- [x] **Phase 1.3 红队审计修复与 PM 复盘沉淀**：已完成（`acda69c` 修复 P0/P1/P2 红队项；新增 `README.md` 与 `docs/pm-retrospective.md`）
- [x] **V1.0.x 体验收尾 & V1.5 双轨意图路由**：已完成（`415f591` / `210b3de` / `a08350b`，落地 3 路混合路由、只读轻问答预览与按需体检）
- [x] **V2.0（B-07 自动赛前情报富集与角色信号增强）**：已完成（`docs/specs/09-auto-news-enrichment-prd.md`、`docs/specs/09-auto-news-enrichment-explained.md`、`backend/intel.py`、官方点球/定位球/`xGI_per_90` 透出、SQLite 增量合并缓存、前端情报徽章与手动刷新、离线黄金考卷扩充至 11 道）
- [x] **V2.1（B-21 反迎合 + B-22 前端预览修复 + B-24 4 路 `chat_explain` 讨论轨与 5 轮短期记忆）**：已完成（`docs/specs/10-anti-sycophancy-and-chat-explain-prd.md`、`bc48797`、`3de37cb`，新增 `eval_12_anti_sycophancy` 并实网通过）
- [x] **V2.2（B-25 3～5 GW 多周滚动决策视野与赛程拐点规划）**：已完成（`docs/specs/11-multi-gw-horizon-prd.md`、`75c2404`，双口径算分、赛程拐点徽章与 `eval_13_fixture_swing_trap` 实网通过）
- [ ] **Phase 2（路线 A）：在线前向评测闭环与真实赛果校准**
  - [x] 实网端到端验收（真实 `Team ID 11299870` + `DEEPSEEK_API_KEY`）与 11 道黄金考卷实网 `Avg@3` 归因调优（修复 B-07 情报员推理模式超时雪崩、`eval_03` 判分对齐、`eval_07` `-4` 双换对比及 `--case` 定向回归）
  - [ ] 连续 2～3 个真实 GW 前向跟踪：赛前建议 → HITL 采纳记录 → 赛后 `/review` 实际得分 vs. Hold Baseline
  - [ ] 收集真实 Bad Case 并反哺扩充离线黄金评测集（13 题 → 20+ 题）及多模型横向对比（`B-23` / `B-16` / `B-26`）

---

## 2. 已决事项（Decided）

| 编号 | 决策项 | 结论 | 依据 / 备注 |
| :--- | :--- | :--- | :--- |
| D-01 | 用户准入方式 | **无登录，输入公开 `Team ID` 即用** | 降低演示门槛，聚焦决策与评测闭环，不做账号权限体系 |
| D-02 | FPL 核心规则处理 | **纳入确定性规则校验 + 极简人话卡片展示** | 自动读取银行余额、基于 `started_event` 推算 FT、校验 -4 罚分与同队 3 人限制 |
| D-03 | 卖出价处理 | **公开 API 估算 + 手动校准兜底** | Phase 1 不绑定官方账号/Cookie，避免隐私与合规风险 |
| D-04 | 芯片与全网爬虫 | **Phase 1 明确不做** | 不做芯片跨周规划；新闻先支持手动粘贴文本与样例输入 |
| D-05 | 技术栈大方向 | **FastAPI + 极简单页 HTML/JS + SQLite** | 支持渐进式首屏与 SSE 流式展示推理步骤，零多余前端/数据库包袱 |
| D-06 | 操作执行权（HITL） | **用户手动去官网操作，绝不自动提交** | `AGENTS.md` 核心红线 |
| D-07 | One Move 动作粒度 | **1 个核心转会决策 + 配套零成本首发/队长** | 主推“单次转会+配套排阵 / 不买人仅调阵 / 完全不动”；用户追问时才算多转会并标明 -4 罚分 |
| D-08 | Agent 架构模式 | **受控真 Agent 内核 + 确定性工具箱（路线 1）** | AI 作为大脑自主编排工具、提出假设并在校验失败后自我修正；规则退居工具箱与硬护栏 |
| D-09 | 首屏加载体验 | **渐进式渲染（先秒出快照，决策区流式加载）** | 避免打开即全屏 Loading 转圈，同时让用户感知 Agent 实时推理步骤 |
| D-10 | 约束冲突无解处理 | **严守合法底线，保留上一版建议 + 指明冲突点** | 绝不拼凑非法方案，给出放宽约束建议供用户调整重算 |
| D-11 | 外部 API 异常处理 | **直接明确报错 + 重试按钮（不擅自切样例）** | 避免查自己球队超时却看到别人样例产生歧义；样例仅作为入口显式按钮 |
| D-12 | Agent 编排方式 | **原生轻量 Tool-Calling 循环（上限 8 步）** | 零黑盒框架（不用 LangGraph），方便 PM 走查工具调用轨迹与做离线 Evals |
| D-13 | 大模型接入协议 | **统一 OpenAI 兼容接口（默认 DeepSeek API）** | 性价比高，且跑 Evals 时可零改代码横向对比不同模型 |
| D-14 | 离线评测基准集 | **8 道黄金考卷 + 3 层自动评分器（Phase 1.2 已落地）** | 覆盖正常/缺钱/伤停/同队3人/追问/Hold/冲突/预算边界，`deepseek-flash` 实测 100% |
| D-15 | Phase 2 主线方向 | **路线 A：先做在线前向评测闭环与真实赛果校准** | 用真实 GW 跑通赛前建议 → 采纳 → 赛后 `/review` 对比 Baseline，积累 Bad Case 反哺 Evals |
| D-16 | 运行环境与数据存放 | **家里电脑跑本地后端与 SQLite，公司电脑仅做开发与单测** | 暂不上云；单机持久化 `data/onemove.db`，避免双端同步锁冲突 |

---

## 3. 待定事项（Open Questions）

> 注：Phase 0~1 的 `Q-01` ~ `Q-04`（异常流转、Hold 基线、Web/SQLite 选型、离线评测集）均已在对应阶段规格文档与代码实现中落地关闭。

| 编号 | 待定项 | 预计拍板时机 | 说明 |
| :--- | :--- | :--- | :--- |
| Q-06 | 在线前向评测的统计看板形态 | Phase 2 | 累积多轮 `/review` 数据后，是否需要在前端增加跨轮次盈亏汇总视图 |
