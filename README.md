# One Move — FPL 赛前决策 AI Agent 工作台

> 面向英超范特西（Fantasy Premier League）的**受控真 Agent 赛前决策工作台**：输入公开 `Team ID`（无需登录官方账号），秒级拉取球队现状与赛前情报，通过 **4 路混合意图路由**（闲聊秒回 / 轻问答只读 / 反迎合讨论轨 / 完整决策推演）自主编排 5 个确定性工具完成体检、候选检索、3～5 GW 滚动视野与赛程拐点评估、硬规则试错自修正与最优排阵，给出**逻辑自洽、100% 规则合法的本周唯一主推行动**（包含“不动”），并支持 HITL 确认与赛后 0 Token 实际得分复盘。

---

## 核心设计原则

1. **“不动（Hold）”是一等公民 + 反迎合铁律**：将“原封不动”和“不买人仅调首发/队长（`lineup_only`）”与转会操作平等比较，结合 5 FT 封顶机制、`2.0 分/FT` 出手参考门槛（满 5 FT 首笔降为 `0`）以及 3～5 GW 多周滚动净收益；面对玩家单纯质疑（未下达强制换人指令），Agent 通过独立的 `chat_explain` 讨论轨顶住压力维持原判，绝不当墙头草。
2. **严格的确定性 vs. 大模型边界**：
   - **确定性程序**负责客观事实与硬约束：FPL 公开 API 快照、点球/定位球/`xGI_per_90`/`deadline_time` 透出、从 `started_event` 推算 FT、整数 `0.1m` 预算与利润对半分卖出价、同队 ≤ 3 人、2/5/5/3 位置配额、3～5 GW 衰减加权滚动分与赛程拐点标签、最优首发排阵、护栏复核与赛后 0 Token 复盘算分。
   - **大模型（Agent）**只负责 4 件真正需要智能的事：① 赛前 RSS 情报提炼与非结构化伤停/轮换语义解析（经三重确定性防幻觉校验）；② 自然语言 What-if 约束转译与 4 路意图分流；③ 多轮工具编排与报错后的自我修正；④ 基于真实工具结果的权衡拍板与教练式自然对话。
3. **零黑盒编排 + 确定性护栏**：拒绝 RAG、LangGraph、Multi-Agent 与自动提交（严守 HITL）；采用原生轻量 Tool-Calling 循环（8 步熔断 + 最多 2 次护栏打回重做），代码逐字段核对结构化输出与工具返回值，封杀数字幻觉。
4. **双轨 Agent Evals**：
   - **离线回放评测（Offline Replay）**：14 道固定快照黄金考卷（7 道 P0 核心底线 + 7 道 P1 高阶边界，87 人/14 队可控候选池，覆盖基础规则、V2.0 隐性情报与角色上限、V2.1 反迎合、V2.2 赛程拐点陷阱、B-27 大池排雷）× 3 层确定性评分器 + 耗时/Token/反迎合率监控，无需等待真实英超开赛即可一键回归。
   - **在线前向复盘（Online Outcome）**：记录 HITL 采纳状态（每轮互斥保留最新 1 条），赛后拉取官方 `event/{gw}/live/` 真实得分对比 Hold Baseline（原封不动对照得分）与全服均分。

---

## 系统架构速览

```text
前端单页工作台 (frontend/index.html)
   │  0.5s 秒出快照 (POST /api/snapshot) + 按需体检/追问 SSE 流 (POST /api/agent/run)
   ▼
FastAPI 接口层 (backend/main.py) ──▶ SQLite 本地账本 (backend/storage.py)
   │  并发防重锁 (409) + 成本限流 (429)      校准值 / 决策轨迹 / 赛后复盘 / 情报缓存
   ▼
4 路混合路由 & 原生 Agent 编排 (backend/agent.py，OpenAI 兼容 / 按任务路由模型)
   │  oos (0 Token) / fast_qa / chat_explain / decision (上限 8 步 + 确定性护栏)
   ▼
5 个确定性工具箱 (backend/tools.py) ──▶ FPL API (fpl_client.py) & 赛前 RSS 情报 (intel.py)
   evaluate_hold_baseline / search_transfer_candidates / get_player_detail /
   simulate_and_validate_move / suggest_best_lineup
```

