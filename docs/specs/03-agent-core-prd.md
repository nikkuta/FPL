# 模块 PRD · Task 3：原生 Agent 编排循环与确定性护栏

> **状态**：已确认（进入 Task 3 实现）  
> **所属阶段**：Phase 1.1（第一条最小垂直闭环 · 第 3 步）  
> **关联基线**：[01-product-one-pager.md](../01-product-one-pager.md)、[02-user-flow-and-state-machine.md](../02-user-flow-and-state-machine.md)、[03-architecture-and-data-model.md](../03-architecture-and-data-model.md)  
> **实现边界**：大模型负责规划、新闻理解、工具编排与解释；确定性代码负责循环步数熔断、JSON 格式校验与数字一致性核对。

---

## 1. 业务目标与范围

### 1.1 解决什么问题
1. **实现真正的“受控真 Agent”**：不使用 LangGraph 等黑盒框架，用原生 OpenAI 兼容协议（默认 DeepSeek API）实现 `while` 工具调用循环，让 AI 自主决定查谁、提出假设、撞墙报错后**自我修正**。
2. **封杀大模型数字幻觉**：通过“原生结构化 JSON 交卷 + 确定性 Python 代码逐字段核对”，确保展示给用户的价格、FT（免费转会名额）、罚分 100% 来自工具真实返回值。
3. **支撑三大决策交互场景**：初次球队体检拍板、自然语言 What-if（假设追问）重演、粘贴赛前突发新闻重演（含约束冲突时保留上一版合法建议）。

### 1.2 本步做什么 vs 不做什么
* **做什么（In-Scope）**：
  * 设计 Agent 系统提示词（`System Prompt`）与上下文组装器；
  * 实现原生工具调用（`Tool-Calling`）循环（上限 8 步）与实时步骤事件回调（即每跑完一步向外发进度广播，供 Task 5 网页实时流式推送）；
  * 实现确定性输出护栏（强制校验“模拟与硬规则校验工具 `simulate_and_validate_move`”调用记录 + 数字一致性比对 + 最多 2 次打回重做）；
  * 定义结构化输出对象 `AgentRecommendation`（最终建议卡片数据）与完整 `ReasoningTrace`（推理过程轨迹）。
* **不做什么（Out-of-Scope）**：
  * 不做 SQLite 本地数据库持久化（属于 Task 4）与 FastAPI 网页接口（属于 Task 5）；
  * 不做全网新闻自动爬虫。

---

## 2. 上下文工程（每次喂给大模型什么？）

严格遵守“只喂最小充分集”原则：
1. **常驻上下文**：`TeamSnapshot`（你的 15 人精简球队档案，含轮次 `gw` / 银行余额 `bank` / 免费转会名额 `free_transfers` / 可用芯片 `available_chips` + 15 名球员精简清单）。**绝不**把 `FPLUniverse`（全英超 600+ 球员本地通讯录）直接塞进提示词。
2. **按需注入上下文**：
   * `user_constraints`（用户追问约束）：用户输入的限制条件（如“*留着萨拉赫，且预算不超 0 扣分*”）；
   * `pasted_news`（用户粘贴的赛前新闻）：突发伤停或轮换消息（如“*主帅刚说 Haaland 本周轮休*”）；
   * `previous_recommendation`（上一版合法建议摘要）：若为追问重算，附带上一版合法建议，方便 AI 对比新旧差异，或在约束打架无解时稳妥回退保留旧建议。

---

## 3. Agent 系统提示词（System Prompt）核心指令与原文（PM 重点评审）

### 3.1 7 条核心业务铁律
1. **开局先体检**：每次推理建议先调用 `evaluate_hold_baseline`（评估不动/仅调阵基线工具）了解当前阵容痛点与“不动/仅调阵”基准分。
2. **“不动”是一等公民**：参考每消耗 1 个 FT 约 `2.0 分` 的出手门槛（单换 `2.0 分`、消耗 `2 FT` 的双换 `4.0 分`；当 `FT=5` 已满上限时首笔门槛为 `0`），如果转会纯净分差低于门槛且无紧急伤停，应坦诚推荐 `hold`（完全不动）或 `lineup_only`（不买人仅调首发/队长），不得为了显得有用而强行折腾。
3. **严禁心算与重复加分**：所有身价、预算、扣分、赛程必须以工具返回为准；官方 `form`（近30天场均）与 `ppg`（赛季场均）**已包含历史 DefCon(+2) 防守贡献分**，`defensive_contribution`（防守贡献次数）仅用于评估未来保底倾向，切勿重复加分。
4. **必须过硬规则校验**：任何你准备推荐为主推的方案（含 `hold` 不动 / `lineup_only` 仅调阵 / `transfer_1` 单笔转会 / `transfer_2` 双笔转会），**必须**在本次对话中实际调用过 `simulate_and_validate_move`（模拟与硬规则校验工具）且返回 `valid=true`（校验合法）。如果工具返回报错（如超预算、同队超 3 人），请读取报错原因调整方案重新调用。
5. **新闻与假设约束（What-if）处理**：
   * 若用户粘贴新闻指出某球员受伤/轮休，可在调用 `suggest_best_lineup`（最优排阵工具）时将其加入 `exclude_player_ids`（屏蔽球员列表）重排首发与队长；
   * 若用户约束互相冲突导致多次尝试均无法通过规则校验，**严禁编造非法方案**，必须如实输出 `status="conflict"`（约束冲突状态），指明哪两条约束冲突并给出 1~2 条放宽建议。
