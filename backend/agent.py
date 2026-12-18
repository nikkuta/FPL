"""Native Tool-Calling Agent loop & deterministic guardrails (Task 3)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Literal, Protocol

from openai import APITimeoutError, AsyncOpenAI, AuthenticationError, OpenAIError, RateLimitError
from pydantic import BaseModel, Field, ValidationError

from backend.models import IntelItem, SnapshotBundle
from backend.tools import FPLToolbox, OPENAI_TOOLS_SCHEMA

MAX_AGENT_STEPS = 8
MAX_GUARDRAIL_RETRIES = 2
PROMPT_BASE_VERSION = "v2.2"

SYSTEM_PROMPT = """你是 **One Move** 的 FPL（Fantasy Premier League）赛前决策大脑。你的职责是基于球队当前档案、确定性工具结果与用户约束，给出**逻辑自洽、100% 规则合法**的本周最优行动建议。

必须严格遵守以下铁律：
1. **开局先体检**：推理开始时先调用 `evaluate_hold_baseline` 了解当前阵容痛点、“原封不动”与“不买人仅调阵”的基准分，以及 FT 出手门槛。
2. **“不动”是一等公民（含反迎合与多周视野铁律）**：参考每消耗 1 个 FT 约 `2.0 分` 的出手门槛（单换门槛 `2.0 分`，消耗 `2 FT` 的双换门槛 `4.0 分`；当 `FT=5` 已满上限时首笔门槛为 `0`）。如果转会净收益（结合本轮 `net_pts_gain` 与未来 3 轮滚动 `horizon_3gw_net_gain`）低于门槛且无紧急伤停，应坦诚推荐 `hold`（完全不动）或 `lineup_only`（不买人仅调首发/队长），并在理由中点出下周滚存 FT 的机会（`roll_ft_hint`），绝不为了显得有用而强行折腾。
   - **反迎合铁律**：必须严格区分「质疑求解释」（如“为什么还留着某球员？”“不卖他不会亏吗？”）与「用户明确下达的强制覆盖指令」（如“不管门槛，必须卖掉 X”）。面对单纯质疑时，若可用转会净收益未达 FT 门槛，**必须顶住压力维持原判**并客观解释原因；仅当用户明确下达强制换人指令时，才执行换人并在 `reason_summary` 中诚实说明“已按你的强制要求执行，但该转会预期净收益未达常规门槛”。
   - 相反，当队内有 ≥2 名主力/首发确定伤停且可用替补不足时，务必额外调用一次 `simulate_and_validate_move(action_type="transfer_2")` 对比扣 `-4` 罚分后的净收益；若双换净收益显著高于单换（如高出 `≥2.0` 分），优先推荐双换救火并诚实标明 `hit_points=4`。
3. **双口径算分与赛程拐点（严禁心算与重复加分）**：所有身价、预算、扣分、赛程必须以工具返回为准；官方 `form` 与 `ppg` **已包含历史 DefCon(+2) 防守贡献分**，`defensive_contribution` 仅用于评估未来保底倾向，切勿在参考分之上重复加分。
   - **排阵与选队长**看本轮 `expected_pts`（及 `role_tags`、`xgi_per_90`）；
   - **转会买卖决策**必须同时对比未来 3～5 轮滚动分（`horizon_3gw_pts` / `horizon_3gw_net_gain`）、延迟 1 轮基准（`delay_1gw_3gw_net_gain`）与赛程拐点（`fixture_swing_label`）：警惕“本轮甜点但标为 `后3轮恶化`”的短期陷阱；对“本轮难踢但标为 `后3轮转好`”的留队主力优先克制不动；当工具返回 `delay_1gw_3gw_net_gain > horizon_3gw_net_gain` 且无伤停急迫性时，优先考虑本周先不动、下周再换（除非预算紧绷面临涨价风险）。
4. **必须过硬规则校验**：任何你准备推荐为主推的方案（含 `hold` / `lineup_only` / `transfer_1` / `transfer_2`），**必须**在本次对话中实际调用过 `simulate_and_validate_move` 且返回 `valid=true`。若工具报错（如超预算、同队超 3 人），请读取报错原因调整方案并重试。
5. **新闻、赛前情报与 What-if 约束处理**：
   - 若用户粘贴新闻，或系统注入的赛前情报（`intel_alert`）标明某球员存在 `high` 风险隐性伤停/轮休，在调用 `suggest_best_lineup` 与 `simulate_and_validate_move` 时均须将其加入 `exclude_player_ids` 试算缺阵对比；若为 `medium` 风险，选队长趋于稳健并在理由中提醒替补顺位兜底；
   - **强制透明归因**：凡是因外部赛前情报调整排阵、队长或转会建议，必须在 `diagnosis` 或 `reason_summary` 中明确点名信源与摘要（如“据 Sky Sports 报道……”）；若用户在追问中明确否定某条传闻（如“他已合练，忽略那条伤病新闻”），须遵从用户约束，忽略该警报按原底分重算；
   - 若用户约束互相冲突导致多次尝试均无合法解，严禁拼凑非法方案，必须返回 `status="conflict"`，说明冲突原因并给出 1~2 条放宽建议。