---

## 本地快速启动

### 1. 安装依赖（Python 3.12+）

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 配置环境变量（支持根目录 `.env` 自动加载）

复制 `.env.example` 为根目录 `.env`（已加入 `.gitignore`，后端启动时自动加载），或直接 `export`：

```bash
# 必填（运行真实 Agent 推演、情报提炼或 --mode live 离线评测时）
DEEPSEEK_API_KEY="your_deepseek_api_key"

# 可选（以下为默认值，支持任意 OpenAI 兼容端点横向对比）
DEEPSEEK_BASE_URL="https://api.deepseek.com"
DEEPSEEK_MODEL="deepseek-flash"        # 主决策推理模型
ROUTER_MODEL="deepseek-chat"           # 4 路意图分类模型
INTEL_MODEL="deepseek-chat"            # 赛前 RSS 情报结构化提炼模型
CHAT_EXPLAIN_MODEL="deepseek-chat"     # 反迎合自然讨论轨模型
ONE_MOVE_AUTO_INTEL="1"                # 设为 0 可关闭首屏自动抓外部 RSS（无代理/内网环境推荐关闭）
DB_PATH="data/onemove.db"              # 相对路径默认解析到仓库根目录下的 data/onemove.db
MAX_DAILY_AGENT_RUNS="50"
MAX_RUNS_PER_IP_PER_MINUTE="5"
```

> 仅查看球队快照（`/api/snapshot`）、手动校准（`/api/calibrate`）、赛后复盘（`/api/review`）及 Mock 离线评测均 **0 Token 消耗**，无需配置 API Key。

### 3. 启动本地工作台

```bash
uvicorn backend.main:app --reload
```

启动后在浏览器访问 `http://127.0.0.1:8000/`：
- 在首屏引导页（Landing Gate）输入任意公开 FPL `Team ID` 或粘贴官网球队链接（自动提取 `/entry/{id}` 纯数字）；
- 进入双栏工作台（左栏 15 人球场/列表事实账本 + 截止倒计时 + 赛前情报徽章；右栏默认干净引导不自动烧 Token，点击「开始本周全队体检」或直接提问即可按需触发）。

### 4. 本地数据备份与迁移

所有手动校准、采纳决策与赛后复盘均保存在单文件 SQLite 数据库（默认 `data/onemove.db`）中。建议每轮完赛复盘后顺手备份一份：

```bash
# 方式 1：使用 SQLite 在线安全备份（推荐，后端运行中也可安全执行）
sqlite3 data/onemove.db ".backup 'data/onemove.db.bak'"

# 方式 2：停止后端后直接复制文件
cp data/onemove.db ~/Desktop/onemove_backup_$(date +%Y%m%d).db
```

---

## 测试与离线评测指南

```bash
# 1. 运行全量单元测试（覆盖快照/FT、5 工具硬规则与多周视野、护栏与 4 路路由、情报管线、SQLite 复盘、API 并发与限流、评分器）
pytest -q

# 2. 运行 0 Token 离线评测自检（验证 14 道黄金考卷与 3 层自动评分器逻辑）
python3 -m evals.run_evals --mode mock

# 3. 运行真实大模型离线评测（需配置 DEEPSEEK_API_KEY，结果写入 evals/latest_report.json；支持 --case 定向单题回归）
python3 -m evals.run_evals --mode live
```

---

## 文档导航地图

