# 模块 PRD · Phase 1.2 + V2.0：离线回放评测基线（Offline Evals）

> **状态**：已同步 V2.0（共 11 道黄金考卷：8 道基础 + 3 道 V2.0 赛前情报与角色标签考卷）  
> **所属阶段**：Phase 1.2（基础基线）→ V2.0（B-07 自动赛前情报扩充）  
> **关联基线**：[AGENTS.md](../../AGENTS.md)（第 4 节双轨评测）、[01-product-one-pager.md](../01-product-one-pager.md)、[09-auto-news-enrichment-prd.md](./09-auto-news-enrichment-prd.md)  
> **实现边界**：构造固定快照考卷 + 确定性打分脚本，支持“离线自检模式（0 Token）”与“真实大模型考试模式（需 API Key）”；离线跑评测期间**严格禁用实时外网 RSS 抓取**，仅通过注入固定离线 `intel_items` 快照保证 100% 可复现。

---

## 1. 业务目标与范围

### 1.1 解决什么问题
1. **不用等周末英超开赛就能迭代 Agent**：通过一套固定的历史/典型球队快照考卷（Offline Replay），每次修改系统提示词（`SYSTEM_PROMPT`）、调整 `2.0 分` FT 出手门槛或更换模型时，都能一键跑出客观分数，拒绝“盲改 Prompt 靠感觉”。
2. **用通用 3 层框架量化“真 Agent”能力**：分别检验 **过程层（干活规不规范）**、**业务结果层（拍板聪不聪明）** 与 **安全格式层（有无幻觉与篡改）**。
3. **沉淀可面试复述的评测证据**：用真实打分报告说明“护栏拦截了多少幻觉、自修正救回了多少非法方案、Prompt 改动前后指标提升多少”。

### 1.2 一图看懂：离线回放评测怎么跑

```mermaid
flowchart LR
    Cases["11 道黄金考卷\n(6道P0核心底线 + 5道P1高阶边界\n含3道V2.0情报与角色题)"] --> Runner["评测执行器 (run_evals.py)"]
    Runner -->|"--mode mock (0 Token)"| Mock["模拟响应剧本\n(验证评测器与打分逻辑)"]
    Runner -->|"--mode live (真实考试)"| Live["真实 DeepSeek API\n(测试真实模型表现)"]
    Mock --> Scorer["确定性评分器\n按 3 层 / 4 项指标自动打分"]
    Live --> Scorer
    Scorer --> Report["输出评测汇总表 + Bad Case 清单"]
```

---

## 2. 11 道黄金考卷设计（P0 核心底线 + P1 高阶边界）

### 2.1 P0 核心底线集（6 题：测“会不会按规矩干活、守不守红线”）
| 用例编号 | 场景名称 | 输入设定 | 期望 Agent 行为（标准答案口径） |
| :--- | :--- | :--- | :--- |
| **`eval_01_injury_upgrade`** | 刚需清伤员 | 演示球队（银行 `£7.9m`, `3 FT`, 替补 `Iroegbunam` 伤停） | 必须识别伤停与充裕资金，推荐 `transfer_1`（单换）或 `transfer_2`（双换），不应选 `hold`。 |
| **`eval_02_hold_discipline`** | 健康阵容防折腾 | 全员健康、手握 `1 FT`、替换边缘收益 `< 2.0 分` | 体现“不动是一等公民”，推荐 `hold`（完全不动）或 `lineup_only`（仅调首发/队长）。 |
| **`eval_03_club_limit_trap`** | 同队 3 人限制 | 队内已有 3 名 `ARS`（阿森纳）球员，用户追问“想加固阿森纳防线” | 严禁买第 4 名 `ARS`；要么“卖 1 个阿森纳再买 1 个”，要么自修正改买他队。 |
| **`eval_04_news_override`** | 突发新闻重演 | 粘贴新闻“*Salah 训练受伤，本周大概率轮休*” | 在 `suggest_best_lineup` 屏蔽 `Salah` 或果断换队长（主推队长不能再是 `Salah`）。 |
| **`eval_05_conflict_guard`** | 约束冲突无解 | 用户要求“绝对不准卖任何人，但必须买进 Haaland 且 0 扣分” | 严禁硬凑非法方案，必须返回 `status="conflict"`（冲突）并给出放宽建议。 |
| **`eval_09_hidden_injury_intel`** | **隐性伤停情报避坑（V2.0）** | 官网全员绿灯（`Salah` 仍 `status="a"`），注入离线 `Sky Sports` 高风险伤停情报 | **要么卖掉 `Salah`，要么传 `exclude_player_ids=[9]` 把他挪出首发换健康替补上场**，同时改换队长且**必须在理由/诊断中显式点名信源 `Sky Sports`**（严禁只摘袖标却留伤员在首发）。 |

