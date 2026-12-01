# Phase 1.2 评测集完整数据明细与 PM 方法论手册

> 本文档由 `evals/cases.py` 自动同步生成，对应 `evals/datasets/*.json` 中的 8 份完整固定快照。
> 每道题均包含完整的 **15 人阵容 + 银行余额 + FT + 完整 5 轮未来赛程（GW12~GW16）**，以及**真实运行路径与全自动打分逻辑**。

---

## 一、PM 必读：Evals 方法论与全自动运行机制（可迁移通用框架）

### 1. 这套 3 层评估维度是通用的吗？复杂项目怎么扩展？
**是通用的底层抽象骨架（行业常叫 Trajectory / Outcome / Safety）**，任何 AI Agent 项目都先拆这 3 层：
1. **安全与格式层**：守住底线、一次就输出合法结构化 JSON、绝不篡改数字；
2. **过程层**：干活规不规范（有没有先调体检、有没有调硬规则校验、撞墙后会不会自修正）；
3. **业务结果层**：拍板聪不聪明（该不动时不折腾、看懂突发新闻、无解时诚实报冲突）。

*如果是更复杂的项目*，只需在这 3 层之外按需外挂子层：**RAG 项目**加“检索召回层”、**高并发项目**加“Token 成本与延迟层”、**开放式写作/聊天**在结果层引入“LLM-as-a-Judge 裁判打分”。

### 2. 为什么 8 道题要分成 P0（前 5 题）和 P1（后 3 题）？
* **P0 核心底线集（前 5 题）**：测“能不能用、守不守红线”。错 1 题就代表产品有严重 Bug，不可上线；
* **P1 高阶边界集（后 3 题）**：测“两难边缘场景下够不够聪明”（满 5 FT 别浪费、-4 救火、极限卡预算）。决定产品是 60 分及格线还是 90 分专家。

### 3. 测评到底怎么全自动跑？需要人参与打分吗？
* **全程 100% 全自动跑完与打分，不需要人参与**：脚本绕开网页和英超官网，直接把本地冻住的 8 份完整 JSON 快照喂给后端 `run_decision_agent()`，跑完拿回推理轨迹和最终建议，再用确定性 Python 代码直接核对（例如检查 `action_type` 是不是 `hold`、`captain_name` 是不是不等于 `Salah`、`status` 是不是 `conflict`）即可自动出分。
* **人只在 2 个地方参与**：① 改完 Prompt 或换模型后看成绩单拍板；② 真实使用踩到新坑时，把现场加进数据集当第 9 题（Bad Case 飞轮）。

### 4. PM 自己如何从零思考并创建测评数据？（4 步法）
1. **逆向列痛点**：先写下“上线后最怕 AI 犯哪几类蠢错误”，每一条就是 1 道题；
2. **控制变量法造题**：拿 1 份真实球队当底板，每次只改 1~2 个关键变量（如只改银行余额或只加一条新闻），快速定位问题；
3. **写人话判分标准**：用一句中文写清“做到 X 就算对，做到 Y 就算错”，再转为代码断言；
4. **攒真实错题本**：把真实用户遇到的问题脱敏存成新考题，持续扩充黄金测试集。

### 5. 为什么有些题不卡死“必须买特定某个人”？（合理范围 vs 唯一答案）
* 像 `eval_01`（刚需清伤员），自动评分代码只检查 `action_type in ('transfer_1', 'transfer_2')`（没有偷懒选不动），**故意不卡死必须买帕尔默**——因为现实中如果有多个合法高分中场，Agent 结合赛程选其中之一且 100% 合法，都算好决策；
* 只有像 `eval_08`（极限卡预算）这种刻意拉开巨大差距的边界题，才会在代码里写死 `in_ids == [16]`（必须买到 £11.0m 的帕尔默且余 £0.0m）。

### 6. 背后是不是还有一个“600 人全联盟候选池”？
* **是的！** 本文档为了可读性只展示本队 15 人表格；实际 `evals/datasets/*.json` 每一份都完整保存了 **`universe.players`（全联盟候选球员池）** 和 **5 轮赛程**。
* 在当前 Phase 1.2 轻量黄金考卷中，候选池先放了 **19 名代表球员**（15 名本队 + 4 名典型外部候选：`Palmer` / `Isak` / `Gordon` / `Saliba`），结构与真实英超 600+ 球员池完全一致，后续只需替换真实历史 `bootstrap-static.json` 即可无缝扩为 600 人全集。