### 核心复盘与项目进度
- **[PM 复盘与面试沉淀](docs/pm-retrospective.md)**：产品取舍、确定性/模型边界、红队审计漏洞闭环、实网调优与高频面试 Q&A
- **[项目进度与决策记录](docs/progress.md)**：Phase 0 → Phase 2 路线图与已决事项（D-01 ~ D-16）
- **[问题池与迭代清单](docs/backlog.md)**：V1.0.x → V2.4 全量需求与缺陷闭环台账
- **[协作规范（AGENTS.md）](AGENTS.md)**：防许愿式编程铁律、确定性边界与双轨评测约束

### Phase 0：调研、产品与架构设计
- **[FPL 领域规则调研](docs/00-fpl-domain-research.md)**：2026/27 规则基线（5 FT、利润对半分、DefCon +2、公开 API 数据边界）
- **[AI Agent 竞品深度调研](docs/00-competitor-research.md)**：拆解 FPL Pulse、官方 FPL Companion 与 FPL Copilot 的 Agent 架构与短板
- **[一页产品定义（v0.3）](docs/01-product-one-pager.md)**：定位、核心体验、边界与 Phase 1 成功标准
- **[总览 PRD（Master PRD Overview）](docs/01a-master-prd-overview.md)**：用户角色与场景、全站 IA 模块地图、V1.0→V2.4 演进路线图与全套文档总导航
- **[核心用户流程与状态机](docs/02-user-flow-and-state-machine.md)**：渐进式首屏、约束冲突回退与工程异常流转
- **[系统架构与关键数据对象](docs/03-architecture-and-data-model.md)**：技术选型、上下文工程、5 工具契约与护栏机制
- **[架构与 Agent 原理详解（零基础版）](docs/03-architecture-explained.md)**：面向 PM 的大白话通解与调用链实例

### Phase 1 ~ V2.4：分模块工程规格（Specs）
- **[01 · 快照拉取与 FT/卖出价底座](docs/specs/01-snapshot-and-ft-prd.md)**（`backend/models.py`、`backend/fpl_client.py`）
- **[02 · 5 个确定性工具与硬规则校验器](docs/specs/02-deterministic-tools-prd.md)**（`backend/tools.py`）
- **[03 · 原生 Agent 编排循环与护栏](docs/specs/03-agent-core-prd.md)**（`backend/agent.py`）
- **[04 · SQLite 本地账本与赛后复盘计分](docs/specs/04-storage-and-review-prd.md)**（`backend/storage.py`）
- **[05 · FastAPI 接口层与 SSE 流式编排](docs/specs/05-fastapi-and-sse-prd.md)**（`backend/main.py`）
- **[06 · 轻量单页工作台前端](docs/specs/06-frontend-workbench-prd.md)**（`frontend/index.html`）
- **[07 · 离线回放评测基线 PRD](docs/specs/07-offline-evals-prd.md)** & **[14 道考卷明细与 PM 方法论手册](docs/specs/07-eval-datasets-detail.md)**（`evals/`）
- **[08 · 双轨意图路由与轻问答 PRD](docs/specs/08-intent-router-and-qa-prd.md)**（V1.5）
- **[09 · 自动赛前情报富集 PRD](docs/specs/09-auto-news-enrichment-prd.md)** & **[通解](docs/specs/09-auto-news-enrichment-explained.md)**（V2.0）
- **[10 · 反迎合机制与 `chat_explain` 讨论轨 PRD](docs/specs/10-anti-sycophancy-and-chat-explain-prd.md)** & **[反迎合与大池评测人话通解](docs/specs/10-anti-sycophancy-and-evals-explained.md)**（V2.1～V2.4）
- **[11 · 3～5 GW 多周滚动视野与赛程拐点 PRD](docs/specs/11-multi-gw-horizon-prd.md)**（V2.2）
- **[12 · 全链路审计存证与 Evals 耗时/Token PRD](docs/specs/12-audit-trail-and-eval-metrics-prd.md)**（B-23）
- **[13 · 离线评测候选池扩容与大池排雷 PRD](docs/specs/13-eval-pool-expansion-prd.md)**（B-27）