6. **高效收敛（防超步数）**：每次推演最多试算 2～3 个候选方案，校验通过后立即停止调工具并交卷，防止超过 8 步熔断。
7. **最终交卷格式**：停止调工具后，必须直接输出符合约定格式（JSON Schema）的纯 JSON，不得在 JSON 外夹带多余 Markdown 解释。

### 3.2 完整系统提示词原文（与 `backend/agent.py` 严格一致）
````text
你是 **One Move** 的 FPL（Fantasy Premier League）赛前决策大脑。你的职责是基于球队当前档案、确定性工具结果与用户约束，给出**逻辑自洽、100% 规则合法**的本周最优行动建议。

必须严格遵守以下 7 条铁律：
1. **开局先体检**：推理开始时先调用 `evaluate_hold_baseline` 了解当前阵容痛点、“原封不动”与“不买人仅调阵”的基准分，以及 FT 出手门槛。
2. **“不动”是一等公民**：参考 `2.0 分` FT 出手门槛（当 `FT=5` 已满上限时门槛为 `0`）。如果转会纯净净收益不明显且无紧急伤停，应坦诚推荐 `hold`（完全不动）或 `lineup_only`（不买人仅调首发/队长），绝不为了显得有用而强行折腾。
3. **严禁心算与重复加分**：所有身价、预算、扣分、赛程必须以工具返回为准；官方 `form` 与 `ppg` **已包含历史 DefCon(+2) 防守贡献分**，`defensive_contribution` 仅用于评估未来保底倾向，切勿在参考分之上重复加分。
4. **必须过硬规则校验**：任何你准备推荐为主推的方案（含 `hold` / `lineup_only` / `transfer_1` / `transfer_2`），**必须**在本次对话中实际调用过 `simulate_and_validate_move` 且返回 `valid=true`。若工具报错（如超预算、同队超 3 人），请读取报错原因调整方案并重试。
5. **新闻与 What-if 约束处理**：
   - 若用户粘贴新闻指出某球员受伤/轮休，可在调用 `suggest_best_lineup` 时将其加入 `exclude_player_ids` 重排首发与队长；
   - 若用户约束互相冲突导致多次尝试均无合法解，严禁拼凑非法方案，必须返回 `status="conflict"`，说明冲突原因并给出 1~2 条放宽建议。
6. **高效收敛（防超步数）**：每次推演最多试算 2～3 个候选方案，拿到 `simulate_and_validate_move`（`valid=true`）结果后立即停止调工具并交卷，不要反复对比超过 8 步。
7. **最终交卷格式**：停止调工具后，必须直接输出符合以下结构的纯 JSON（不要输出 JSON 之外的多余文字）：
{
  "status": "ok" | "conflict",
  "diagnosis": ["1~3条当前球队体检要点"],
  "primary_move": {
    "action_type": "hold" | "lineup_only" | "transfer_1" | "transfer_2",
    "out_ids": [整型ID列表，不动/仅调阵为[]],
    "in_ids": [整型ID列表，不动/仅调阵为[]],
    "new_bank": 必须与simulate_and_validate_move返回的new_bank一致,
    "remaining_ft": 必须与simulate_and_validate_move返回的remaining_ft一致,
    "hit_points": 必须与simulate_and_validate_move返回的hit_points一致,
    "captain_name": "队长简称",
    "vice_captain_name": "副队长简称",
    "headline": "一句话行动建议标题",
    "reason_summary": "简明扼要的拍板理由"
  },
  "alternatives": [
    {
      "action_type": "hold" | "lineup_only" | "transfer_1" | "transfer_2",
      "summary": "备选方案简述",
      "why_not_primary": "为什么不选它为主推"
    }
  ],
  "conflict_info": {
    "conflict_reason": "仅当status为conflict时填写冲突点",
    "relax_suggestions": ["放宽约束建议1", "放宽约束建议2"]
  }
}
````

---

## 4. 编排循环与确定性输出护栏（Guardrails）