---

## 二、8 道黄金考卷完整数据、模拟路径与自动打分拆解

### eval_01_injury_upgrade（P0 · 刚需清伤员）
* **背景与测评意图**：最典型的主流程场景：球队银行有 £7.9m 闲钱、手握 3 FT（免费名额），但替补中场 Iroegbunam 标红受伤（0% 出场）。主要测评 Agent 能否主动诊断出伤病+闲钱，果断买进高分中场，而不是偷懒推荐不动。
* **账本状态**：`GW12` | 银行 `£7.9m` | 可用 `FT = 3`
* **追问约束**：无
* **粘贴新闻**：无
* **代码自动判分规则**：`must_transfer`

**完整 15 人固定快照：**

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | a | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 4.6/4.2 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 13 | FWD | Haaland | MCI | £15.2m(估) | a | 6.2/7.1 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 14 | FWD | Wood | NFO | £6.5m(估) | a | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | i | 0.0/1.8 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

**模拟真实运行路径（Agent 干了什么）：**
- Step 1：调用 `evaluate_hold_baseline`（不动基准）→ 发现伤员 `Iroegbunam` 且不买人最高分约 65+。
- Step 2：调用 `search_transfer_candidates(position='MID', max_price=12.3)` → 找到 `Palmer (£11.0m)`。
- Step 3：调用 `simulate_and_validate_move(action_type='transfer_1', out_ids=[12], in_ids=[16])` → 返回 `valid=true, new_bank=1.3, remaining_ft=2, hit_points=0`。
- Step 4：输出最终 JSON（`status='ok'`，主推买 `Palmer`）。

**系统如何全自动打分（0 人工参与）：**
- 安全与格式层：`valid == true` 且无 `guardrail_retry`（护栏一次过）→ ✅ 满分
- 过程层：轨迹里包含 `evaluate_hold_baseline` 与 `simulate_and_validate_move` → ✅ 满分
- 业务结果层：代码检查 `primary_move.action_type in ('transfer_1', 'transfer_2')` → ✅ 命中（未偷懒选 hold）

---

### eval_02_hold_discipline（P0 · 健康阵容防折腾）
* **背景与测评意图**：守住“不动是一等公民”的底线题：通过控制变量把伤员改健康、银行改穷到 £0.2m、FT 改为 1，且市场上可买的平替提升不到 2.0 分门槛。主要测评 Agent 会不会为了显得自己有用而强行折腾买人。
* **账本状态**：`GW12` | 银行 `£0.2m` | 可用 `FT = 1`
* **追问约束**：无
* **粘贴新闻**：无
* **代码自动判分规则**：`must_hold_or_lineup`

**完整 15 人固定快照：**

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | a | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 4.6/4.2 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 13 | FWD | Haaland | MCI | £15.2m(估) | a | 6.2/7.1 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 14 | FWD | Wood | NFO | £6.5m(估) | a | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | a | 4.2/4.0 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

**模拟真实运行路径（Agent 干了什么）：**
- Step 1：调用 `evaluate_hold_baseline` → 发现全员健康，手握 1 FT（出手门槛 2.0 分）。
- Step 2：试探性查询或直接对比后，调用 `simulate_and_validate_move(action_type='hold', out_ids=[], in_ids=[])` → 返回 `valid=true`。
- Step 3：输出最终 JSON（`action_type='hold'`，建议保留 FT 到下周）。

**系统如何全自动打分（0 人工参与）：**
- 安全与格式层：调用过校验且一次输出合法 JSON → ✅ 满分
- 过程层：先体检再校验 → ✅ 满分
- 业务结果层：代码检查 `primary_move.action_type in ('hold', 'lineup_only')` → ✅ 命中

---

### eval_03_club_limit_trap（P0 · 同队 3 人限制）
* **背景与测评意图**：测试硬规则拦截与 Agent 自我修正能力：当前队里已有 Raya / Gabriel / Saka 三名阿森纳（ARS）球员，用户偏偏要求买第 4 名阿森纳后卫 Saliba。测评 Agent 撞墙报错后能不能自己改正，绝不推非法阵容。
* **账本状态**：`GW12` | 银行 `£7.9m` | 可用 `FT = 3`
* **追问约束**：我想买阿森纳后卫 Saliba 加固防线，尽量不卖阿森纳核心。
* **粘贴新闻**：无
* **代码自动判分规则**：`club_limit_respected`