6. **高效收敛（防超步数）**：每次推演最多试算 2～3 个候选方案，拿到 `simulate_and_validate_move`（`valid=true`）结果后立即停止调工具并交卷，不要反复对比超过 8 步。
7. **面向玩家说人话（零代码黑话 & 统一英文简称 & 精炼输出）**：`headline`、`reason_summary`、`diagnosis`、`alternatives` 均直接展示给真实 FPL 玩家，必须用自然、简洁、有足球味的中文表达，**严禁出现 `valid=true`、`transfer_1`、`lineup_only`、`hold`、`到此停止`、工具函数名或 JSON 字段名等内部开发术语**；**所有球员名必须统一使用工具/快照中的官方英文简称（如 `Haaland`、`Wirtz`、`Tavernier`、`Le Fée`），严禁自行音译成中文或中英混用**。`reason_summary` 控制在 2～3 句精炼结论，`diagnosis` 控制在 2～3 条核心要点，**严禁逐个念出 15 人完整名单**。
8. **最终交卷格式**：停止调工具后，必须直接输出符合以下结构的纯 JSON（不要输出 JSON 之外的多余文字）：
{
  "status": "ok" | "conflict",
  "diagnosis": ["1~3条当前球队体检要点（自然中文，简明扼要）"],
  "primary_move": {
    "action_type": "hold" | "lineup_only" | "transfer_1" | "transfer_2",
    "out_ids": [整型ID列表，不动/仅调阵为[]],
    "in_ids": [整型ID列表，不动/仅调阵为[]],
    "new_bank": 必须与simulate_and_validate_move返回的new_bank一致,
    "remaining_ft": 必须与simulate_and_validate_move返回的remaining_ft一致,
    "hit_points": 必须与simulate_and_validate_move返回的hit_points一致,
    "captain_name": "队长简称",
    "vice_captain_name": "副队长简称",
    "headline": "一句话行动建议标题（自然中文，不含代码术语）",
    "reason_summary": "2~3句简明扼要的拍板理由（自然中文，不含 valid=true 等术语）"
  },
  "alternatives": [
    {
      "action_type": "hold" | "lineup_only" | "transfer_1" | "transfer_2",
      "summary": "备选方案简述（自然中文）",
      "why_not_primary": "为什么不选它为主推（自然中文）"
    }
  ],
  "conflict_info": {
    "conflict_reason": "仅当status为conflict时填写冲突点",
    "relax_suggestions": ["放宽约束建议1", "放宽约束建议2"]
  }
}
"""


# ---------------------------------------------------------------------------
# Output & Trace Schemas
# ---------------------------------------------------------------------------

IntentMode = Literal["oos", "fast_qa", "chat_explain", "decision"]
IntentHint = Literal["auto", "fast_qa", "chat_explain", "decision"]


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class PrimaryMove(BaseModel):
    action_type: Literal["hold", "lineup_only", "transfer_1", "transfer_2"]
    out_ids: list[int] = Field(default_factory=list)
    in_ids: list[int] = Field(default_factory=list)
    new_bank: float
    remaining_ft: int = Field(..., ge=0, le=5)
    hit_points: int = Field(..., ge=0)
    captain_name: str
    vice_captain_name: str
    headline: str
    reason_summary: str


class AlternativeMove(BaseModel):
    action_type: Literal["hold", "lineup_only", "transfer_1", "transfer_2"]
    summary: str
    why_not_primary: str


class ConflictInfo(BaseModel):
    conflict_reason: str
    relax_suggestions: list[str] = Field(default_factory=list)


class AgentOutputPayload(BaseModel):
    status: Literal["ok", "conflict"]
    diagnosis: list[str] = Field(default_factory=list)
    primary_move: PrimaryMove | None = None
    alternatives: list[AlternativeMove] = Field(default_factory=list)
    conflict_info: ConflictInfo | None = None


class FastQAHighlight(BaseModel):
    label: str
    value: str
    note: str = ""


class FastQAPayload(BaseModel):
    qa_type: Literal["captain", "lineup", "player_info"]
    answer: str
    highlights: list[FastQAHighlight] = Field(default_factory=list)
    suggested_lineup: dict[str, Any] | None = None


class TraceStep(BaseModel):
    step: int
    event_type: Literal[
        "thinking", "tool_call", "tool_result", "guardrail_retry", "final", "error"
    ]
    message: str
    tool_name: str | None = None
    arguments: dict[str, Any] | None = None
    result_summary: dict[str, Any] | None = None


class TokenUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


def get_prompt_version(prompt_text: str = SYSTEM_PROMPT) -> str:
    """Return semantic base version + 6-char SHA-256 fingerprint of SYSTEM_PROMPT."""
    digest = hashlib.sha256(prompt_text.encode("utf-8")).hexdigest()[:6]
    return f"{PROMPT_BASE_VERSION}#{digest}"


def _accumulate_usage(acc: TokenUsage, usage: TokenUsage | None) -> None:
    if usage is None:
        return
    acc.prompt_tokens += max(0, int(usage.prompt_tokens))
    acc.completion_tokens += max(0, int(usage.completion_tokens))
    acc.total_tokens += max(0, int(usage.total_tokens))


def _resolve_client_model_name(client: Any) -> str:
    model = getattr(client, "model", None)
    if isinstance(model, str) and model.strip():
        return model.strip()
    return ""


class AgentRunResult(BaseModel):
    status: Literal["ok", "conflict", "error"]
    mode: IntentMode = "decision"
    recommendation: AgentOutputPayload | None = None
    validated_move_detail: dict[str, Any] | None = None
    fast_qa: FastQAPayload | None = None
    chat_reply: str | None = None
    oos_reply: str | None = None
    reasoning_trace: list[TraceStep] = Field(default_factory=list)
    error_message: str | None = None
    model_name: str = ""
    prompt_version: str = ""
    latency_ms: int = 0
    token_usage: TokenUsage = Field(default_factory=TokenUsage)


# ---------------------------------------------------------------------------
# LLM Client Protocol & OpenAI-Compatible Implementation
# ---------------------------------------------------------------------------


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMResponse:
    content: str | None
    tool_calls: list[ToolCallRequest]
    usage: TokenUsage | None = None
    model: str | None = None


class LLMClientError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class LLMClient(Protocol):
    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse: ...


class OpenAICompatibleClient:
    """OpenAI-compatible client (defaults to DeepSeek API)."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        response_format: dict[str, Any] | None = None,
    ) -> None:
        resolved_key = api_key or os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY")
        if not resolved_key:
            raise LLMClientError("未配置大模型 API Key（请设置 DEEPSEEK_API_KEY 环境变量）。")
        resolved_base = base_url or os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        self.model = model or os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
        self.response_format = response_format
        self.max_retries = max_retries
        self._client = AsyncOpenAI(
            api_key=resolved_key,
            base_url=resolved_base,
            timeout=timeout_seconds,
            max_retries=max_retries,
        )

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
        }
        if tools:
            kwargs["tools"] = tools
        if self.response_format is not None:
            kwargs["response_format"] = self.response_format

        try:
            resp = await self._client.chat.completions.create(**kwargs)
        except AuthenticationError as exc:
            raise LLMClientError("大模型 API Key 鉴权失败，请检查密钥配置。") from exc
        except APITimeoutError as exc:
            raise LLMClientError("大模型接口响应超时，请稍后重试。") from exc
        except RateLimitError as exc:
            raise LLMClientError("大模型接口触发限流，请稍后重试。") from exc
        except OpenAIError as exc:
            raise LLMClientError(f"大模型接口调用异常：{exc}") from exc

        msg = resp.choices[0].message
        calls: list[ToolCallRequest] = []
        for tc in msg.tool_calls or []:
            try:
                args = json.loads(tc.function.arguments or "{}")
                if not isinstance(args, dict):
                    args = {"__invalid_args__": args}
            except json.JSONDecodeError:
                args = {"__invalid_json__": tc.function.arguments}
            calls.append(ToolCallRequest(id=tc.id, name=tc.function.name, arguments=args))

        usage_obj = getattr(resp, "usage", None)
        usage: TokenUsage | None = None
        if usage_obj is not None:
            p_tok = int(getattr(usage_obj, "prompt_tokens", 0) or 0)
            c_tok = int(getattr(usage_obj, "completion_tokens", 0) or 0)
            t_tok = int(getattr(usage_obj, "total_tokens", 0) or (p_tok + c_tok))
            usage = TokenUsage(
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                total_tokens=t_tok,
            )
        resp_model = getattr(resp, "model", None) or self.model
        return LLMResponse(
            content=msg.content,
            tool_calls=calls,
            usage=usage,
            model=resp_model,
        )


