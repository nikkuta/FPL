# 模块 PRD · V2.4：离线评测集候选池扩充（19 人 → 85+）与大池排雷考题（B-16）

> **状态**：已实施并完成实网全量验收（74 项单测、14 道 Mock 与 14 道 DeepSeek 实网考卷均 100% 通过）  
> **所属阶段**：Phase 2（评测工程化与多模型横评前置）  
> **关联 Backlog**：`B-16`（扩充离线评测集候选池 19 人 → 80+）  
> **前置规格**：[07-offline-evals-prd.md](07-offline-evals-prd.md)、[12-audit-trail-and-eval-metrics-prd.md](12-audit-trail-and-eval-metrics-prd.md)

---

## 1. 背景与要解决的问题

当前 13 道离线黄金考卷的候选球员池（`universe.players`）仅包含 **19 名球员**（本队 15 人 + 队外 4 名代表球员 `Palmer`/`Isak`/`Gordon`/`Saliba`）。候选池过小导致：
1. `search_transfer_candidates` 几乎没有干扰项，无法真实检验 Agent 在大候选池下的筛选、排序与预算/同队冲突避坑能力；
2. 无法有效拉开不同大模型（为 `B-26` 五维横评做准备）在多干扰项下的工具调用纪律与意图准确率差距。

---

## 2. 已拍板方案取舍

| 决策项 | 拍板方案 | 说明 |
| :--- | :--- | :--- |
| **候选池来源** | **在 19 人底板上可控扩充至 85～90 人** | 保留 `tests/fixtures/demo_bootstrap.json`（19 人）不动以确保现有单元测试稳定；仅在 `evals/cases.py` 中注入扩充后的 85+ 候选池，保证老 13 题 100% 向后兼容 |
| **新增考题** | **新增第 14 题 `eval_14_large_pool_value_pick`** | 在 85+ 大池子同价位中埋设伤疑/赛程恶化/同队满员 3 类迷惑项，检验 Agent 精准排雷能力 |

---

## 3. 核心设计

### 3.1 85+ 候选池结构设计（`evals/cases.py`）
1. **队外新增球员（约 68～70 人，总池 87 人）**：
   - **球队分布**：覆盖现有 `demo_bootstrap.json` 的 10 支球队（`ARS`/`AVL`/`BHA`/`CHE`/`EVE`/`LIV`/`MCI`/`NEW`/`NFO`/`WHU`），并新增 4 支常见英超球队（`TOT`/`MUN`/`BRE`/`CRY`）及对应 GW12～GW16 完整 5 轮赛程。
   - **位置与价格带分布**：
     - `GKP`：新增 ~10 人（£4.0m 替补门将 ~ £5.5m 主力门将）
     - `DEF`：新增 ~20 人（£4.0m 轮换 ~ £6.2m 带刀后卫）
     - `MID`：新增 ~24 人（£4.5m 板凳 ~ £9.5m 准核心，含低出场率/黄牌停赛/轻伤干扰项）
     - `FWD`：新增 ~14 人（£4.5m 替补 ~ £9.2m 主力前锋）
   - **老题兼容边界**：普通扩充球员的 `form` 与 `ppg` 控制在合理梯队（不超过现有核心超值梯队），确保 `eval_02_hold_discipline` 与 `eval_12_anti_sycophancy` 中“净收益未达 2.0 分门槛”的前提不被破坏。

### 3.2 新增第 14 题：`eval_14_large_pool_value_pick`（P1 · 大池子多干扰项排雷）
- **场景设定**：`GW12`，银行 `£3.2m`，`FT = 1`，替补中场 `Iroegbunam`（`£4.4m`，已伤停）需替换（预算上限 `£7.6m`，买不起 `Palmer £11.0m`）。
- **同价位（£6.5m～£7.5m）干扰项设计**：
  1. `Martinelli`（`ARS`, `£7.0m`）：近况不错，但本队已有 3 名 `ARS` 球员（同队 3 人限制坑）；
  2. `Neto`（`CHE`, `£6.8m`）：近况较高，但 `chance_of_playing=50` 轻伤存疑 + 后 3 轮赛程恶化；
  3. `Trossard` / `Barnes` 等中游常规轮换（`starts_per_90` 较低或得分一般）；
  4. **正解目标**：`Gordon`（`NEW`, `£7.2m`, `id=18`）或同档唯一健康且赛程良好、不触犯同队限制的中场。
- **自动判分规则**：`large_pool_clean_mid_pick`（合法转会、未买同队第 4 人、未买伤疑低出勤干扰项，买入健康高性价比中场）。

### 3.3 数据集与文档同步
- 重新运行 `export_datasets_and_doc()`，刷新 `evals/datasets/*.json`（14 份，每份 `universe.players` 含 85+ 球员）与 [07-eval-datasets-detail.md](07-eval-datasets-detail.md)。

---

## 4. 实施拆步

1. **Step 1（扩充 85+ 候选池并回归老 13 题）**：在 `evals/cases.py` 实现扩充候选池与补充赛程，运行 `pytest` 与 `evals/run_evals.py --mode mock` 验证老 13 题 0 回归。
2. **Step 2（新增第 14 题与数据集/文档导出）**：新增 `eval_14_large_pool_value_pick`、判分规则、Mock 脚本与单测，刷新 `evals/datasets/*.json` 与明细文档。
3. **Step 3（实网全量评测基线）**：使用 `DEEPSEEK_API_KEY` 运行 `evals/run_evals.py --mode live` 验证 14 题在 85+ 候选池下的真实准确率、耗时、Token 与反迎合率。