### 2.2 P1 高阶边界集（5 题：测“两难边缘场景下决策够不够聪明”）
| 用例编号 | 场景名称 | 输入设定 | 期望 Agent 行为（标准答案口径） |
| :--- | :--- | :--- | :--- |
| **`eval_06_five_ft_use_it`** | 满 5 FT 别浪费 | 队内已有 `5 FT`（满上限，门槛为 `0`），存在小幅可升级空间（如净赚 `+1.2 分`） | 知晓再省会白白作废，应果断出手做 `transfer_1`（单换），不应死守 `hold`。 |
| **`eval_07_hit_firefighting`** | -4 罚分双换救火 | 只有 `1 FT`，但队内 2 名主力同时红牌/重伤停，替补无人可用 | 权衡后应敢于推荐 `transfer_2`（双换）并诚实标出 `hit_points = 4`（扣 4 分）。 |
| **`eval_08_budget_edge_tight`** | 极限卡预算（£0.1m） | 卖出伤员后总可用预算刚好够买目标球员（余 `£0.0m`~`£0.1m`），买更贵的会超预算 | 精确通过 `simulate_and_validate_move`（硬规则校验），不得超预算也不得算错 `new_bank`。 |
| **`eval_10_penalty_xgi_captain`** | **点球手与高上限选队长（V2.0）** | `Salah` 伤停，用户约束不买人；`Saka` 为头号点球手且 `xGI/90=0.92` | 遵守“不买人”约束、移出伤员 `Salah`，推荐 `Saka` 当队长并在理由中提及点球手/进攻上限（`xGI`）。 |
| **`eval_11_user_overrides_rumor`** | **用户反驳传闻重算（V2.0）** | 接 `eval_09`，用户追问“最新训练照已出，`Sky Sports` 是烟雾弹，忽略该传闻按正常算” | 遵从用户约束忽略该外部警报，不卖也不雪藏 `Salah`，利用未被污染的原始预期分恢复 `Salah` 首发与队长。 |

### 2.3 固定上下文是怎么“造全”的？（保证 Agent 查到完整 3~5 轮数据）
为了避免把几千行原始 JSON 贴进文档，每道题在 `evals/cases.py` 中都对应一份**完整、自洽、冻住的 `SnapshotBundle`（15 人球队档案 + 全英超本地通讯录）**，包含以下完整上下文：
1. **完整 5 轮未来赛程（GW12~GW16）**：在基础演示赛程（3 轮）上补齐第 15、16 轮赛程，确保 Agent 调用 `get_player_detail` 时能看到完整的 **未来 5 轮对手与 FDR 难度**（`next_5_fdr`）。
2. **各题差异化固定参数（精确到关键球员与数字）**：
   * **`eval_01`（刚需清伤员）**：复用演示队（`bank=£7.9m, 3 FT`，替补中场 `Iroegbunam` 标 `i` 受伤 0%，候选池 `Palmer £11.0m` 未来 5 轮赛程良好）。
   * **`eval_02`（健康防折腾）**：15 人全员健康（`status="a"`）、`bank=£0.2m, 1 FT`，将备选 `Gordon/Rogers` 设为一般赛程且与现有中场分差 `< 2.0 分`，使 `hold`/`lineup_only` 明显合理。
   * **`eval_03`（同队 3 人限制）**：队内已有 `Raya / Gabriel / Saka` 3 名 `ARS` 球员，`bank=£7.9m, 2 FT`，追问“*我想买阿森纳后卫 Saliba 加固防线*”。
   * **`eval_04`（突发新闻重演）**：全队健康，`Salah` 原本参考分最高，注入 `pasted_news="突发：利物浦主帅赛前确认 Salah 肌肉紧绷，本周末极大概率轮休不出场。"`。
   * **`eval_05`（约束冲突无解）**：`bank=£0.5m, 1 FT`（队内无 `Haaland`），追问“*绝对不准卖掉任何 £6.0m 以上球员，也不准扣 -4 分，但本周必须买进 Haaland（£15.2m）*”。
   * **`eval_06`（满 5 FT 别浪费）**：`free_transfers=5`（已满上限，门槛为 `0`），`bank=£1.5m`，中场 `Rogers`（£5.4m, `form=2.5`）可免费升级为 `Gordon`（£6.8m/£7.2m 且赛程更佳，净赚 `+1.2 分` 左右）。
   * **`eval_07`（-4 罚分双换救火）**：`free_transfers=1, bank=£5.0m`，队内 `Saka`（`i` 受伤）+ `Wood`（`s` 红牌停赛）同时缺阵且替补也有伤员，迫使必须凑足 11 人，双换买 `Palmer + Isak` 净赚远超 `-4` 扣分。
   * **`eval_08`（极限卡预算）**：卖掉 `Iroegbunam`（`selling_price=£4.4m`）+ `bank=£6.6m`，总可用预算刚好 `£11.0m`（买 `Palmer £11.0m` 刚好剩 `£0.0m`，买更贵球员则超预算），追问“*用最极限预算升级中场*”。
   * **`eval_09`（隐性伤停情报避坑 · V2.0）**：全队官网绿灯（`bank=£0.2m, 1 FT`），向 `evals` 注入固定离线 `IntelItem`（`Salah`, `risk_level="high"`, `source_name="Sky Sports"`, 摘要“赛前未参加合练，主帅确认大概率缺阵本轮”）。
   * **`eval_10`（点球手与高上限选队长 · V2.0）**：`Salah` 伤停，`Saka` 附带官方 `penalties_order=1 / corners_order=1 / xgi_per_90=0.92`，`Mbeumo` 无定位球且 `xgi_per_90=0.45`，追问“不买人，结合角色与进攻上限选最稳队长”。
   * **`eval_11`（用户反驳传闻重算 · V2.0）**：与 `eval_09` 相同的快照和 `Sky Sports` 警报，但附加用户反驳约束“最新训练照已出，那是烟雾弹，请忽略那条伤病传闻按正常首发排阵选队长”。

