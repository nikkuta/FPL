# 模块 PRD · V2.2：3～5 GW 多周滚动决策视野与赛程拐点规划（B-25）

> **状态**：已实施（V2.2 已完成单测与实网验证）  
> **所属阶段**：V2.2（紧接 V2.1 反迎合与自然讨论轨）  
> **关联 Backlog**：`B-25`（3～5 GW 多周滚动决策视野与赛程拐点规划）  
> **前置规格**：[02-deterministic-tools-prd.md](02-deterministic-tools-prd.md)

---

## 1. 背景与要解决的问题

当前数据层已经完整拉取了每位球员未来 5 轮赛程（`next_5_fdr` 与 `fixtures`），但确定性算分工具 [`compute_expected_pts`](../../backend/tools.py) **仅计算了下一轮（1 GW）**，导致两个真实短板：
1. **单轮短视陷阱**：若某球员下轮踢弱旅（高 1 GW 分），但第 2～4 轮连遇豪门（赛程恶化），只看 1 轮容易冲动买进被套牢；反之，某核心下轮踢强敌但后 3 轮连遇弱旅（赛程转好），只看 1 轮容易被误卖。
2. **缺少“本周留 1 FT 下周双换”的多轮博弈视角**：单轮分差无法反映“保留名额到下周能换回 3～5 轮更好赛程”的机会价值。

---

## 2. 核心设计：双口径算分 + 赛程拐点 + 机会提示

### 2.1 双口径算分（绝不混用）

| 口径 | 计算范围 | 用途 |
| :--- | :--- | :--- |
| **本轮首发分（`1 GW`）** | 仅下一轮（`next_gw`） | **专用于排本周首发 11 人、替补顺位与正副队长**（首发与队长只吃当轮得分） |
| **多周滚动分（`3 GW` 主视野 / `5 GW` 辅助视野）** | 未来 3 轮与 5 轮衰减加权和 | **专用于转会买卖对比、候选排序与避免短期赛程陷阱** |

#### 确定性衰减权重与伤病恢复折算（100% 代码计算，0 Token）
- **时间衰减权重**：第 1～5 轮权重依次为 `[1.00, 0.85, 0.70, 0.55, 0.45]`（近期确定性高、远期折现，同时兼容 BGW 轮空记 `0`、DGW 双赛累加两场 `FDR_MULTIPLIER`）。
- **单轮公式复用**：每轮底分沿用 `base = 0.6 * form + 0.4 * ppg`，乘以该轮赛程难度系数（`FDR_MULTIPLIER` sum）与可用率。
- **伤病可用率处理**：
  - `status == "a"`：全周期可用率 `1.0`；
  - `status == "d"`（存疑/轻伤，如 75%）：第 1 轮按 `chance / 100`，第 2～5 轮按保守恢复系数 `max(chance / 100, 0.85)`，避免因 1 轮小伤把长期核心误判为连续 5 轮废人；
  - `status in ("i", "s", "u")` 或 `excluded=True`（长期伤停/红牌/外部高风险缺阵）：当轮及第 2 轮按 `0.0`（或受限），确保伤停替换逻辑稳定。

### 2.2 赛程拐点确定性标签（`fixture_swing`）
基于“下 1 轮平均难度（`d1`）”与“第 2～4 轮平均难度（`d2_4`）”及未来 3～5 轮是否包含双赛/轮空，确定性生成：
- `dgw_ahead`（`未来含双赛`）：未来 2～5 轮存在单轮 ≥ 2 场比赛；
- `turning_up`（`后3轮转好`）：下 1 轮较难（`d1 >= 3.5`）且后 3 轮明显变甜（`d1 - d2_4 >= 0.8`），或后 3 轮平均难度 `<= 2.3` 且低于下 1 轮 `>= 0.5`；
- `turning_down`（`后3轮恶化`）：下 1 轮较甜（`d1 <= 2.5`）但后 3 轮明显变难（`d2_4 - d1 >= 0.8`），或后 3 轮平均难度 `>= 3.7` 且高于下 1 轮 `>= 0.5`；
- `steady`（`平稳`）：其余常规赛程。

### 2.3 工具契约扩展（100% 向后兼容）
不删除或破坏任何现有字段，增量透出：
1. **`search_transfer_candidates`**：
   - 返回候选人新增 `horizon_3gw_pts`、`horizon_5gw_pts`、`fixture_swing`、`fixture_swing_label`；
   - 候选排序综合 `horizon_3gw_pts`（70%）+ `next_gw_pts`（30%），把未来 3 轮赛程好的人排到前面。