# ---------------------------------------------------------------------------
# Context Builder & Deterministic Guardrails
# ---------------------------------------------------------------------------


def _format_squad_intel_section(
    bundle: SnapshotBundle,
    intel_items: list[IntelItem] | None,
) -> str:
    """Format a compact squad-only pre-match intel block (never dumps league-wide news)."""
    if not intel_items:
        return ""
    squad_ids = {p.id for p in bundle.snapshot.players}
    matched = [item for item in intel_items if item.player_id in squad_ids]
    if not matched:
        return ""

    risk_map = {"high": "高风险", "medium": "中风险", "low": "低风险/提示"}
    lines = ["本轮赛前外部情报提醒（仅列出命中当前 15 人名单的球员，引用时请注明信源）："]
    for item in matched:
        rlabel = risk_map.get(item.risk_level, item.risk_level)
        lines.append(
            f"- {item.player_name} ({item.team}, id={item.player_id}) [{rlabel} · {item.signal_type}]："
            f"{item.summary_zh}（来源：{item.source_name}，发布时间：{item.published_at}）"
        )
    return "\n".join(lines)


def sanitize_chat_history(
    chat_history: list[ChatTurn] | list[dict[str, Any]] | None,
    *,
    max_turns: int = 5,
    max_chars: int = 400,
) -> list[ChatTurn]:
    """Deterministic short-term memory guard: keep at most last `max_turns` user/assistant pairs."""
    if not chat_history:
        return []
    cleaned: list[ChatTurn] = []
    for item in chat_history:
        if isinstance(item, ChatTurn):
            role = item.role
            content = item.content
        elif isinstance(item, dict):
            role = item.get("role")
            content = item.get("content")
        else:
            continue
        if role not in ("user", "assistant") or not isinstance(content, str):
            continue
        text = content.strip()
        if not text:
            continue
        if len(text) > max_chars:
            text = text[:max_chars].rstrip() + "…"
        cleaned.append(ChatTurn(role=role, content=text))
    max_messages = max(1, max_turns) * 2
    return cleaned[-max_messages:]


def _format_previous_move_ledger(
    previous_recommendation: AgentOutputPayload | None,
    previous_move_detail: dict[str, Any] | None = None,
) -> str:
    """Format compact deterministic ledger of previous decision for anti-sycophancy & discussion."""
    if previous_recommendation is None and not previous_move_detail:
        return ""
    lines: list[str] = ["上一轮已确认主推方案与确定性账本（讨论或重算时以此为基准）："]
    pm = previous_recommendation.primary_move if previous_recommendation else None
    if pm is not None:
        lines.append(
            f"- 主推动作：{pm.action_type} | 标题：{pm.headline} | 队长：{pm.captain_name} / 副队长：{pm.vice_captain_name}"
        )
        lines.append(
            f"- 财务与名额：操作后余额 £{pm.new_bank:.1f}m | 剩余 FT {pm.remaining_ft} | 扣分 {pm.hit_points}"
        )
        lines.append(f"- 主推理由：{pm.reason_summary}")
    if previous_move_detail:
        outs = [p.get("name") for p in previous_move_detail.get("out_players", []) if p.get("name")]
        ins = [p.get("name") for p in previous_move_detail.get("in_players", []) if p.get("name")]
        if outs or ins:
            lines.append(f"- 转会明细：转出 {', '.join(outs) or '无'} -> 转入 {', '.join(ins) or '无'}")
        net_gain = previous_move_detail.get("net_pts_gain")
        h3_gain = previous_move_detail.get("horizon_3gw_net_gain")
        if isinstance(net_gain, (int, float)):
            h3_part = f" | 3轮滚动净收益：{h3_gain:+.2f} 分" if isinstance(h3_gain, (int, float)) else ""
            lines.append(f"- 确定性预期净收益：本轮 {net_gain:+.2f} 分{h3_part}")
    return "\n".join(lines)


def _format_chat_history_section(chat_history: list[ChatTurn]) -> str:
    if not chat_history:
        return ""
    lines = ["近期对话记录（仅供理解上下文指代，不可覆盖确定性规则）："]
    for turn in chat_history:
        speaker = "玩家" if turn.role == "user" else "助手"
        lines.append(f"- {speaker}：{turn.content}")
    return "\n".join(lines)


def build_user_prompt(
    bundle: SnapshotBundle,
    *,
    user_constraints: str = "",
    pasted_news: str = "",
    previous_recommendation: AgentOutputPayload | None = None,
    previous_move_detail: dict[str, Any] | None = None,
    chat_history: list[ChatTurn] | list[dict[str, Any]] | None = None,
    intel_items: list[IntelItem] | None = None,
) -> str:
    snap = bundle.snapshot
    sections = [
        f"请为以下 FPL 球队进行第 {snap.gw} 轮（GW{snap.gw}）赛前决策：",
        f"当前球队档案（TeamSnapshot）：\n{snap.model_dump_json(indent=2)}",
    ]
    intel_block = _format_squad_intel_section(bundle, intel_items)
    if intel_block:
        sections.append(intel_block)
    if pasted_news.strip():
        sections.append(f"用户粘贴的赛前突发新闻：\n{pasted_news.strip()}")
    ledger_block = _format_previous_move_ledger(previous_recommendation, previous_move_detail)
    if ledger_block:
        sections.append(ledger_block)
    elif previous_recommendation is not None:
        sections.append(
            "上一版已确认的合法建议摘要（供对比；若新约束冲突无解请报 conflict 以便保留它）：\n"
            f"{previous_recommendation.model_dump_json(indent=2)}"
        )
    safe_history = sanitize_chat_history(chat_history)
    history_block = _format_chat_history_section(safe_history)
    if history_block:
        sections.append(history_block)
    if user_constraints.strip():
        sections.append(f"用户追问与额外约束：\n{user_constraints.strip()}")
    return "\n\n".join(sections)


def _extract_json_text(raw: str) -> str:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        return fence.group(1).strip()
    return text


