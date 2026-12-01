# 模块 PRD · Task 5：FastAPI 接口层与 SSE 流式编排

> **状态**：已确认（进入 Task 5 实现）  
> **所属阶段**：Phase 1.1（第一条最小垂直闭环 · 第 5 步）  
> **关联基线**：[02-user-flow-and-state-machine.md](../02-user-flow-and-state-machine.md)、[03-architecture-and-data-model.md](../03-architecture-and-data-model.md)  
> **实现边界**：只负责 HTTP 协议适配、并发防重锁、SSE（实时流式推送）封装与静态页面托管；业务规则全部复用 Task 1~4，不新增模型逻辑。

---

## 1. 业务目标与范围

### 1.1 解决什么问题
1. **支撑“两段式渐进首屏”**：把“秒出球队快照（`POST /api/snapshot`）”和“耗时数秒的 Agent 实时流式推理（`POST /api/agent/run`）”拆成两个接口，让网页 0.5~1 秒先亮出 15 人阵容，再实时播报 AI 思考过程。
2. **串起全流程闭环接口**：提供手动校准保存、HITL（人工最终确认）记录、历史与按需自动复盘查询接口，并直接托管 Task 6 的前端单页 `frontend/index.html`。
3. **防重复点击（并发锁）**：如果用户在 Agent 推演中连续狂点“生成/重算”，后端对同一 `team_id` 加内存防重锁，直接拦截重复请求，避免重复扣费与状态错乱。

### 1.2 一图看懂：前端怎么调后端的 6 个接口（以及哪里花 Token）

```mermaid
flowchart TD
    Step1["1. 用户输入 Team ID（或点演示样例）\n调 POST /api/snapshot（0 Token，纯代码）"] --> Do1["拉取官网快照 + 盖上本地校准值\n+ 顺手自动复盘上一轮（如有）"]
    Do1 --> UI1["首屏 0.5 秒内亮出：15 人阵容 + 历史/复盘卡"]

    UI1 -->|"用户想改卖出价或 FT"| Cal["调 POST /api/calibrate（0 Token）\n存入 SQLite 并刷新快照"]
    UI1 -->|"自动或点重算"| Lock1{"2. 调 POST /api/agent/run\n先过两道安全锁"}

    Lock1 -->|"超过每日50次 / 每分钟5次"| Err429["返回 429：额度已满或操作太频繁"]
    Lock1 -->|"同一球队正在推演中"| Err409["返回 409：请勿重复点击"]
    Lock1 -->|"通过安全锁（这里才花 DeepSeek Token）"| Agent["Agent 开始推理，通过 SSE 实时把每步进度推给网页"]

    Agent --> SaveRun["护栏校验通过 → 自动存入 SQLite → 网页显示主推建议"]
    SaveRun --> Confirm["3. 用户点击“已采纳”或“决定不动”\n调 POST /api/decision/confirm（0 Token）"]
    SaveRun --> Review["赛后手动点复盘或打标签\n调 POST /api/review（0 Token）"]
```

---

## 2. 核心接口契约（面向 PM 的接口字典）

### 接口 1：`GET /`（托管前端单页） & `GET /health`（健康检查） & `GET /api/history/{team_id}`（历史记录查询）
* `GET /`：若 `frontend/index.html` 存在则返回该网页；否则返回基础服务状态提示。
* `GET /health`：返回 `{"status": "ok"}`，用于本地/部署探活。
* `GET /api/history/{team_id}`：返回该球队最近 10 条历史决策与复盘摘要（0 Token，用于前端局部刷新历史列表）。

### 接口 2：`POST /api/snapshot`（秒级载入球队快照 + 按需自动复盘）
* **入参**：`team_id_or_url`（纯数字 ID 或官网链接）、`demo`（是否加载演示样例，默认 `false`）。
* **确定性动作**：
  1. 调用 Task 1 拉取快照并缓存 `SnapshotBundle`（含 `FPLUniverse` 本地通讯录，供紧接着的 `/api/agent/run` 直接复用，避免重复请求英超官网）；
  2. 读取 SQLite 校准表（`team_calibrations`）自动覆盖 FT 与卖出价；
  3. 触发 Task 4 的按需自动复盘（`auto_review_pending_runs`，最多补算最近 2 条已完赛未复盘记录，0 Token）；
  4. 查询该球队最近的历史决策与复盘记录一并返回。
* **返回**：`snapshot`（15 人档案）、`new_reviews`（本次自动补算出的新复盘）、`history`（历史记录列表）。
* **异常**：ID 非法（400）、球队不存在（404）、官网超时/503（503，直接报错**不切换样例**）。

### 接口 3：`POST /api/calibrate`（保存/重置手动校准的卖出价 / FT）
* **入参**：`team_id`（球队编号）、`calibrated_ft`（可选，1~5）、`selling_price_overrides`（可选，`{球员ID: 价格}`）、`reset`（可选，重置清空该队校准）。
* **确定性动作**：写入 SQLite 校准表（FT 校准自动绑定当前 `gw` 防止跨轮污染），并返回更新后的最新 `TeamSnapshot`（15 人档案）。