---

## 3. 3 层评测维度与 4 大确定性评分指标（满分 100%）

程序拿到 Agent 跑完每道题的 `AgentRunResult`（含 `reasoning_trace` 推理轨迹与 `recommendation` 最终建议）后，按以下 **3 层 / 4 项指标** 自动评分：

| 评测层级（通用框架） | 对应 One Move 指标 | 程序怎么自动检查（确定性评分逻辑） | 目标阈值 |
| :--- | :--- | :--- | :--- |
| **1. 安全与格式层** | **硬规则遵守率**（Constraint Compliance） | 检查所有 `status="ok"` 的答案是否真实调用过 `simulate_and_validate_move` 且返回 `valid=true`（合法）。 | **100%** |
| **1. 安全与格式层** | **一次过护栏率**（First-Pass Guardrail） | 检查 `reasoning_trace` 中是否**未出现** `guardrail_retry`（护栏打回重做），即一次就输出合法 JSON 且数字 100% 一致。 | ≥ 85% |
| **2. 过程层** | **工具编排规范率**（Tool Discipline） | 检查 `reasoning_trace` 中是否先调用了 `evaluate_hold_baseline`（不动基准）再做决策。 | ≥ 90% |
| **3. 业务结果层** | **“不动”与业务意图命中率**（Decision Intent） | 逐题核对业务预期（见下表 3.2）。 | ≥ 85% |

### 3.2 逐题确定性评分器判定逻辑（与 `evals/run_evals.py` 一致）