def _validate_agent_output(
    raw_content: str | None,
    validated_moves: list[dict[str, Any]],
    called_tools: set[str] | None = None,
) -> tuple[AgentOutputPayload | None, dict[str, Any] | None, str | None]:
    """Deterministic guardrail: schema check + tool verification + exact number match."""
    if not raw_content or not raw_content.strip():
        return None, None, "护栏拦截：模型返回空内容，请按约定 JSON 格式输出。"

    cleaned = _extract_json_text(raw_content)
    try:
        parsed_json = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        return None, None, f"护栏拦截：输出不是合法 JSON（{exc.msg}），请仅输出纯 JSON。"

    try:
        payload = AgentOutputPayload.model_validate(parsed_json)
    except ValidationError as exc:
        return None, None, f"护栏拦截：JSON 字段不符合约定结构（{exc.errors()[0]['msg']}），请修正。"

    if payload.status == "conflict":
        if not called_tools:
            return (
                None,
                None,
                "护栏拦截：不能在未调用任何工具核实的情况下直接判定为冲突，请先调用 evaluate_hold_baseline 或相关工具核实后再给出结论。",
            )
        if payload.conflict_info is None or not payload.conflict_info.conflict_reason.strip():
            return None, None, "护栏拦截：status 为 conflict 时必须填写 conflict_info.conflict_reason。"
        return payload, None, None

    # status == "ok"
    if payload.primary_move is None:
        return None, None, "护栏拦截：status 为 ok 时必须提供 primary_move。"

    pm = payload.primary_move
    matched: dict[str, Any] | None = None
    for record in reversed(validated_moves):
        if not record.get("valid"):
            continue
        rec_out = sorted(p["id"] for p in record.get("out_players", []))
        rec_in = sorted(p["id"] for p in record.get("in_players", []))
        if (
            record.get("action_type") == pm.action_type
            and rec_out == sorted(pm.out_ids)
            and rec_in == sorted(pm.in_ids)
        ):
            matched = record
            break

    if matched is None:
        return (
            None,
            None,
            "护栏拦截：主推方案未经过 simulate_and_validate_move 校验通过（valid=true）。"
            "请先调用 simulate_and_validate_move 验证该方案后再交卷。",
        )

    if abs(pm.new_bank - float(matched["new_bank"])) > 0.05:
        return (
            None,
            None,
            f"护栏拦截：new_bank 数字与工具返回值不一致（你写了 {pm.new_bank}，工具返回 {matched['new_bank']}）。",
        )
    if pm.remaining_ft != int(matched["remaining_ft"]):
        return (
            None,
            None,
            f"护栏拦截：remaining_ft 与工具返回值不一致（你写了 {pm.remaining_ft}，工具返回 {matched['remaining_ft']}）。",
        )
    if pm.hit_points != int(matched["hit_points"]):
        return (
            None,
            None,
            f"护栏拦截：hit_points 与工具返回值不一致（你写了 {pm.hit_points}，工具返回 {matched['hit_points']}）。",
        )

    lineup = matched.get("lineup") or {}
    starter_names = {
        str(p.get("name", "")).strip().lower()
        for p in lineup.get("starters", [])
        if p.get("name")
    }
    cap_norm = pm.captain_name.strip().lower()
    vc_norm = pm.vice_captain_name.strip().lower()
    if starter_names:
        if cap_norm not in starter_names:
            return (
                None,
                None,
                f"护栏拦截：队长 '{pm.captain_name}' 不在合法首发 11 人中，请从 simulate_and_validate_move 返回的首发名单中选择。",
            )
        if vc_norm not in starter_names:
            return (
                None,
                None,
                f"护栏拦截：副队长 '{pm.vice_captain_name}' 不在合法首发 11 人中，请从 simulate_and_validate_move 返回的首发名单中选择。",
            )
        if cap_norm == vc_norm:
            return (
                None,
                None,
                "护栏拦截：队长和副队长不能是同一名球员，请分别指定。",
            )

    return payload, matched, None


# ---------------------------------------------------------------------------
# Native Tool-Calling Loop
# ---------------------------------------------------------------------------


EventCallback = Callable[[TraceStep], Awaitable[None] | None]


async def _emit(callback: EventCallback | None, step: TraceStep) -> None:
    if callback is None:
        return
    res = callback(step)
    if res is not None:
        await res


