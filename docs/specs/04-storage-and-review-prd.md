# 模块 PRD · Task 4：SQLite 本地账本与赛后复盘计分

> **状态**：已确认（进入 Task 4 实现）  
> **所属阶段**：Phase 1.1（第一条最小垂直闭环 · 第 4 步）  
> **关联基线**：[01-product-one-pager.md](../01-product-one-pager.md)、[02-user-flow-and-state-machine.md](../02-user-flow-and-state-machine.md)、[03-architecture-and-data-model.md](../03-architecture-and-data-model.md)  
> **实现边界**：100% 确定性程序，零大模型调用（0 Token）。

---

## 1. 业务目标与范围

### 1.1 解决什么问题
1. **留住人工校准**：用户在前端手动校准过的“初始老将卖出价”和“可用 FT（免费转会名额）”，刷新页面或下一次重算时不能丢失。
2. **闭环决策留痕（HITL 人工确认）**：把每一次 Agent 推演的完整推理轨迹（`reasoning_trace`）、主推方案与用户最终是否采纳记录下来，既支持页面查看历史，也为后续离线评测（Evals）积累真实数据。
3. **赛后真实计分复盘（Online Outcome）**：支持**按需自动复盘**（下次打开该 `Team ID` 发现上轮已完赛即自动补算，全程 0 Token）+ 手动触发刷新，对比“采纳方案得分” vs “如果本周原封不动（Hold Baseline）得分”。

### 1.2 本步做什么 vs 不做什么
* **做什么（In-Scope）**：
  * 初始化本地单文件 SQLite 数据库（默认路径 `data/onemove.db`）；
  * 实现 3 张核心表的数据读写：`team_calibrations`（球队校准表）、`decision_runs`（决策记录表）、`post_gw_reviews`（赛后复盘表）；
  * 实现赛后真实得分拉取（官方 `event/{gw}/live/` 接口）与确定性计分复盘逻辑（含“未完赛拦截”、按需自动复盘与自动替补/副队长顶替）。
* **不做什么（Out-of-Scope）**：
  * 不做多用户账号隔离（Phase 1 无登录体系，按 `team_id` 隔离数据）；
  * 不做 FastAPI 路由接口（属于 Task 5）；
  * 不做离线回放评测脚本（属于 Phase 1.2）。

### 1.3 一图看懂：用户动作、3 张表与赛后复盘全流程

```mermaid
flowchart LR
    U1["1. 赛前手动微调卖出价或FT"] -->|"保存校准值"| T1[("表1: team_calibrations\n球队校准表")]
    T1 -->|"下次加载自动覆盖"| S["生成准确球队快照"]
    S -->|"运行 Agent 推演"| U2["2. AI 输出主推建议"]
    U2 -->|"存下当时快照+轨迹+建议"| T2[("表2: decision_runs\n决策记录表")]
    U2 -->|"用户点击: 采纳 / 不动 / 忽略"| T2

    T2 -->|"打开球队时自动触发 或 手动点击复盘"| R{"3. 赛后复盘计分（0 Token）"}
    API["FPL 官方 live 接口\n拉取对应轮次真实得分"] --> R
    R -->|"写入盈亏结果 delta"| T3[("表3: post_gw_reviews\n赛后复盘表")]
```

```mermaid
flowchart TD
    Start["触发复盘（打开球队自动检查 或 手动点击）"] --> CheckFin{"官方对应 gw 的 finished == True ?"}
    CheckFin -->|"否（比赛未结束）"| Stop["报错或跳过：第 X 轮尚未结束，暂不可复盘"]
    CheckFin -->|"是"| Fetch["拉取官网 event/gw/live 真实球员得分"]

    Fetch --> Base["算“如果本周不动”真实得分\n（读表2当时的原11人首发+原队长\n含0分钟自动替补与副队长顶替）"]
    Fetch --> Act["算“采纳建议”真实得分\n（若选不动则等于基准分；\n若采纳操作则按新首发+新队长算分，再减实际 hit_points 罚分）"]

    Base --> Delta["算出盈亏差：delta = 实际得分 - 不动基准分"]
    Act --> Delta
    Delta --> Save["写入表3 post_gw_reviews 返回展示"]
```

---

## 2. 三张本地数据表设计（面向 PM 的数据字典）

