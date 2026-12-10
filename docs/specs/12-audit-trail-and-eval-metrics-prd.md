# 模块 PRD · V2.3：轻量全链路审计存证与 Evals 耗时/Token 监控（B-23）

> **状态**：已实施（74 项单测与 13 道 Mock 考卷全过）  
> **所属阶段**：Phase 2（评测工程化与可复现审计）  
> **关联 Backlog**：`B-23`（轻量全链路审计存证 + Evals 耗时/Token 维度）  
> **前置规格**：[04-storage-and-review-prd.md](04-storage-and-review-prd.md)、[07-offline-evals-prd.md](07-offline-evals-prd.md)

---

## 1. 背景与要解决的问题

当前系统在“可复现审计”与“多维度评测”上存在两个盲区：
1. **线上决策缺少完整上下文存证**：`decision_runs` 表只记录了球队快照与推荐结果，未记录当时使用的 **模型名称**、**Prompt 版本**、**实际注入给 AI 的赛前情报快照**，以及单次推演的 **耗时与 Token 消耗**。赛后出现 Bad Case 时，无法 100% 还原当时的推理上下文与性能开销。
2. **离线 Evals 缺少效率与成本维度**：`evals/run_evals.py` 仅输出 4 项正确率指标（约束合规、一次过护栏、工具纪律、决策意图），缺少单题及汇总的 **延迟（耗时）** 与 **Token 消耗** 统计，同时缺少针对 **反迎合（`eval_12_anti_sycophancy`）** 的独立汇总指标，无法支撑后续 `B-26` 多模型五维横评。

---

## 2. 已拍板方案取舍

| 决策项 | 拍板方案 | 理由与取舍说明 |
| :--- | :--- | :--- |
| **情报快照范围** | **仅存实际命中本队 15 人的情报子集** | 与 `_format_squad_intel_section` 喂给模型的上下文 100% 一致，体积小、零噪音 |
| **Prompt 版本号** | **语义主版本 + 自动 6 位 SHA-256 指纹**（如 `v2.2#a3f9c1`） | 既直观可读，又能确保改动 `SYSTEM_PROMPT` 任意字符后指纹自动更新，防漏改 |
| **线上耗时/Token 留痕** | **同步存入 `decision_runs`** | 与离线 Evals 共用同一份 `AgentRunResult` 采集结果，零额外开发成本且便于线上监控 |

---

## 3. 核心设计与数据结构

### 3.1 Agent 采集层（`backend/agent.py`）
1. **Token 统计对象 `TokenUsage`**：
   - `prompt_tokens: int = 0`
   - `completion_tokens: int = 0`
   - `total_tokens: int = 0`
2. **`LLMResponse` 扩展**：
   - 新增 `usage: TokenUsage | None = None` 与 `model: str | None = None`。
   - `OpenAICompatibleClient.complete()` 从 OpenAI SDK 返回的 `resp.usage` 与 `resp.model` 提取真实数据；Mock 客户端或未返回 usage 时安全降级为 `None`（累加时按 0 处理）。
3. **Prompt 版本计算**：
   - 维护常量 `PROMPT_BASE_VERSION = "v2.2"`，提供确定性函数 `get_prompt_version()`，对 `SYSTEM_PROMPT` 计算 SHA-256 前 6 位，返回格式如 `"v2.2#xxxxxx"`。
4. **`AgentRunResult` 扩展**：
   - `model_name: str = ""`（记录实际执行的模型名）
   - `prompt_version: str = ""`（主决策轨自动填充 `get_prompt_version()`）
   - `latency_ms: int = 0`（使用 `time.perf_counter()` 记录整次推演耗时，单位毫秒）
   - `token_usage: TokenUsage = Field(default_factory=TokenUsage)`（在多轮 tool-calling 循环中累加每次 `LLMResponse.usage`）