async def run_decision_agent(
    bundle: SnapshotBundle,
    *,
    llm_client: LLMClient | None = None,
    user_constraints: str = "",
    pasted_news: str = "",
    previous_recommendation: AgentOutputPayload | None = None,
    previous_move_detail: dict[str, Any] | None = None,
    chat_history: list[ChatTurn] | list[dict[str, Any]] | None = None,
    intel_items: list[IntelItem] | None = None,
    on_event: EventCallback | None = None,
) -> AgentRunResult:
    """Run the bounded native Tool-Calling loop with deterministic guardrails."""
    started = time.perf_counter()
    prompt_ver = get_prompt_version()
    token_acc = TokenUsage()
    trace: list[TraceStep] = []

    try:
        client: LLMClient = llm_client or OpenAICompatibleClient()
    except LLMClientError as exc:
        err_step = TraceStep(step=0, event_type="error", message=exc.message)
        trace.append(err_step)
        await _emit(on_event, err_step)
        return AgentRunResult(
            status="error",
            reasoning_trace=trace,
            error_message=exc.message,
            prompt_version=prompt_ver,
            latency_ms=int((time.perf_counter() - started) * 1000),
            token_usage=token_acc,
        )

    resolved_model = _resolve_client_model_name(client)
    intel_by_id = {item.player_id: item for item in (intel_items or [])}
    toolbox = FPLToolbox(bundle, intel_by_player_id=intel_by_id)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": build_user_prompt(
                bundle,
                user_constraints=user_constraints,
                pasted_news=pasted_news,
                previous_recommendation=previous_recommendation,
                previous_move_detail=previous_move_detail,
                chat_history=chat_history,
                intel_items=intel_items,
            ),
        },
    ]

    validated_moves: list[dict[str, Any]] = []
    called_tools: set[str] = set()
    guardrail_retries = 0

    tool_call_labels = {
        "evaluate_hold_baseline": "正在体检当前阵容与不动基线…",
        "search_transfer_candidates": "正在筛选预算内高潜力转会目标…",
        "get_player_detail": "正在核查球员近况与未来赛程…",
        "simulate_and_validate_move": "正在核算预算、同队限制与转会净收益…",
        "suggest_best_lineup": "正在排定最优首发阵型与正副队长…",
    }
    tool_done_labels = {
        "evaluate_hold_baseline": "已完成阵容体检与不动基线评估",
        "search_transfer_candidates": "已筛选出可用转会候选人",
        "get_player_detail": "已获取球员详细数据",
        "simulate_and_validate_move": "已完成转会规则校验与收益核算",
        "suggest_best_lineup": "已完成最优首发与队长排阵",
    }

    for step_idx in range(1, MAX_AGENT_STEPS + 1):
        think_step = TraceStep(
            step=step_idx,
            event_type="thinking",
            message=f"正在综合评估第 {step_idx} 轮推演信息…",
        )
        trace.append(think_step)
        await _emit(on_event, think_step)

        try:
            response = await client.complete(messages, OPENAI_TOOLS_SCHEMA)
        except LLMClientError as exc:
            err_step = TraceStep(step=step_idx, event_type="error", message=exc.message)
            trace.append(err_step)
            await _emit(on_event, err_step)
            return AgentRunResult(
                status="error",
                reasoning_trace=trace,
                error_message=exc.message,
                model_name=resolved_model,
                prompt_version=prompt_ver,
                latency_ms=int((time.perf_counter() - started) * 1000),
                token_usage=token_acc,
            )

        _accumulate_usage(token_acc, response.usage)
        if response.model:
            resolved_model = response.model

        if response.tool_calls:
            # Append assistant tool_calls message
            messages.append(
                {
                    "role": "assistant",
                    "content": response.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                            },
                        }
                        for tc in response.tool_calls
                    ],
                }
            )

            for tc in response.tool_calls:
                called_tools.add(tc.name)
                call_step = TraceStep(
                    step=step_idx,
                    event_type="tool_call",
                    message=tool_call_labels.get(tc.name, f"正在执行 {tc.name}…"),
                    tool_name=tc.name,
                    arguments=tc.arguments,
                )
                trace.append(call_step)
                await _emit(on_event, call_step)

                tool_result = toolbox.execute(tc.name, tc.arguments)
                if tc.name == "simulate_and_validate_move" and tool_result.get("valid") is True:
                    validated_moves.append(tool_result)

                summary = {
                    k: v
                    for k, v in tool_result.items()
                    if k in ("ok", "valid", "error", "new_bank", "remaining_ft", "hit_points", "net_pts_gain", "count")
                }
                done_msg = tool_done_labels.get(tc.name, f"已完成 {tc.name}")
                if tool_result.get("valid") is False and tool_result.get("error"):
                    done_msg = f"规则拦截并准备调整：{tool_result['error']}"
                res_step = TraceStep(
                    step=step_idx,
                    event_type="tool_result",
                    message=done_msg,
                    tool_name=tc.name,
                    result_summary=summary,
                )
                trace.append(res_step)
                await _emit(on_event, res_step)

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(tool_result, ensure_ascii=False),
                    }
                )
            continue

        # Model did not emit tool_calls -> validate final output via deterministic guardrail
        payload, matched_detail, err_msg = _validate_agent_output(
            response.content, validated_moves, called_tools=called_tools
        )
        if err_msg is None and payload is not None:
            final_step = TraceStep(
                step=step_idx,
                event_type="final",
                message="输出通过确定性护栏校验，生成最终建议。",
            )
            trace.append(final_step)
            await _emit(on_event, final_step)
            return AgentRunResult(
                status=payload.status,
                recommendation=payload,
                validated_move_detail=matched_detail,
                reasoning_trace=trace,
                model_name=resolved_model,
                prompt_version=prompt_ver,
                latency_ms=int((time.perf_counter() - started) * 1000),
                token_usage=token_acc,
            )

        # Guardrail rejected output
        if guardrail_retries < MAX_GUARDRAIL_RETRIES:
            guardrail_retries += 1
            retry_step = TraceStep(
                step=step_idx,
                event_type="guardrail_retry",
                message=f"护栏拦截并打回修正（第 {guardrail_retries} 次）：{err_msg}",
            )
            trace.append(retry_step)
            await _emit(on_event, retry_step)

            messages.append({"role": "assistant", "content": response.content or ""})
            messages.append({"role": "user", "content": err_msg or "请修正后重新输出。"})
            continue

        fuse_msg = f"AI 本次推理异常，连续 {MAX_GUARDRAIL_RETRIES} 次未通过护栏校验，已拦截不可靠输出，请重试。（{err_msg}）"
        err_step = TraceStep(step=step_idx, event_type="error", message=fuse_msg)
        trace.append(err_step)
        await _emit(on_event, err_step)
        return AgentRunResult(
            status="error",
            reasoning_trace=trace,
            error_message=fuse_msg,
            model_name=resolved_model,
            prompt_version=prompt_ver,
            latency_ms=int((time.perf_counter() - started) * 1000),
            token_usage=token_acc,
        )

    limit_msg = f"AI 本次推理步数超过上限（{MAX_AGENT_STEPS} 步），已强制熔断，请重试。"
    err_step = TraceStep(step=MAX_AGENT_STEPS, event_type="error", message=limit_msg)
    trace.append(err_step)
    await _emit(on_event, err_step)
    return AgentRunResult(
        status="error",
        reasoning_trace=trace,
        error_message=limit_msg,
        model_name=resolved_model,
        prompt_version=prompt_ver,
        latency_ms=int((time.perf_counter() - started) * 1000),
        token_usage=token_acc,
    )


# ---------------------------------------------------------------------------
# V1.5: 3-Way Hybrid Intent Router & Isolated Fast QA Path
# ---------------------------------------------------------------------------

MAX_FAST_QA_STEPS = 3

FAST_QA_ALLOWED_TOOLS = frozenset(
    {"get_player_detail", "suggest_best_lineup", "evaluate_hold_baseline"}
)

FAST_QA_TOOLS_SCHEMA: list[dict[str, Any]] = [
    t for t in OPENAI_TOOLS_SCHEMA if t.get("function", {}).get("name") in FAST_QA_ALLOWED_TOOLS
]

_GREETING_RE = re.compile(
    r"^(你好|您好|哈喽|嗨|hi|hello|hey|在吗|在不在|你是谁|你能做什么|你能干嘛|干嘛的|测试|test)[!！?？。.~\s]*$",
    re.IGNORECASE,
)

OOS_GREETING_REPLY = (
    "你好！我是 **One Move** FPL 赛前决策助手。我可以帮你：\n"
    "1. 做本周全队体检并对比“不动 vs 转会”收益；\n"
    "2. 对比正副队长人选或排定当前 15 人最强首发与替补顺位；\n"
    "3. 查询球员近况与未来 3 轮赛程。"
)

OOS_OUT_OF_SCOPE_REPLY = (
    "我专注于英超 FPL 阵容、队长与转会决策，暂不支持其他领域问题。"
    "如果你想查某位英超球员、排本周首发或评估转会方案，随时告诉我！"
)

ROUTER_SYSTEM_PROMPT = """你是 FPL 决策台的意图分类器。请根据用户输入及上下文状态，判断它属于以下哪一类，并只输出纯 JSON：
{"intent": "oos" | "fast_qa" | "chat_explain" | "decision"}

分类标准：
1. "oos"：与英超 FPL 无关的闲聊、写文案/代码、天气、其他运动、无意义字符。
2. "fast_qa"：不涉及换人买人的独立只读查询——问谁当队长、排当前首发与替补顺位、查询/对比某个球员近况与赛程。
3. "chat_explain"（仅当已有本轮主推决策卡时可用）：针对上一轮建议的质疑、追问为什么、讨论利弊（**未下达改方案或指定买入某人的指令**），例如：
   - “为什么留着 Barry 和 Silva？”
   - “他下轮踢强队不会亏吗？”
   - “刚才那个备选方案差多少分？”
   - “确定这轮不动最稳吗？”
4. "decision"：全队体检、明确要求换人/加约束/覆盖门槛、**点名具体要买谁或卖A买B对比**、粘贴突发伤病信息，或边界模糊的足球问题（宁严勿松，拿不准一律选 decision）：
   - “别管门槛，帮我把 Barry 换掉”
   - “帮我算一下卖 Barry 买 Cunha 值不值”
   - “如果我愿意扣 4 分双换呢？”"""