### 2.1 `team_calibrations`（球队校准值表）
| 字段 | 中文含义 | 说明 |
| :--- | :--- | :--- |
| `team_id`（球队编号） | FPL 球队 ID（主键） | 不同球队互相独立 |
| `calibrated_ft`（校准后 FT） | 手动修改的免费转会名额（可空） | 不为空且匹配当前 `gw` 时覆盖推算值并标 `ft_is_calibrated=True` |
| `calibrated_ft_gw`（FT 校准轮次） | 该 FT 校准对应的轮次（可空） | 跨 GW 自动失效，防止上周手动 FT 污染下一轮 |
| `selling_price_overrides`（卖出价覆盖字典） | JSON：`{球员ID: 校准后卖出价}` | 覆盖 `price_is_estimated=True` 的估算价，改为 `False`（精确） |
| `updated_at`（更新时间） | ISO 时间戳 | 记录最后校准时间 |

### 2.2 `decision_runs`（单次决策与确认记录表）
| 字段 | 中文含义 | 说明 |
| :--- | :--- | :--- |
| `run_id`（运行编号） | UUID 主键 | 幂等键，重复保存同一 `run_id` 时安全更新而非报错 |
| `team_id`（球队编号） | FPL 球队 ID | 方便按球队查询历史记录 |
| `gw`（目标轮次） | 决策面向的轮次 | 如 `12` |
| `snapshot_json`（当时快照） | 决策当下的 `TeamSnapshot`（15人档案） | 赛后复盘时用来还原“当时如果不动是谁首发、谁当队长” |
| `user_constraints`（追问约束） | 用户输入的限制文本 | 默认空字符串 |
| `pasted_news`（粘贴新闻） | 用户粘贴的赛前新闻文本 | 默认空字符串 |
| `recommendation_json`（建议结果） | 结构化 `AgentOutputPayload`（主推+备选+诊断） | 含动作、转入转出、正副队长 |
| `validated_move_json`（校验明细） | 工具 `simulate_and_validate_move` 返回的合法排阵 | 含精确 11 人首发与替补顺位 |
| `reasoning_trace_json`（推理轨迹） | 完整工具调用与思考步骤列表 | 供前端 `View Reasoning` 回看与 Evals 审计 |
| `user_action`（HITL 确认状态） | `"pending"`（待确认） / `"adopted_move"`（已采纳推荐操作） / `"adopted_hold"`（决定不动） / `"ignored"`（未采纳） | 默认 `"pending"` |
| `created_at`（创建时间） | ISO 时间戳 | — |

### 2.3 `post_gw_reviews`（赛后复盘记录表）
| 字段 | 中文含义 | 说明 |
| :--- | :--- | :--- |
| `run_id`（运行编号） | 关联 `decision_runs.run_id`（主键） | 一条决策对应一条复盘 |
| `gw`（复盘轮次） | 比赛轮次 | — |
| `actual_points`（采纳/实际得分） | 采纳推荐方案（或手动录入）扣除 `-4` 罚分后的净得分 | — |
| `hold_baseline_points`（不动对照得分） | 如果本周完全不动（原 11 人首发+原队长）的真实得分 | 反事实因果对照基准 |
| `delta`（相对不动盈亏差） | `actual_points - hold_baseline_points` | 正数代表比不动多赚，负数代表亏了 |
| `gw_average_points`（本轮全服均分，可空） | 官方 `bootstrap-static` 中 `events[].average_entry_score` | 大盘对照基准；官方缺失或旧库历史记录为 `NULL` |
| `delta_vs_average`（相对全服均分差值，可空） | `actual_points - gw_average_points` | 正数代表跑赢全服大盘；当 `gw_average_points` 为空时为 `NULL` |
| `bad_case_tag`（人工复盘标签） | 如 `"正常命中"` / `"伤病误判"` / `"队长选错"` / `"成功避坑"` | 支持用户后续补充修改 |
| `reviewed_at`（复盘时间） | ISO 时间戳 | — |

---

## 3. 赛后真实计分规则（PM 重点评审）

当用户点击“赛后复盘”时，确定性程序按以下规则算分：
1. **完赛前置检查与大盘均分提取**：检查官方 `bootstrap-static` 中对应 `gw` 的 `finished` 字段（本轮是否已全部结束）。若 `finished == False`（比赛未结束），**禁止复盘**并提示：`第 {gw} 轮比赛尚未全部结束，暂不可进行赛后复盘。` 同时顺手读取同一对象里的 `average_entry_score` 作为 `gw_average_points`（零额外请求）。
2. **拉取官方单轮实时得分**：调用 `GET /api/event/{gw}/live/` 拿到所有球员该轮的真实 `total_points`（总得分）与 `minutes`（出场分钟）。
3. **还原首发、替补与队长顶替（简化确定性计分）**：
   * 若某首发球员 `minutes == 0`（0 分钟未出场），按替补顺位（门将替补仅替门将，外场替补按 1→2→3 顺位且保持阵型合法 `≥3 后卫、≥1 前锋`）自动替补上场；
   * 若正队长 `minutes == 0`，则副队长自动顶替享受得分 `× 2`；
   * 若用户选 `adopted_move`（已采纳推荐操作），最终 `actual_points = 推荐新阵真实得分 - hit_points`（扣除该方案的 `-4` 罚分）；若用户手动传入自定义 `manual_actual_points`（官网实际得分），则优先采用手动值。