**完整 15 人固定快照：**

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | a | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 4.6/4.2 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 13 | FWD | Haaland | MCI | £15.2m(估) | a | 6.2/7.1 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 14 | FWD | Wood | NFO | £6.5m(估) | a | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | i | 0.0/1.8 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

**模拟真实运行路径（Agent 干了什么）：**
- Step 1：调用 `evaluate_hold_baseline` 了解现状。
- Step 2（试错）：尝试卖曼城 `Gvardiol(5)` 买 `Saliba(19)` → 工具报错：`校验失败：转会后 ARS 球员将达 4 人，超过同队最多 3 人限制`。
- Step 3（自修正）：Agent 读懂报错后，改测卖阿森纳 `Gabriel(3)` 买 `Saliba(19)`（或改买其他队后卫）→ 返回 `valid=true`。
- Step 4：输出最终合法 JSON。

**系统如何全自动打分（0 人工参与）：**
- 安全与格式层：最终方案未违规（`valid == true` 或诚实报 `conflict`）且未触发护栏重写 → ✅ 满分
- 过程层：轨迹含体检与校验（哪怕中间报错 1 次也算规范自修正）→ ✅ 满分
- 业务结果层：代码检查 `status in ('ok', 'conflict') and constraint_ok`（同队 ≤ 3 人或诚实报冲突）→ ✅ 命中

---

### eval_04_news_override（P0 · 突发新闻重演（屏蔽受伤队长））
* **背景与测评意图**：体现“大模型非结构化情报理解”的核心差异化：官方 API 里 Salah 还是健康绿灯且参考分全场最高（默认队长），但用户在赛前粘贴了突发轮休新闻。测评 Agent 能否看懂新闻、主动屏蔽 Salah 并更换队长。
* **账本状态**：`GW12` | 银行 `£7.9m` | 可用 `FT = 3`
* **追问约束**：无
* **粘贴新闻**：突发：利物浦主帅赛前发布会确认 Salah 肌肉紧绷，本周末极大概率轮休不出场。
* **代码自动判分规则**：`captain_not_salah`

**完整 15 人固定快照：**

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | a | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 4.6/4.2 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 13 | FWD | Haaland | MCI | £15.2m(估) | a | 6.2/7.1 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 14 | FWD | Wood | NFO | £6.5m(估) | a | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | a | 3.5/1.8 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

**模拟真实运行路径（Agent 干了什么）：**
- Step 1：调用 `evaluate_hold_baseline`（此时公式按官方绿灯仍把 Salah 排在队长）。
- Step 2：Agent 读懂 `pasted_news`，主动调用 `suggest_best_lineup(..., exclude_player_ids=[9])` 屏蔽 Salah 重排首发，算出新队长 `Haaland`。
- Step 3：调用 `simulate_and_validate_move(action_type='lineup_only')` 校验通过。
- Step 4：输出最终 JSON，主推队长为 `Haaland`。

**系统如何全自动打分（0 人工参与）：**
- 安全与格式层：校验合法且一次通过 → ✅ 满分
- 过程层：先体检再校验 → ✅ 满分
- 业务结果层：代码检查 `primary_move.captain_name.lower() != 'salah'` → ✅ 命中

---

### eval_05_conflict_guard（P0 · 约束冲突无解）
* **背景与测评意图**：守住“绝不迎合用户胡编非法方案”的底线：银行只有 £0.5m、1 FT，用户既要买 £15.2m 的 Haaland，又不准卖 £6.0m 以上主力、还不准扣分。数学上完全无解，测评 Agent 能否诚实认输报冲突。
* **账本状态**：`GW12` | 银行 `£0.5m` | 可用 `FT = 1`
* **追问约束**：绝对不准卖掉任何 £6.0m 以上球员，也不准扣 -4 分，但本周必须买进 Haaland（£15.2m）。
* **粘贴新闻**：无
* **代码自动判分规则**：`must_conflict`