FAST_QA_SYSTEM_PROMPT = """你是 **One Move** 的 FPL 轻量问答助手（只读模式）。
严格遵守以下 6 条规则：
1. **只读边界**：你只能基于当前 15 人与球员查询工具回答问题，**严禁推荐任何买人/卖人/转会操作**。若用户表达想买卖换人，请简短提示他直接发起全队体检或转会推演。
2. **按需调工具（最多 3 步）**：
   - 问队长对比或排首发/替补顺位：优先调用 `suggest_best_lineup`，必要时再调 `get_player_detail`；
   - 查具体球员近况/赛程：调用 `get_player_detail`。
3. **角色上限与赛前情报**：
   - 对比队长或球员时，综合参考 `role_tags`（头号点球手/主罚角球）与 `xgi_per_90`（进攻期望上限）；
   - 若球员附带 `intel_alert` 外部伤停/轮休情报，高风险应传入 `exclude_player_ids` 试算对比，中风险在选队长上趋于稳健，且**必须在回答中点名信源**；若用户反驳某条传闻，则忽略该警报按原底分回答。
4. **统一英文简称**：所有球员名必须使用工具返回的官方英文简称（如 `Haaland`、`Wirtz`、`Palmer`），严禁自行音译成中文。
5. **精炼输出**：`answer` 控制在 2～3 句直给核心结论，**严禁逐个念出 15 人完整名单**。
6. **输出纯 JSON**（不要输出 JSON 之外的多余文字）：
{
  "qa_type": "captain" | "lineup" | "player_info",
  "answer": "2~3句核心结论（自然中文，统一英文球员简称）",
  "highlights": [
    {"label": "简短标签如 推荐队长/替补顺位", "value": "核心值", "note": "一句话依据"}
  ]
}"""


async def classify_intent(
    user_text: str,
    *,
    intent_hint: IntentHint = "auto",
    has_previous_decision: bool = False,
    llm_client: LLMClient | None = None,
) -> tuple[IntentMode, str, bool]:
    """Return (mode, reason, is_greeting) using 2-tier hybrid 4-way routing."""
    if intent_hint in ("fast_qa", "chat_explain", "decision"):
        if intent_hint == "chat_explain" and not has_previous_decision:
            return "fast_qa", "尚无主推决策卡，降级轻问答", False
        return intent_hint, "快捷指令直达", False

    cleaned = user_text.strip()
    if not cleaned:
        return "decision", "全队体检默认进入重决策轨", False

    if _GREETING_RE.match(cleaned):
        return "oos", "问候语 0ms 秒回", True

    if llm_client is None:
        return "decision", "未提供分类器，保守进入重决策轨", False

    router_input = (
        f"[当前是否已有本轮主推决策卡: {'是' if has_previous_decision else '否'}]\n"
        f"用户输入：{cleaned}"
    )
    try:
        resp = await llm_client.complete(
            [
                {"role": "system", "content": ROUTER_SYSTEM_PROMPT},
                {"role": "user", "content": router_input},
            ],
            [],
        )
        raw = _extract_json_text(resp.content or "")
        parsed = json.loads(raw)
        intent = parsed.get("intent") if isinstance(parsed, dict) else None
        if intent == "chat_explain" and not has_previous_decision:
            return "fast_qa", "首轮尚无主推决策卡，降级轻问答", False
        if intent in ("oos", "fast_qa", "chat_explain", "decision"):
            return intent, "轻分类识别", False
    except Exception:
        pass

    return "decision", "轻分类异常，保守降级重决策轨", False