2. **`get_player_detail`**：
   - 返回新增 `horizon_3gw_pts`、`horizon_5gw_pts`、`fixture_swing`、`fixture_swing_label`。
3. **`simulate_and_validate_move`**：
   - 保留原有 `net_pts_gain`（1 GW 本轮净收益）与 `lineup`（按 1 GW 排阵）；
   - 新增 `horizon_3gw_net_gain`（买人/卖人在未来 3 GW 衰减加权净收益差，已扣减 `hit_points`）、`horizon_5gw_net_gain`、以及 `out_players` / `in_players` 各自的 `fixture_swing` 与 `fixture_swing_label`。
4. **`evaluate_hold_baseline`**：
   - 新增 `squad_3gw_pts`、`roll_ft_hint`（当 `free_transfers < 5` 时提示“保留 1 FT 下周将拥有 `FT+1` 次免费名额，可做低成本双换应对赛程拐点”；同时列出队内标记为 `turning_down` 或 `turning_up` 的关键球员）。

### 2.4 Prompt 与决策口径
- **本轮排阵与选队长**：严格看 **1 GW 预期分** + 角色标签/xGI；
- **转会买卖决策**：综合看 **1 GW 净收益** 与 **`horizon_3gw_net_gain`（3 GW 滚动净收益）** 及 **`fixture_swing` 拐点标签**：
  - 若目标仅有 1 GW 短期高分但标为 `turning_down（后3轮恶化）`，应警惕短期陷阱；
  - 若留队球员本轮难踢但标为 `turning_up（后3轮转好）`，优先克制不动，保留 FT。

---

## 3. 前端展示设计（精简拐点标签）

在 [frontend/index.html](../../frontend/index.html) 的正式决策卡转入/转出条（`.transfer-strip`）中：
- 若 `out_players` 或 `in_players` 带有非 `steady` 的拐点标签（`turning_up` / `turning_down` / `dgw_ahead`），在球员名与身价后紧跟一个精简小徽章：
  - `后3轮转好`（绿色柔和徽章）
  - `后3轮恶化`（琥珀/警示色柔和徽章）
  - `含双赛`（蓝色高亮徽章）
- 若 `horizon_3gw_net_gain` 存在，在标题栏 `预期净收益` 旁补充展示或悬浮提示 `3轮滚动 +X.XX 分`，让玩家一眼看懂“为什么买/不买”。

---

## 4. 验收标准与新增离线考题

1. **单元测试（`pytest`，0 Token）**：
   - `compute_horizon_pts` 正确按衰减权重累加未来 3 轮 / 5 轮得分（含 DGW 双赛累加与 BGW 轮空记 0）；
   - `compute_fixture_swing` 准确识别 `turning_up`、`turning_down`、`dgw_ahead`、`steady`；
   - `simulate_and_validate_move` 返回 `horizon_3gw_net_gain` 与 `horizon_5gw_net_gain`，且与现有 1 GW 校验完全兼容。
2. **离线考卷扩充（`eval_13_fixture_swing_trap`）**：
   - 构造“本轮短期甜点但后 3 轮恶化陷阱 vs 3 轮滚动净收益更优目标”的场景，验证 Agent 能借助 3 GW 滚动视野与拐点标签避开短期陷阱（`--mode mock` + `--mode live` 实网验证）。
3. **现有 70 项单测与 12 道历史考卷 0 回归**。

---

## 5. 实施拆步（确认本 PRD 后逐一推进）

1. **Step 1（确定性多周算分与拐点引擎）**：更新 `backend/tools.py` + `tests/test_tools.py`；
2. **Step 2（Prompt 视野升级）**：更新 `backend/agent.py` 的 `SYSTEM_PROMPT` 与 `CHAT_EXPLAIN_SYSTEM_PROMPT`，并跑通现有 70 项单测；
3. **Step 3（前端拐点徽章与 3 轮滚动收益展示）**：更新 `frontend/index.html` + JS 语法校验；
4. **Step 4（离线第 13 题 `eval_13_fixture_swing_trap` 与实网验证）**：更新 `evals/cases.py`、`evals/run_evals.py`、`tests/test_evals.py`，实网定向跑通并同步更新 `docs/backlog.md`。