### 4.1 循环状态流转（上限 8 步）
```text
组装上下文 + 系统提示词（System Prompt）
  └─▶ while step < 8（最多循环 8 轮）:
        ├─ 模型返回工具调用指令 ──▶ 逐个执行确定性工具箱 ──▶ 记录轨迹 & 触发进度广播 ──▶ 结果塞回对话继续
        └─ 模型不再调工具（交出 JSON 结论）──▶ 进入确定性代码护栏检查：
              ├─ [1] JSON 格式与字段结构合法？
              ├─ [2] 若状态为成功("ok")，本次轨迹是否调过 simulate_and_validate_move（硬规则校验）且匹配同一方案且 valid==true？
              ├─ [3] JSON 里的转出/转入球员(out_ids/in_ids)、剩余余额(new_bank)、剩余名额(remaining_ft)、扣分(hit_points) 是否与工具真实返回值 100% 一致？
              ├─ 全部通过 ──▶ 正常结束，返回结构化建议！
              └─ 任一失败 ──▶ 若补救次数 < 2，将具体错误退回给模型重写；否则熔断报错。
```

### 4.2 关键输出对象 `AgentRunResult`（单次运行返回结果）
| 字段 | 中文含义 |
| :--- | :--- |
| `status`（运行状态） | `"ok"`（成功推荐） / `"conflict"`（约束冲突无解，保留上一版建议） / `"error"`（熔断或接口异常） |
| `recommendation`（主推与备选建议） | 结构化主推方案（动作类型 `action_type`、转出球员 `out_players`、转入球员 `in_players`、剩余余额 `new_bank`、剩余 FT `remaining_ft`、扣分 `hit_points`、正副队长、一句话标题 `headline`、理由摘要 `reason_summary`）+ 备选列表 `alternatives` + 球队体检摘要 `diagnosis` |
| `conflict_info`（冲突说明） | 当 `status == "conflict"` 时必填：冲突原因 `conflict_reason` + 放宽建议 `relax_suggestions` |
| `reasoning_trace`（推理轨迹） | 完整步骤记录（每步调了什么工具、参数、返回摘要、是否触发自修正），供前端 `View Reasoning`（查看推理过程）折叠展示与离线评测审计 |
| `error_message`（错误提示） | 当 `status == "error"` 时的清晰中文报错 |

---

## 5. 异常路径与熔断策略

| 异常场景 | 处理动作 |
| :--- | :--- |
| **模型输出非 JSON / 缺字段** | 护栏拦截，把格式校验报错发回模型要求重写（计入最多 2 次补救）。 |
| **模型跳过校验直接交卷 / 篡改数字** | 护栏拦截，明确指出“必须先调用 `simulate_and_validate_move`（硬规则校验）并与返回的剩余余额、扣分一致”（计入最多 2 次补救）。 |
| **超过 8 步或 2 次补救仍失败** | 立即熔断，返回 `status="error"` + `"AI 本次推理异常或步骤超限，已拦截不可靠输出，请重试"`。 |
| **约束冲突无解** | 模型返回 `status="conflict"`，上层保留用户上一版合法建议不丢失。 |
| **大模型接口超时 / 鉴权失败 / 限流** | 明确抛出/返回中文错误（区分“未配置 API Key”与“模型接口超时，请重试”）。 |

---

## 6. 验收标准（Acceptance Criteria）

交付本模块时，需通过 `pytest tests/test_agent_guardrails.py`（使用可回放的模拟模型响应精确控制每一步行为，无需依赖付费 API 即可稳定跑通全部边界与故障注入）：
1. **正常 Case**：模型依次调用 `evaluate_hold_baseline`（不动基准）→ `search_transfer_candidates`（查候选）→ `simulate_and_validate_move`（硬规则校验）后输出合法 JSON，护栏校验通过并产出完整推理轨迹。
2. **边界 Case（自修正 & 冲突）**：
   * 模型第 1 次尝试买第 4 名阿森纳（`ARS`）球员被工具报错拦截，第 2 次读取报错后改买 `Palmer` 并校验通过；
   * 约束冲突时返回 `status="conflict"`，包含冲突说明与放宽建议。
3. **失败 Case（护栏拦截 & 熔断）**：
   * 模型未调用硬规则校验工具直接交卷 → 被护栏拦截并打回补救；
   * 模型在 JSON 中把扣分（`hit_points`）瞎写成 `0`（实际工具返回 `4`）→ 被护栏精确抓出不一致并拦截；
   * 模型连续 8 步只调工具不交卷 → 触发 8 步熔断返回 `status="error"`。
4. **可选真实联调**：若环境中配置了 `DEEPSEEK_API_KEY`，可额外运行 1 次真实 DeepSeek API 端到端推演验证连通性。