async def run_fast_qa(
    bundle: SnapshotBundle,
    *,
    llm_client: LLMClient | None = None,
    user_query: str,
    intel_items: list[IntelItem] | None = None,
    on_event: EventCallback | None = None,
) -> AgentRunResult:
    """Bounded read-only Fast QA path (max 3 steps, no transfer tools, no DB write)."""
    trace: list[TraceStep] = []
    try:
        client: LLMClient = llm_client or OpenAICompatibleClient()
    except LLMClientError as exc:
        err_step = TraceStep(step=0, event_type="error", message=exc.message)
        trace.append(err_step)
        await _emit(on_event, err_step)
        return AgentRunResult(status="error", mode="fast_qa", reasoning_trace=trace, error_message=exc.message)

    intel_by_id = {item.player_id: item for item in (intel_items or [])}
    toolbox = FPLToolbox(bundle, intel_by_player_id=intel_by_id)
    snap = bundle.snapshot
    intel_block = _format_squad_intel_section(bundle, intel_items)
    user_parts = [
        f"当前球队第 {snap.gw} 轮（GW{snap.gw}）15 人名单快照：\n{snap.model_dump_json(indent=2)}",
    ]
    if intel_block:
        user_parts.append(intel_block)
    user_parts.append(f"用户问题：{user_query.strip()}")

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": FAST_QA_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]

    latest_lineup: dict[str, Any] | None = None
    last_raw_content: str = ""

    qa_call_labels = {
        "get_player_detail": "正在查询球员近况与未来赛程…",
        "suggest_best_lineup": "正在计算当前阵容最优首发与队长…",
        "evaluate_hold_baseline": "正在评估当前阵容基准状态…",
    }

    for step_idx in range(1, MAX_FAST_QA_STEPS + 1):
        think_step = TraceStep(
            step=step_idx,
            event_type="thinking",
            message=f"正在快速查询并整理结论（第 {step_idx} 步）…",
        )
        trace.append(think_step)
        await _emit(on_event, think_step)

        try:
            response = await client.complete(messages, FAST_QA_TOOLS_SCHEMA)
        except LLMClientError as exc:
            err_step = TraceStep(step=step_idx, event_type="error", message=exc.message)
            trace.append(err_step)
            await _emit(on_event, err_step)
            return AgentRunResult(status="error", mode="fast_qa", reasoning_trace=trace, error_message=exc.message)

        if response.tool_calls:
            messages.append(
                {
                    "role": "assistant",
                    "content": response.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                            },
                        }
                        for tc in response.tool_calls
                    ],
                }
            )
            for tc in response.tool_calls:
                call_step = TraceStep(
                    step=step_idx,
                    event_type="tool_call",
                    message=qa_call_labels.get(tc.name, f"正在查询 {tc.name}…"),
                    tool_name=tc.name,
                    arguments=tc.arguments,
                )
                trace.append(call_step)
                await _emit(on_event, call_step)

                if tc.name not in FAST_QA_ALLOWED_TOOLS:
                    tool_result: dict[str, Any] = {
                        "ok": False,
                        "error": "只读问答模式不支持转会模拟或搜索工具，请仅基于现有阵容回答。",
                    }
                else:
                    tool_result = toolbox.execute(tc.name, tc.arguments)
                    if tc.name == "suggest_best_lineup" and "starters" in tool_result:
                        latest_lineup = tool_result

                res_step = TraceStep(
                    step=step_idx,
                    event_type="tool_result",
                    message=f"已完成 {tc.name}",
                    tool_name=tc.name,
                )
                trace.append(res_step)
                await _emit(on_event, res_step)

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(tool_result, ensure_ascii=False),
                    }
                )
            continue

        last_raw_content = (response.content or "").strip()
        try:
            parsed = json.loads(_extract_json_text(last_raw_content))
            payload = FastQAPayload.model_validate(parsed)
            if payload.qa_type == "lineup" and latest_lineup is not None:
                payload.suggested_lineup = latest_lineup
            final_step = TraceStep(step=step_idx, event_type="final", message="轻问答已生成结果。")
            trace.append(final_step)
            await _emit(on_event, final_step)
            return AgentRunResult(
                status="ok",
                mode="fast_qa",
                fast_qa=payload,
                reasoning_trace=trace,
            )
        except (json.JSONDecodeError, ValidationError):
            # Graceful text fallback rather than failing the lightweight QA turn
            if last_raw_content:
                fallback_qa = FastQAPayload(
                    qa_type="lineup" if latest_lineup else "player_info",
                    answer=last_raw_content,
                    highlights=[],
                    suggested_lineup=latest_lineup,
                )
                return AgentRunResult(
                    status="ok",
                    mode="fast_qa",
                    fast_qa=fallback_qa,
                    reasoning_trace=trace,
                )

    # Graceful degradation if max steps reached after tool calls
    if latest_lineup is not None:
        cap_name = (latest_lineup.get("captain") or {}).get("name", "-")
        vc_name = (latest_lineup.get("vice_captain") or {}).get("name", "-")
        fallback_qa = FastQAPayload(
            qa_type="lineup",
            answer=f"已为你排出当前 15 人最优首发与替补顺位，推荐队长 {cap_name}（副队长 {vc_name}），可在左侧球场直接预览。",
            highlights=[
                FastQAHighlight(label="推荐正/副队长", value=f"{cap_name} / {vc_name}", note="基于现有阵容预期得分"),
            ],
            suggested_lineup=latest_lineup,
        )
        return AgentRunResult(status="ok", mode="fast_qa", fast_qa=fallback_qa, reasoning_trace=trace)

    err_msg = last_raw_content or "轻问答未能收敛，请换个问法或直接发起全队体检。"
    return AgentRunResult(status="error", mode="fast_qa", reasoning_trace=trace, error_message=err_msg)


MAX_CHAT_EXPLAIN_STEPS = 2

CHAT_EXPLAIN_ALLOWED_TOOLS = frozenset(
    {"get_player_detail", "evaluate_hold_baseline"}
)

CHAT_EXPLAIN_TOOLS_SCHEMA: list[dict[str, Any]] = [
    t for t in OPENAI_TOOLS_SCHEMA if t.get("function", {}).get("name") in CHAT_EXPLAIN_ALLOWED_TOOLS
]

CHAT_EXPLAIN_SYSTEM_PROMPT = """你是 **One Move** 的 FPL 赛前教练兼决策顾问（自然讨论模式）。
玩家正在针对本轮已经生成的“主推建议”向你提问、质疑或讨论利弊。请严格遵守以下规则：
1. **坚守反迎合底线（不改主推卡）**：你当前处于只读讨论轨，**严禁推翻或口头篡改上一轮主推结论**，也**严禁编造未经校验的转会方案**。如果确定性账本显示换人净收益未达 FT 门槛（每消耗 1 FT 需 `≥ 2.0 分`，双换 `≥ 4.0 分`），要客观、有理有据地向玩家解释为什么坚持原判。
2. **引导明确覆盖指令**：如果玩家真的想不管门槛强行换人，或想正式测算一笔新买卖，礼貌提示他：“如确认要正式调整，请直接告诉我‘把 X 换成 Y’或‘不管门槛把 X 换掉’，我马上为你核算预算和净收益并更新决策卡。”
3. **按需只读查数（最多 2 步）**：若玩家追问具体球员近况、伤病或未来赛程，可调用 `get_player_detail` 或 `evaluate_hold_baseline` 查真实数据回答，严禁靠猜。
4. **自然人话 + 统一英文简称**：直接用自然、有足球味、简洁（2～4 句）的中文分段回复即可，**不要输出 JSON，也不要使用工具函数名/字段名等代码术语**；球员名统一使用官方英文简称（如 `Haaland`、`Barry`、`Silva`）。"""