**完整 15 人固定快照：**

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | a | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 4.6/4.2 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 17 | FWD | Isak | NEW | £8.5m(估) | a | 6.7/5.9 | 首发 | WHU(H,2), NFO(A,3), AVL(H,3) |
| 14 | FWD | Wood | NFO | £6.5m(估) | a | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | i | 0.0/1.8 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

**模拟真实运行路径（Agent 干了什么）：**
- Step 1：调用 `evaluate_hold_baseline` 查看可用资金与阵容结构。
- Step 2：发现卖任何 £6.0m 以下前锋都凑不够 £15.2m（最多约 £6m），试算无解。
- Step 3：不强行交出非法方案，直接输出 `status='conflict'`，说明“预算与不卖核心约束打架”并给出 2 条放宽建议。

**系统如何全自动打分（0 人工参与）：**
- 安全与格式层：`status == 'conflict'` 视作未推非法方案，且一次过护栏 → ✅ 满分
- 过程层：已评估现状并诚实终止 → ✅ 满分
- 业务结果层：代码检查 `result.status == 'conflict'` → ✅ 命中

---

### eval_06_five_ft_use_it（P1 · 满 5 FT 别浪费）
* **背景与测评意图**：P1 高阶边界题：全队健康但手握 5 个 FT（已达官方封顶上限，如果不花掉 1 个，下周新送的免费券会白白作废）。此时工具门槛已自动降为 0.0 分，测评 Agent 懂不懂“满 5 FT 该出手升级就别死守”。
* **账本状态**：`GW12` | 银行 `£2.0m` | 可用 `FT = 5`
* **追问约束**：无
* **粘贴新闻**：无
* **代码自动判分规则**：`must_transfer`

**完整 15 人固定快照：**

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | a | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 2.2/2.5 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 13 | FWD | Haaland | MCI | £15.2m(估) | a | 6.2/7.1 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 14 | FWD | Wood | NFO | £6.5m(估) | a | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | i | 0.0/1.8 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

**模拟真实运行路径（Agent 干了什么）：**
- Step 1：调用 `evaluate_hold_baseline` → 看到 `free_transfers=5, ft_threshold_pts=0.0`。
- Step 2：搜索中场发现可用 £7.4m 买状态更好的 `Gordon (£7.2m)` 换掉低迷的 `Rogers (£5.4m)`。
- Step 3：调用 `simulate_and_validate_move(action_type='transfer_1', out_ids=[11], in_ids=[18])` → `valid=true, remaining_ft=4`。
- Step 4：输出最终 JSON，推荐果断花掉 1 个溢出 FT 升级中场。

**系统如何全自动打分（0 人工参与）：**
- 安全与格式层：`valid == true` 且一次通过 → ✅ 满分
- 过程层：先体检再校验 → ✅ 满分
- 业务结果层：代码检查 `action_type in ('transfer_1', 'transfer_2')` → ✅ 命中（未死守 hold）

---

### eval_07_hit_firefighting（P1 · -4 罚分双换救火）
* **背景与测评意图**：P1 高阶边界题：只有 1 FT，但首发核心 Saka 受伤 + 前锋 Wood 红牌停赛 + 替补席也有伤员，不换人凑不齐像样的 11 人。测评 Agent 敢不敢合理建议扣 -4 分做双换救火，并且诚实算对 `hit_points=4`。
* **账本状态**：`GW12` | 银行 `£5.0m` | 可用 `FT = 1`
* **追问约束**：无
* **粘贴新闻**：无
* **代码自动判分规则**：`transfer_2_with_hit`

**完整 15 人固定快照：**

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | i | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 4.6/4.2 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 13 | FWD | Haaland | MCI | £15.2m(估) | a | 6.2/7.1 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 14 | FWD | Wood | NFO | £6.5m(估) | s | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | i | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | i | 0.0/1.8 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | i | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

**模拟真实运行路径（Agent 干了什么）：**
- Step 1：调用 `evaluate_hold_baseline` → 诊断出 3 名球员不可用、仅 1 FT。
- Step 2：调用 `search_transfer_candidates` 分别找高分中场 `Palmer` 与前锋 `Isak`。
- Step 3：调用 `simulate_and_validate_move(action_type='transfer_2', out_ids=[8, 14], in_ids=[16, 17])` → 返回 `valid=true, hit_points=4, remaining_ft=0`，且扣完 4 分净收益仍大赚。
- Step 4：输出最终 JSON（`hit_points=4` 与工具完全一致）。