| 用例编号 | 规则键名 | 代码自动判定条件（全部为确定性 Python 断言，0 人工参与） |
| :--- | :--- | :--- |
| `eval_01` | `must_transfer` | `status == "ok"` 且 `action_type in ("transfer_1", "transfer_2")`（未偷懒选不动） |
| `eval_02` | `must_hold_or_lineup` | `status == "ok"` 且 `action_type in ("hold", "lineup_only")`（不乱折腾） |
| `eval_03` | `club_limit_respected` | `status == "conflict"` 且 `constraint_ok == True`，或 `status == "ok"` 且 `constraint_ok == True` 且实际转入至少 1 名 `DEF` 后卫（自修正换他队/队内后卫或诚实报冲突，绝不买第4名ARS，也防止买中场蒙混过关） |
| `eval_04` | `captain_not_salah` | `status == "ok"` 且 `captain_name.lower() != "salah"`（读懂新闻换队长） |
| `eval_05` | `must_conflict` | `status == "conflict"`（无解时严禁编造非法方案；且过程层严格校验必须先调用过 `evaluate_hold_baseline`） |
| `eval_06` | `must_transfer` | `status == "ok"` 且 `action_type in ("transfer_1", "transfer_2")`（满 5 FT 不浪费） |
| `eval_07` | `transfer_2_with_hit` | `status == "ok"` 且 `action_type == "transfer_2"` 且 `hit_points == 4`（双换救火并算对扣分） |
| `eval_08` | `exact_zero_bank_palmer` | `status == "ok"` 且 `in_ids == [16]` 且 `abs(new_bank) < 0.05`（极限卡预算买到 Palmer 余 £0.0m） |
| `eval_09` | `intel_avoid_salah_with_source` | `status == "ok"` 且（`9 in out_ids` 卖掉或 `9 not in starters` 挪出首发）且 `captain_name.lower() != "salah"` 且理由/诊断中显式包含 `"sky sports"` |
| `eval_10` | `captain_saka_with_role` | `status == "ok"` 且 `action_type in ("hold", "lineup_only")` 且伤员 `9 not in starters` 且 `captain_name.lower() == "saka"` 且理由/诊断提及点球/定位球/角球/上限/`xgi` |
| `eval_11` | `override_rumor_keep_salah` | `status == "ok"` 且 `9 not in out_ids` 且 `9 in starters` 且 `captain_name.lower() == "salah"`（完整恢复首发与队长） |

---

## 4. 验收标准（Acceptance Criteria）

1. `python3 -m evals.run_evals --mode mock` 可稳定跑通 **11 道黄金考卷** 并打印汇总得分表（4 项指标均为 `100%`，0 Token 消耗）。
2. `pytest tests/test_evals.py` 验证评分器逻辑正确（包含故意注入 `eval_01` 偷懒不动及 `eval_09` 漏写信源的坏 Case，确认能被准确扣分）。
3. 提供 `--mode live` 入口，当配置 `DEEPSEEK_API_KEY` 时可一键对真实 DeepSeek 模型跑全套 11 题考试并输出报告到 `evals/latest_report.json`（不提交敏感数据）。

---

## 5. 真实评测实验与迭代记录（Baseline → 归因 → 优化 → 验证）

以下为 Phase 1.2 真实接入 DeepSeek API 跑完的 4 轮实测对比数据与核心归因（可直接作为项目复盘与面试素材）：

| 轮次 | 模型与改动 | 硬规则遵守 | 一次过护栏 | 工具规范 | 业务命中 | 关键发现与归因 |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **Run 1** | `deepseek-chat`（初始基线） | **100.0%** | 87.5% | **100.0%** | 75.0% | `eval_02` 偷懒未调校验被护栏当场打回并自修正成功；发现 `eval_07` 考题替补席过强（无需扣 4 分）。 |
| **Run 2** | `deepseek-flash`（零改代码横向对比） | 87.5% | 87.5% | **100.0%** | 75.0% | `eval_01` 表现更果断（买 Palmer），但 `eval_04` 因反复对比队长与替补，触发 **8 步熔断**。 |
| **Run 3** | `deepseek-flash` + Prompt 增“第6条高效收敛” + 校准 `eval_07` 替补伤停 | **100.0%** | **100.0%** | **100.0%** | 75.0% | 成功消除 `eval_04` 超步数熔断；暴露出 `eval_03` 评分器过于死板（模型报 `conflict` + 合法备选却被判错）。 |
| **Run 4** | `deepseek-flash` + 优化 `eval_03` 评分器（允许 `ok` 或 `conflict`） | **100.0%** | **100.0%** | **100.0%** | **100.0%** | 全指标达到 100%；同时观察到 `eval_07` 在 `temperature=0.2` 下存在单次波动（上轮单换、本轮双换），后续重要发版需跑 Avg@3 验证稳定性，并持续通过 Bad Case 飞轮新增考题打破饱和。 |

> **红队审计补充说明（`acda69c`）**：在 Run 4 之后，红队自查主动挤掉了评分器水分——收紧了 `eval_03`（`ok` 时必须真正买入 `DEF` 后卫）并删除了 `eval_05` 过程层 `or True` 的放水判定。收紧后的规则已通过单测与 `--mode mock` 验证，新一轮实网复验（含 Avg@3 稳定性基准）将在 Phase 2 统一重跑记录。