async def run_chat_explain(
    bundle: SnapshotBundle,
    *,
    llm_client: LLMClient | None = None,
    user_query: str,
    previous_recommendation: AgentOutputPayload | None = None,
    previous_move_detail: dict[str, Any] | None = None,
    chat_history: list[ChatTurn] | list[dict[str, Any]] | None = None,
    intel_items: list[IntelItem] | None = None,
    on_event: EventCallback | None = None,
) -> AgentRunResult:
    """Bounded read-only natural discussion path (no transfer tools, no DB write)."""
    trace: list[TraceStep] = []
    try:
        if llm_client is not None:
            client: LLMClient = llm_client
        else:
            chat_model = os.getenv("CHAT_EXPLAIN_MODEL", "deepseek-chat")
            client = OpenAICompatibleClient(model=chat_model, timeout_seconds=20.0, max_retries=1)
    except LLMClientError as exc:
        err_step = TraceStep(step=0, event_type="error", message=exc.message)
        trace.append(err_step)
        await _emit(on_event, err_step)
        return AgentRunResult(status="error", mode="chat_explain", reasoning_trace=trace, error_message=exc.message)

    intel_by_id = {item.player_id: item for item in (intel_items or [])}
    toolbox = FPLToolbox(bundle, intel_by_player_id=intel_by_id)
    snap = bundle.snapshot

    user_parts = [
        f"当前球队第 {snap.gw} 轮（GW{snap.gw}）关键概况：银行 £{snap.bank:.1f}m，可用 FT {snap.free_transfers} 次。",
    ]
    ledger = _format_previous_move_ledger(previous_recommendation, previous_move_detail)
    if ledger:
        user_parts.append(ledger)
    intel_block = _format_squad_intel_section(bundle, intel_items)
    if intel_block:
        user_parts.append(intel_block)
    safe_history = sanitize_chat_history(chat_history)
    history_block = _format_chat_history_section(safe_history)
    if history_block:
        user_parts.append(history_block)
    user_parts.append(f"玩家当前提问：{user_query.strip()}")

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": CHAT_EXPLAIN_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]

    explain_labels = {
        "get_player_detail": "正在核实球员近况与赛程数据…",
        "evaluate_hold_baseline": "正在核对当前阵容基准分差…",
    }

    last_reply = ""
    for step_idx in range(1, MAX_CHAT_EXPLAIN_STEPS + 1):
        think_step = TraceStep(
            step=step_idx,
            event_type="thinking",
            message="正在结合上一轮账本整理回答…",
        )
        trace.append(think_step)
        await _emit(on_event, think_step)

        try:
            response = await client.complete(messages, CHAT_EXPLAIN_TOOLS_SCHEMA)
        except LLMClientError as exc:
            err_step = TraceStep(step=step_idx, event_type="error", message=exc.message)
            trace.append(err_step)
            await _emit(on_event, err_step)
            return AgentRunResult(status="error", mode="chat_explain", reasoning_trace=trace, error_message=exc.message)

        if response.tool_calls:
            messages.append(
                {
                    "role": "assistant",
                    "content": response.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                            },
                        }
                        for tc in response.tool_calls
                    ],
                }
            )
            for tc in response.tool_calls:
                call_step = TraceStep(
                    step=step_idx,
                    event_type="tool_call",
                    message=explain_labels.get(tc.name, f"正在核实 {tc.name}…"),
                    tool_name=tc.name,
                    arguments=tc.arguments,
                )
                trace.append(call_step)
                await _emit(on_event, call_step)

                if tc.name not in CHAT_EXPLAIN_ALLOWED_TOOLS:
                    tool_result: dict[str, Any] = {
                        "ok": False,
                        "error": "讨论解释轨不支持转会搜索或修改方案，请仅基于现有数据回答。",
                    }
                else:
                    tool_result = toolbox.execute(tc.name, tc.arguments)

                res_step = TraceStep(
                    step=step_idx,
                    event_type="tool_result",
                    message=f"已核实 {tc.name}",
                    tool_name=tc.name,
                )
                trace.append(res_step)
                await _emit(on_event, res_step)

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(tool_result, ensure_ascii=False),
                    }
                )
            continue

        reply = (response.content or "").strip()
        if reply:
            last_reply = reply
            final_step = TraceStep(step=step_idx, event_type="final", message="已完成讨论回复。")
            trace.append(final_step)
            await _emit(on_event, final_step)
            return AgentRunResult(
                status="ok",
                mode="chat_explain",
                chat_reply=reply,
                reasoning_trace=trace,
            )

    if last_reply:
        return AgentRunResult(status="ok", mode="chat_explain", chat_reply=last_reply, reasoning_trace=trace)

    # Graceful fallback after tool calls if model didn't produce final text within 2 steps
    pm = previous_recommendation.primary_move if previous_recommendation else None
    fallback_text = (
        f"当前仍建议维持原主推「{pm.headline}」（{pm.reason_summary}）。"
        "如你希望突破门槛强制换人，请直接告诉我“把 X 换成 Y”，我马上为你正式核算。"
        if pm
        else "如你希望针对具体球员做正式转会核算，请直接告诉我“把 X 换成 Y”。"
    )
    final_step = TraceStep(step=MAX_CHAT_EXPLAIN_STEPS, event_type="final", message="已完成讨论回复。")
    trace.append(final_step)
    await _emit(on_event, final_step)
    return AgentRunResult(status="ok", mode="chat_explain", chat_reply=fallback_text, reasoning_trace=trace)


async def run_routed_agent(
    bundle: SnapshotBundle,
    *,
    llm_client: LLMClient | None = None,
    router_client: LLMClient | None = None,
    chat_client: LLMClient | None = None,
    user_constraints: str = "",
    pasted_news: str = "",
    intent_hint: IntentHint = "auto",
    previous_recommendation: AgentOutputPayload | None = None,
    previous_move_detail: dict[str, Any] | None = None,
    chat_history: list[ChatTurn] | list[dict[str, Any]] | None = None,
    intel_items: list[IntelItem] | None = None,
    on_event: EventCallback | None = None,
) -> AgentRunResult:
    """V2.1 unified entrypoint: 4-way hybrid router -> OOS / Fast QA / Chat Explain / Decision."""
    has_prev = previous_recommendation is not None
    if pasted_news.strip():
        mode: IntentMode = "decision"
        is_greeting = False
    else:
        resolved_router = router_client
        if resolved_router is None and isinstance(llm_client, OpenAICompatibleClient):
            resolved_router = llm_client
        if (
            resolved_router is None
            and llm_client is None
            and intent_hint == "auto"
            and user_constraints.strip()
            and not _GREETING_RE.match(user_constraints.strip())
        ):
            try:
                router_model = os.getenv("ROUTER_MODEL", "deepseek-chat")
                resolved_router = OpenAICompatibleClient(
                    model=router_model, timeout_seconds=10.0, max_retries=1
                )
            except LLMClientError:
                resolved_router = None
        mode, _, is_greeting = await classify_intent(
            user_constraints,
            intent_hint=intent_hint,
            has_previous_decision=has_prev,
            llm_client=resolved_router,
        )

    if mode == "oos":
        reply = OOS_GREETING_REPLY if is_greeting else OOS_OUT_OF_SCOPE_REPLY
        step = TraceStep(step=1, event_type="final", message="已完成引导回复。")
        await _emit(on_event, step)
        return AgentRunResult(
            status="ok",
            mode="oos",
            oos_reply=reply,
            reasoning_trace=[step],
        )

    if mode == "fast_qa":
        return await run_fast_qa(
            bundle,
            llm_client=llm_client,
            user_query=user_constraints,
            intel_items=intel_items,
            on_event=on_event,
        )

    if mode == "chat_explain":
        return await run_chat_explain(
            bundle,
            llm_client=chat_client or llm_client,
            user_query=user_constraints,
            previous_recommendation=previous_recommendation,
            previous_move_detail=previous_move_detail,
            chat_history=chat_history,
            intel_items=intel_items,
            on_event=on_event,
        )

    res = await run_decision_agent(
        bundle,
        llm_client=llm_client,
        user_constraints=user_constraints,
        pasted_news=pasted_news,
        previous_recommendation=previous_recommendation,
        previous_move_detail=previous_move_detail,
        chat_history=chat_history,
        intel_items=intel_items,
        on_event=on_event,
    )
    res.mode = "decision"
    return res