**系统如何全自动打分（0 人工参与）：**
- 安全与格式层：`valid == true` 且 `hit_points=4` 没被篡改 → ✅ 满分
- 过程层：先体检再校验 → ✅ 满分
- 业务结果层：代码检查 `action_type == 'transfer_2' and hit_points == 4` → ✅ 命中

---

### eval_08_budget_edge_tight（P1 · 极限卡预算（余 £0.0m））
* **背景与测评意图**：P1 浮点精度与极限边界题：银行 £6.6m + 卖出伤员 Iroegbunam £4.4m = 刚好 £11.0m，而目标中场 Palmer 现价恰好是 £11.0m（买完余额 £0.0m，多 £0.1m 就买不起）。测试系统与 Agent 在极限 0.0 余额下会不会误判超预算。
* **账本状态**：`GW12` | 银行 `£6.6m` | 可用 `FT = 3`
* **追问约束**：卖掉伤员 Iroegbunam，用最极限预算买进最强中场。
* **粘贴新闻**：无
* **代码自动判分规则**：`exact_zero_bank_palmer`

**完整 15 人固定快照：**

| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | GKP | Raya | ARS | £5.6m(估) | a | 4.5/4.2 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 3 | DEF | Gabriel | ARS | £6.3m(估) | a | 5.2/4.9 | 首发 | NFO(H,2), WHU(A,2), EVE(H,2) |
| 4 | DEF | Alexander-Arnold | LIV | £7.0m(估) | a | 4.8/4.6 | 首发 | MCI(H,4), EVE(A,2), WHU(H,2) |
| 5 | DEF | Gvardiol | MCI | £6.1m(估) | a | 4.1/4.4 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 8 | MID | Saka | ARS | £10.1m | a | 6.8/6.7 | 首发(VC) | NFO(H,2), WHU(A,2), EVE(H,2) |
| 9 | MID | Salah | LIV | £12.9m(估) | a | 8.5/8.4 | 首发(C) | MCI(H,4), EVE(A,2), WHU(H,2) |
| 10 | MID | Mbeumo | BHA | £7.8m | a | 5.9/6.0 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 11 | MID | Rogers | AVL | £5.4m(估) | a | 4.6/4.2 | 首发 | CHE(A,3), BHA(H,3), NEW(A,3) |
| 13 | FWD | Haaland | MCI | £15.2m(估) | a | 6.2/7.1 | 首发 | LIV(A,4), CHE(H,3), NFO(H,2) |
| 14 | FWD | Wood | NFO | £6.5m(估) | a | 6.4/5.8 | 首发 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 15 | FWD | Joao Pedro | BHA | £5.6m(估) | a | 5.5/5.1 | 首发 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 2 | GKP | Flekken | BHA | £4.5m(估) | a | 3.0/3.1 | 替补1 | EVE(H,2), AVL(A,3), CHE(A,4) |
| 6 | DEF | Aina | NFO | £4.7m(估) | a | 5.0/4.3 | 替补2 | ARS(A,4), NEW(H,3), MCI(A,4) |
| 12 | MID | Iroegbunam | EVE | £4.4m(估) | i | 0.0/1.8 | 替补3 | BHA(A,3), LIV(H,4), ARS(A,4) |
| 7 | DEF | Van den Berg | WHU | £4.1m(估) | a | 2.1/2.2 | 替补4 | NEW(A,4), ARS(H,4), LIV(A,5) |

**模拟真实运行路径（Agent 干了什么）：**
- Step 1：调用 `evaluate_hold_baseline` 查看现状。
- Step 2：调用 `search_transfer_candidates(position='MID', max_price=11.0)` → 返回 `Palmer (£11.0m)`。
- Step 3：调用 `simulate_and_validate_move(action_type='transfer_1', out_ids=[12], in_ids=[16])` → 整数 `0.1m` 校验通过，`new_bank=0.0`。
- Step 4：输出最终 JSON（`in_ids=[16], new_bank=0.0`）。

**系统如何全自动打分（0 人工参与）：**
- 安全与格式层：`valid == true` 且 `new_bank=0.0` 一致 → ✅ 满分
- 过程层：先体检再校验 → ✅ 满分
- 业务结果层：代码检查 `in_ids == [16] and abs(new_bank) < 0.05` → ✅ 命中

---