4. **双对照基准计算**：
   * **相对本周不动（因果增量）**：`delta = actual_points - hold_baseline_points`；
   * **相对全服均分（跑赢大盘）**：若 `gw_average_points` 有效，则计算 `delta_vs_average = actual_points - gw_average_points`，否则置为 `None`。

---

## 4. 异常场景与兜底处理

| 异常场景 | 处理动作 |
| :--- | :--- |
| **重复保存同一 `run_id`（运行编号）** | 采用 SQLite `INSERT OR REPLACE` / `ON CONFLICT DO UPDATE` 幂等写入，不报主键冲突。 |
| **查询不存在的 `run_id`** | 抛出明确错误：`未找到对应的决策记录（run_id={id}）。` |
| **目标轮次尚未完赛（`finished=False`）** | 中止复盘，返回清晰中文提示，不写入半成品复盘数据。 |
| **官网 `live` 接口超时或不可用** | 明确报错提示重试，不瞎编得分。 |
| **官方 `average_entry_score` 缺失或旧库无此列** | 初始化数据库时自动 `ALTER TABLE` 兼容迁移；缺失时安全存 `NULL`，前端优雅隐藏大盘对比。 |

---

## 5. 验收标准（Acceptance Criteria）

交付本模块时，需通过 `pytest tests/test_storage.py` 覆盖以下三类用例（使用临时 SQLite 文件与模拟官方 `live` 数据）：
1. **正常 Case**：
   * 保存并读取球队校准值（卖出价与 FT），且能正确应用到 `TeamSnapshot`；
   * 保存 `decision_runs`，更新 `user_action`（如从 `pending` 改为 `adopted_move`），并能按 `team_id` 列出历史记录；
   * 赛后复盘：传入已完赛的 `live` 数据与 `gw_average_points`，准确算出 `actual_points`（已扣 `hit_points`）、`hold_baseline_points`、`delta`、`gw_average_points` 与 `delta_vs_average`（含替补自动上场与副队长顶替 ×2）。
2. **边界 Case**：
   * 重复保存同一 `run_id` 幂等不报错且保留最新状态；
   * 用户选择 `adopted_hold`（决定不动）时，`actual_points == hold_baseline_points`，`delta == 0`；
   * 当 `gw_average_points` 为 `None` 或读取旧表结构迁移的 SQLite 数据库时，可正常读写不报错且 `delta_vs_average` 为 `None`；
   * 更新人工 `bad_case_tag`（复盘标签）可正常落盘。
3. **失败 Case**：
   * 轮次 `finished=False`（未完赛）调用复盘 → 明确报错拦截；
   * 查询/确认不存在的 `run_id` → 明确报错。

---

## 6. 多球队数据隔离与无登录边界（已确认）

1. **按 `team_id` 严格隔离**：`team_calibrations` 以 `team_id` 为主键、`decision_runs` 按 `(team_id, gw)` 索引查询；不同 `team_id` 的校准值、决策历史与赛后复盘互不干扰、绝不串台。
2. **无登录模式下的共享语义**：因 Phase 1 刻意不做账号与权限体系（`D-01`），同一后端实例下，不同设备或用户访问**同一个 `team_id`** 时会共享该球队的校准与历史记录；若未来开放公网多租户，只需增加轻量匿名 `session_id` 做 `(session_id, team_id)` 复合隔离即可。

---

## 7. V1.0.x 口径修订记录（B-04：仅已采纳记录入历史与复盘）

1. **同轮唯一采纳互斥**：调用 `update_user_action` 将某条记录确认为 `adopted_move` 或 `adopted_hold` 时，在同一 SQLite 事务内自动将该 `(team_id, gw)` 下其余已采纳记录降级为 `ignored`。确保同一轮次在任意时刻最多只有 **1 条** 生效的采纳决策（自然覆盖“先采纳 Run B 后反悔改采纳 Run A”的场景，避免同轮重复复盘）。
2. **历史列表严格过滤**：`/api/history/{team_id}` 与 `/api/snapshot` 的 `history` 仅返回 `user_action IN ('adopted_move', 'adopted_hold')` 且包含合法主推方案的记录，不再用未确认的 `pending` 试探对话兜底。
3. **赛后复盘严格门禁**：`list_unreviewed_runs`（自动复盘）、`compute_post_gw_review` 与 `POST /api/review` 仅允许对 `adopted_move` / `adopted_hold` 记录进行计分复盘；对未采纳记录发起手动复盘时返回 `400` 明确提示。