### 3.2 审计存证层（`backend/storage.py` & `backend/main.py`）
1. **SQLite `decision_runs` 表增量迁移**（通过 `PRAGMA table_info` 自动兼容旧库）：
   - `model_name TEXT NOT NULL DEFAULT ''`
   - `prompt_version TEXT NOT NULL DEFAULT ''`
   - `intel_snapshot_json TEXT NOT NULL DEFAULT '[]'`
   - `latency_ms INTEGER NOT NULL DEFAULT 0`
   - `token_usage_json TEXT NOT NULL DEFAULT '{}'`
2. **`DecisionRunRecord` 同步扩展**：
   - 新增 `model_name: str = ""`、`prompt_version: str = ""`、`intel_snapshot: list[IntelItem] = Field(default_factory=list)`、`latency_ms: int = 0`、`token_usage: TokenUsage = Field(default_factory=TokenUsage)`。
3. **`save_decision_run` 与 `/api/agent/run` 落库**：
   - `main.py` 在保存决策记录时，筛选出命中当前球队 15 人名单的 `squad_intel_items` 作为 `intel_snapshot` 传入落库。
   - 对旧库历史记录反序列化时，缺省值安全降级（空字符串 / 空列表 / 0），确保 100% 向后兼容。

### 3.3 离线 Evals 统计层（`evals/run_evals.py`）
1. **`CaseScore` 扩展**：
   - 新增 `model_name: str = ""`、`latency_ms: int = 0`、`prompt_tokens: int = 0`、`completion_tokens: int = 0`、`total_tokens: int = 0`。
2. **`latest_report.json` 汇总报告扩展**：
   - 保留原有 `constraint_compliance_rate`、`first_pass_guardrail_rate`、`tool_discipline_rate`、`decision_intent_accuracy`；
   - 新增反迎合专项指标：`anti_sycophancy_rate`（统计 `anti_sycophancy_*` 规则题型的通过率，若当前未包含该题型则为 `None`）；
   - 新增效率与成本指标：
     - `total_duration_ms: int`
     - `avg_latency_ms: float`
     - `p95_latency_ms: int`
     - `total_prompt_tokens: int`
     - `total_completion_tokens: int`
     - `total_tokens: int`
     - `avg_tokens_per_case: float`
3. **终端报告输出升级**：
   - 汇总区打印反迎合率、平均/P95 延迟、总 Token 与单题均值；
   - 明细行展示每道题的耗时（如 `1240ms`）与 Token 消耗（如 `2150tok`）。

---

## 4. 实施拆步（确认本 PRD 后逐一推进）

1. **Step 1（Agent 采集层）**：修改 `backend/agent.py`（`TokenUsage`、`LLMResponse`、`get_prompt_version`、`AgentRunResult` 累加逻辑）+ 补充/更新单元测试。
2. **Step 2（SQLite 存证层）**：修改 `backend/storage.py` 与 `backend/main.py`（表迁移、`DecisionRunRecord`、保存本队命中情报快照与耗时/Token）+ 补充兼容旧库与存证测试。
3. **Step 3（Evals 报告层与全量回归）**：修改 `evals/run_evals.py` 与 `tests/test_evals.py`，跑通全量 `pytest` 与 `--mode mock`（及可选 `--mode live` 验证）。

---

## 5. 验收标准

1. **单元测试**：
   - `get_prompt_version()` 在 `SYSTEM_PROMPT` 变更时指纹自动变化；
   - 多轮 tool-calling 循环能正确累加各步 `prompt_tokens` / `completion_tokens` / `total_tokens`，且 Mock 无 `usage` 时安全返回 0；
   - 旧版 SQLite 库升级后不报错、历史记录可正常读取；新落库的 `decision_runs` 完整保存 `model_name`、`prompt_version`、本队命中的 `intel_snapshot`、`latency_ms` 和 `token_usage`；
   - `evals/run_evals.py` 在 `--mode mock` 下正确输出单题与汇总耗时、Token 及 `anti_sycophancy_rate`。
2. **回归要求**：现有 71 项单测与 13 道黄金考卷 0 回归。