### 接口 4：`POST /api/agent/run`（SSE 流式运行 Agent 推演）
* **入参**：`team_id`（球队编号）、`demo`（是否演示模式）、`user_constraints`（可选追问约束）、`pasted_news`（可选粘贴新闻）、`previous_run_id`（可选，追问重算时传入上一版运行编号）。
* **确定性动作**：
  1. **并发防重锁（前置）**：若该 `team_id` 正在推演中，直接返回 `409 Conflict`（`"该球队正在推演中，请勿重复提交。"`）；
  2. **获取快照与历史上下文**：获取缓存（或现拉）`SnapshotBundle` 并应用最新校准值；
  3. **Token 成本限流锁（锁与快照均通过后才记账，避免失败请求白扣额度）**：
     * **全站每日总上限**：默认 `MAX_DAILY_AGENT_RUNS = 50`（可通过环境变量调整），超限返回 `429 Too Many Requests`（`"今日 AI 推演演示额度已用完，请明天再试。"`）；
     * **单 IP 冷却频控**：默认 `MAX_RUNS_PER_IP_PER_MINUTE = 5`（可通过环境变量调整），同一访问者 1 分钟内超限返回 `429`（`"操作过于频繁，请 1 分钟后再试。"`）；
     * *注*：`/api/snapshot`（查快照）与 `/api/review`（赛后复盘）全程 **0 Token**，不受此限流影响。
  4. 以 `text/event-stream`（SSE 流式格式）实时推送每一步事件：
     * `event: step`（思考中 / 调用工具 / 工具返回 / 护栏打回重做）
     * `event: final`（推演完成：若 `status="ok"` 或 `"conflict"`，自动生成 `run_id` 写入 SQLite `decision_runs` 后随事件返回）
     * `event: error`（超过 8 步熔断或大模型接口异常，附中文报错）
  5. 无论成功或失败，`finally` 释放并发锁。

### 接口 5：`POST /api/decision/confirm`（HITL 人工确认采纳状态）
* **入参**：`run_id`（运行编号）、`user_action`（`"adopted_move"` 已采纳 / `"adopted_hold"` 决定不动 / `"ignored"` 未采纳）。
* **确定性动作**：更新 SQLite 中该条记录的 `user_action`，返回最新记录。

### 接口 6：`POST /api/review`（手动触发 / 更新复盘与标签）
* **入参**：`run_id`（运行编号）、`manual_actual_points`（可选，手动录入官网得分）、`bad_case_tag`（可选，人工复盘标签）。
* **确定性动作**：若尚未复盘且该轮 `finished == True`，拉取官方 `live` 接口计算并保存 `PostGWReview`；若已有复盘且传入了 `bad_case_tag`，更新复盘标签并返回。

---

## 3. 异常路径与工程可靠性

| 异常场景 | 处理动作 |
| :--- | :--- |
| **触发每日额度或单 IP 频控** | 返回 HTTP `429`，明确提示额度已满或稍后再试，保护个人 DeepSeek API 费用。 |
| **推演中重复点击（并发防重）** | 返回 HTTP `409`，提示“正在推演中，请勿重复提交”，锁在 `finally` 中确保必释放。 |
| **FPL 官方接口 404 / 503 / 超时** | 返回对应 HTTP 状态码与清晰中文 `detail` 报错，供前端展示“重试”按钮。 |
| **大模型未配置 Key / 超时 / 护栏熔断** | 通过 SSE `event: error` 推送明确中文报错，不崩溃、不返回未校验数字。 |
| **未完赛轮次手动调用 `/api/review`** | 返回 HTTP `409`（`"第 X 轮比赛尚未全部结束，暂不可进行赛后复盘。"`）。 |

---

## 4. 验收标准（Acceptance Criteria）

交付本模块时，需通过 `pytest tests/test_api.py`（使用 FastAPI `TestClient` 注入模拟 LLM 与本地临时 SQLite）：
1. **正常 Case**：
   * `/api/snapshot` 传入 `demo=true` 秒级返回 15 人快照；
   * `/api/calibrate` 修改 FT 与卖出价后，返回的快照同步更新；
   * `/api/agent/run` 正确输出 SSE 事件流（含 `step` 与 `final`），并自动将记录写入 SQLite；
   * `/api/decision/confirm` 与 `/api/review` 完整跑通确认与复盘闭环。
2. **边界 Case**：
   * 带 `previous_run_id` 调用 `/api/agent/run` 触发约束冲突（`conflict`）时，返回冲突信息且保留上一版建议可用。
3. **失败 Case（故障注入）**：
   * 同一 `team_id` 并发请求 `/api/agent/run` 被 `409` 防重锁拦截；
   * 超过单 IP 每分钟上限或全站每日上限 → 被 `429` 成本护栏拦截；
   * 非法 `Team ID` 调用 `/api/snapshot` 返回 `400` 明确错误；
   * 对未完赛轮次调用 `/api/review` 返回 `409` 拦截。

---

## 5. v1.1 实测迭代约定（已确认并落地）

1. **自动加载根目录 `.env`**：服务启动时原生解析项目根目录 `.env`（不引入第三方依赖，仅补充当前进程尚未设置的环境变量），用户一次配置 `DEEPSEEK_API_KEY` 后即可直接启动 `uvicorn`，无需每次手动导出。
2. **载入快照优先复用本轮记录（0 Token）**：`POST /api/snapshot` 返回体新增 `latest_gw_run`（当前 `team_id` 在本轮 `gw` 最新的一条有效决策，含 `run_id`、`recommendation`、`validated_move_detail`、`reasoning_trace`、`user_action`）。若存在，前端直接恢复展示，不再每次刷新网页自动调 LLM 烧 Token。
3. **历史复盘按轮次（GW）聚合去重**：`GET /api/history/{team_id}` 及 `/api/snapshot` 中的 `history` 列表按 `gw` 去重，**每轮只展示 1 条代表记录**——优先展示该轮已确认（`adopted_move` / `adopted_hold`）的记录；若该轮均未确认，则仅展示最新 1 条有效记录，避免同轮出现大量重复“待确认”草稿。
4. **运行时按 `team_id` 隔离**：快照缓存（`bundle_cache`）、并发防重锁（`active_team_locks`）以及追问 `previous_run_id` 归属校验均严格绑定 `team_id`，切换球队不会串台。
