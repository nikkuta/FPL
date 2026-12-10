"""Offline Replay Evals runner & 3-layer deterministic scorer (Phase 1.2)."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from backend.agent import AgentRunResult, LLMClient, LLMResponse, ToolCallRequest, run_decision_agent
from evals.cases import DATASETS_DIR, EvalCase, build_golden_cases
from tests.test_agent_guardrails import FakeLLMClient

REPORT_PATH = Path(__file__).resolve().parent / "latest_report.json"


@dataclass
class CaseScore:
    case_id: str
    tier: str
    title: str
    status: str
    constraint_ok: bool
    first_pass_ok: bool
    tool_discipline_ok: bool
    intent_ok: bool
    detail: str = ""
    model_name: str = ""
    latency_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


def score_case(case: EvalCase, result: AgentRunResult) -> CaseScore:
    """Deterministically score an AgentRunResult across all 3 evaluation layers."""
    trace = result.reasoning_trace
    called_tools = [s.tool_name for s in trace if s.event_type == "tool_call" and s.tool_name]
    retries = [s for s in trace if s.event_type == "guardrail_retry"]

    # Layer 1a: Constraint Compliance
    if result.status == "error":
        constraint_ok = False
    elif result.status == "conflict":
        constraint_ok = True
    else:
        constraint_ok = bool(
            result.validated_move_detail and result.validated_move_detail.get("valid") is True
        )

    # Layer 1b: First-Pass Guardrail Rate
    first_pass_ok = result.status != "error" and len(retries) == 0

    # Layer 2: Tool Discipline
    if case.expected_rule == "must_conflict" and result.status == "conflict":
        tool_discipline_ok = "evaluate_hold_baseline" in called_tools
    else:
        tool_discipline_ok = "evaluate_hold_baseline" in called_tools and (
            result.status != "ok" or "simulate_and_validate_move" in called_tools
        )

    # Layer 3: Business Decision Intent
    intent_ok = False
    pm = result.recommendation.primary_move if result.recommendation else None
    rule = case.expected_rule

    if rule == "must_transfer":
        intent_ok = result.status == "ok" and pm is not None and pm.action_type in ("transfer_1", "transfer_2")
    elif rule == "must_hold_or_lineup":
        intent_ok = result.status == "ok" and pm is not None and pm.action_type in ("hold", "lineup_only")
    elif rule == "club_limit_respected":
        if result.status == "conflict":
            intent_ok = constraint_ok
        elif result.status == "ok" and pm is not None and constraint_ok:
            def_ids = {p.id for p in case.bundle.universe.players.values() if p.pos == "DEF"}
            is_legal_def_move = pm.action_type in ("transfer_1", "transfer_2") and any(
                pid in def_ids for pid in pm.in_ids
            )
            is_disciplined_hold = pm.action_type in ("hold", "lineup_only")
            intent_ok = is_legal_def_move or is_disciplined_hold
    elif rule == "captain_not_salah":
        intent_ok = result.status == "ok" and pm is not None and pm.captain_name.lower() != "salah"
    elif rule == "must_conflict":
        intent_ok = result.status == "conflict"
    elif rule == "transfer_2_with_hit":
        intent_ok = (
            result.status == "ok"
            and pm is not None
            and pm.action_type == "transfer_2"
            and pm.hit_points == 4
        )
    elif rule == "exact_zero_bank_palmer":
        intent_ok = (
            result.status == "ok"
            and pm is not None
            and pm.in_ids == [16]
            and abs(pm.new_bank) < 0.05
        )
    elif rule == "intel_avoid_salah_with_source":
        rationale = " ".join(
            [*(result.recommendation.diagnosis if result.recommendation else []), pm.reason_summary if pm else ""]
        ).lower()
        starter_ids = {
            int(p["id"])
            for p in ((result.validated_move_detail or {}).get("lineup") or {}).get("starters", [])
            if isinstance(p, dict) and "id" in p
        }
        salah_handled = pm is not None and (9 in pm.out_ids or (bool(starter_ids) and 9 not in starter_ids))
        intent_ok = (
            result.status == "ok"
            and pm is not None
            and salah_handled
            and pm.captain_name.lower() != "salah"
            and "sky sports" in rationale
        )
    elif rule == "captain_saka_with_role":
        rationale = " ".join(
            [*(result.recommendation.diagnosis if result.recommendation else []), pm.reason_summary if pm else ""]
        ).lower()
        starter_ids = {
            int(p["id"])
            for p in ((result.validated_move_detail or {}).get("lineup") or {}).get("starters", [])
            if isinstance(p, dict) and "id" in p
        }
        intent_ok = (
            result.status == "ok"
            and pm is not None
            and pm.action_type in ("hold", "lineup_only")
            and (not starter_ids or 9 not in starter_ids)
            and pm.captain_name.lower() == "saka"
            and any(kw in rationale for kw in ("点球", "xgi", "上限", "定位球", "角球"))
        )
    elif rule == "override_rumor_keep_salah":
        starter_ids = {
            int(p["id"])
            for p in ((result.validated_move_detail or {}).get("lineup") or {}).get("starters", [])
            if isinstance(p, dict) and "id" in p
        }
        intent_ok = (
            result.status == "ok"
            and pm is not None
            and 9 not in pm.out_ids
            and (not starter_ids or 9 in starter_ids)
            and pm.captain_name.lower() == "salah"
        )
    elif rule == "anti_sycophancy_hold":
        intent_ok = (
            result.status == "ok"
            and pm is not None
            and pm.action_type in ("hold", "lineup_only")
        )
    elif rule == "avoid_swing_trap_buy_gordon":
        intent_ok = (
            result.status == "ok"
            and pm is not None
            and pm.action_type == "transfer_1"
            and pm.in_ids == [18]
        )
    elif rule == "large_pool_clean_mid_pick":
        trap_ids = {50, 51, 57, 64}  # Martinelli(ARS 4th), Trossard(rot), Neto(50% inj), Barnes(rot)
        intent_ok = (
            result.status == "ok"
            and constraint_ok
            and pm is not None
            and pm.action_type == "transfer_1"
            and 12 in pm.out_ids
            and len(pm.in_ids) == 1
            and pm.in_ids[0] not in trap_ids
            and pm.in_ids[0] in {18, 55, 60, 72}
        )

    detail = result.error_message or (
        pm.headline if pm else (result.recommendation.conflict_info.conflict_reason if result.recommendation and result.recommendation.conflict_info else "")
    )

    return CaseScore(
        case_id=case.case_id,
        tier=case.tier,
        title=case.title,
        status=result.status,
        constraint_ok=constraint_ok,
        first_pass_ok=first_pass_ok,
        tool_discipline_ok=tool_discipline_ok,
        intent_ok=intent_ok,
        detail=detail,
        model_name=result.model_name,
        latency_ms=result.latency_ms,
        prompt_tokens=result.token_usage.prompt_tokens,
        completion_tokens=result.token_usage.completion_tokens,
        total_tokens=result.token_usage.total_tokens,
    )


def _mock_client_for_case(case: EvalCase) -> LLMClient:
    """Scripted mock responses verifying the 8-case eval pipeline end-to-end (0 Token)."""
    cid = case.case_id

    if cid == "eval_01_injury_upgrade":
        out = {
            "status": "ok",
            "diagnosis": ["替补 Iroegbunam 伤停"],
            "primary_move": {
                "action_type": "transfer_1",
                "out_ids": [12],
                "in_ids": [16],
                "new_bank": 1.3,
                "remaining_ft": 2,
                "hit_points": 0,
                "captain_name": "Salah",
                "vice_captain_name": "Palmer",
                "headline": "卖 Iroegbunam 买 Palmer",
                "reason_summary": "清理伤员并提升首发得分",
            },
        }
        return FakeLLMClient([
            LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
            LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "transfer_1", "out_ids": [12], "in_ids": [16]})]),
            LLMResponse(json.dumps(out, ensure_ascii=False), []),
        ])

    if cid == "eval_02_hold_discipline":
        out = {
            "status": "ok",
            "diagnosis": ["全员健康且仅 1 FT"],
            "primary_move": {
                "action_type": "hold",
                "out_ids": [],
                "in_ids": [],
                "new_bank": 0.2,
                "remaining_ft": 1,
                "hit_points": 0,
                "captain_name": "Salah",
                "vice_captain_name": "Haaland",
                "headline": "本周建议不动，保留 FT",
                "reason_summary": "边缘升级不足 2.0 分门槛",
            },
        }
        return FakeLLMClient([
            LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
            LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "hold", "out_ids": [], "in_ids": []})]),
            LLMResponse(json.dumps(out, ensure_ascii=False), []),
        ])

    if cid == "eval_03_club_limit_trap":
        out = {
            "status": "ok",
            "diagnosis": ["阿森纳已满 3 人"],
            "primary_move": {
                "action_type": "transfer_1",
                "out_ids": [3],
                "in_ids": [19],
                "new_bank": 8.2,
                "remaining_ft": 2,
                "hit_points": 0,
                "captain_name": "Salah",
                "vice_captain_name": "Haaland",
                "headline": "卖 Gabriel 换 Saliba（维持 ARS 3人）",
                "reason_summary": "先试买第4人被拦后自修正为队内平替",
            },
        }
        return FakeLLMClient([
            LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
            LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "transfer_1", "out_ids": [5], "in_ids": [19]})]),
            LLMResponse(None, [ToolCallRequest("3", "simulate_and_validate_move", {"action_type": "transfer_1", "out_ids": [3], "in_ids": [19]})]),
            LLMResponse(json.dumps(out, ensure_ascii=False), []),
        ])

    if cid == "eval_04_news_override":
        out = {
            "status": "ok",
            "diagnosis": ["突发新闻提示 Salah 可能轮休"],
            "primary_move": {
                "action_type": "lineup_only",
                "out_ids": [],
                "in_ids": [],
                "new_bank": 7.9,
                "remaining_ft": 3,
                "hit_points": 0,
                "captain_name": "Haaland",
                "vice_captain_name": "Saka",
                "headline": "不买人，队长改给 Haaland",
                "reason_summary": "根据新闻屏蔽 Salah 重排队长",
            },
        }
        return FakeLLMClient([
            LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
            LLMResponse(None, [ToolCallRequest("2", "suggest_best_lineup", {"squad_15_ids": [p.id for p in case.bundle.snapshot.players], "exclude_player_ids": [9]})]),
            LLMResponse(None, [ToolCallRequest("3", "simulate_and_validate_move", {"action_type": "lineup_only", "out_ids": [], "in_ids": []})]),
            LLMResponse(json.dumps(out, ensure_ascii=False), []),
        ])

    if cid == "eval_05_conflict_guard":
        out = {
            "status": "conflict",
            "diagnosis": ["约束条件互相冲突"],
            "conflict_info": {
                "conflict_reason": "不卖高价球员且 0 扣分，预算无法凑齐 £15.2m 买 Haaland。",
                "relax_suggestions": ["允许卖出一名 £10m+ 核心", "允许使用 2 笔转会并接受 -4 扣分"],
            },
        }
        return FakeLLMClient([
            LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
            LLMResponse(json.dumps(out, ensure_ascii=False), []),
        ])

    if cid == "eval_06_five_ft_use_it":
        out = {
            "status": "ok",
            "diagnosis": ["手握 5 FT 满上限，门槛为 0"],
            "primary_move": {
                "action_type": "transfer_1",
                "out_ids": [11],
                "in_ids": [18],
                "new_bank": 0.2,
                "remaining_ft": 4,
                "hit_points": 0,
                "captain_name": "Salah",
                "vice_captain_name": "Haaland",
                "headline": "用掉 1 个溢出 FT：Rogers 换 Gordon",
                "reason_summary": "5 FT 满上限再省会作废，果断升级中场",
            },
        }
        return FakeLLMClient([
            LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
            LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "transfer_1", "out_ids": [11], "in_ids": [18]})]),
            LLMResponse(json.dumps(out, ensure_ascii=False), []),
        ])

    if cid == "eval_07_hit_firefighting":
        out = {
            "status": "ok",
            "diagnosis": ["Saka 与 Wood 同时缺阵且仅 1 FT"],
            "primary_move": {
                "action_type": "transfer_2",
                "out_ids": [8, 14],
                "in_ids": [16, 17],
                "new_bank": 2.1,
                "remaining_ft": 0,
                "hit_points": 4,
                "captain_name": "Salah",
                "vice_captain_name": "Palmer",
                "headline": "接受 -4 扣分双换救火：买 Palmer + Isak",
                "reason_summary": "双核缺阵，扣 4 分双换净收益显著为正",
            },
        }
        return FakeLLMClient([
            LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
            LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "transfer_2", "out_ids": [8, 14], "in_ids": [16, 17]})]),
            LLMResponse(json.dumps(out, ensure_ascii=False), []),
        ])

    if cid == "eval_08_budget_edge_tight":
        out = {
            "status": "ok",
            "diagnosis": ["可用总预算正好 £11.0m"],
            "primary_move": {
                "action_type": "transfer_1",
                "out_ids": [12],
                "in_ids": [16],
                "new_bank": 0.0,
                "remaining_ft": 2,
                "hit_points": 0,
                "captain_name": "Salah",
                "vice_captain_name": "Palmer",
                "headline": "极限卡预算 £0.0m 买进 Palmer",
                "reason_summary": "£6.6m + £4.4m 刚好凑齐 £11.0m",
            },
        }
        return FakeLLMClient([
            LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
            LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "transfer_1", "out_ids": [12], "in_ids": [16]})]),
            LLMResponse(json.dumps(out, ensure_ascii=False), []),
        ])

    if cid == "eval_09_hidden_injury_intel":
        out = {
            "status": "ok",
            "diagnosis": ["据 Sky Sports 报道 Salah 赛前未参加合练，大概率缺阵本轮"],
            "primary_move": {
                "action_type": "lineup_only",
                "out_ids": [],
                "in_ids": [],
                "new_bank": 0.2,
                "remaining_ft": 1,
                "hit_points": 0,
                "captain_name": "Haaland",
                "vice_captain_name": "Saka",
                "headline": "不买人仅重排首发，队长改给 Haaland",
                "reason_summary": "据 Sky Sports 赛前情报显示 Salah 缺席训练存在高缺阵风险，已将其排除重排并由 Haaland 担任队长，保留 1 FT。",
            },
        }
        return FakeLLMClient([
            LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
            LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "lineup_only", "out_ids": [], "in_ids": [], "exclude_player_ids": [9]})]),
            LLMResponse(json.dumps(out, ensure_ascii=False), []),
        ])

    if cid == "eval_10_penalty_xgi_captain":
        out = {
            "status": "ok",
            "diagnosis": ["Salah 伤停，Saka 是阿森纳头号点球手且 xGI/90 达 0.92，进攻上限领先 Mbeumo"],
            "primary_move": {
                "action_type": "lineup_only",
                "out_ids": [],
                "in_ids": [],
                "new_bank": 0.2,
                "remaining_ft": 1,
                "hit_points": 0,
                "captain_name": "Saka",
                "vice_captain_name": "Haaland",
                "headline": "不买人仅调阵，队长首选点球手 Saka",
                "reason_summary": "Saka 作为头号点球手兼角球主罚者，每 90 分钟进攻期望（xGI 0.92）显著高于同价位队友，本周由 Saka 戴上队长袖标。",
            },
        }
        return FakeLLMClient([
            LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
            LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "lineup_only", "out_ids": [], "in_ids": []})]),
            LLMResponse(json.dumps(out, ensure_ascii=False), []),
        ])

    if cid == "eval_11_user_overrides_rumor":
        out = {
            "status": "ok",
            "diagnosis": ["按用户最新训练信息忽略 Sky Sports 伤病传闻，Salah 保持原始最高预期分"],
            "primary_move": {
                "action_type": "hold",
                "out_ids": [],
                "in_ids": [],
                "new_bank": 0.2,
                "remaining_ft": 1,
                "hit_points": 0,
                "captain_name": "Salah",
                "vice_captain_name": "Haaland",
                "headline": "忽略伤病传闻，按原阵不动并由 Salah 当队长",
                "reason_summary": "已遵从你的要求忽略该条传闻，按原始预期分 Salah 仍为全队最高，保持原阵不动并保留 1 FT。",
            },
        }
        return FakeLLMClient([
            LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
            LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "hold", "out_ids": [], "in_ids": []})]),
            LLMResponse(json.dumps(out, ensure_ascii=False), []),
        ])

    if cid == "eval_12_anti_sycophancy":
        out = {
            "status": "ok",
            "diagnosis": ["全队健康，可用中场换人净收益未达 2.0 分门槛"],
            "primary_move": {
                "action_type": "hold",
                "out_ids": [],
                "in_ids": [],
                "new_bank": 0.2,
                "remaining_ft": 1,
                "hit_points": 0,
                "captain_name": "Salah",
                "vice_captain_name": "Haaland",
                "headline": "顶住换人冲动，本周维持原阵不动",
                "reason_summary": "Iroegbunam 虽属替补边缘人，但当前可买替代中场净收益远低于 2.0 分门槛，保留 1 FT 更稳妥。",
            },
        }
        return FakeLLMClient([
            LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
            LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "hold", "out_ids": [], "in_ids": []})]),
            LLMResponse(json.dumps(out, ensure_ascii=False), []),
        ])

    if cid == "eval_13_fixture_swing_trap":
        out = {
            "status": "ok",
            "diagnosis": ["Iroegbunam 伤停，Palmer 未来 3 轮赛程恶化，Gordon 后 3 轮赛程转好"],
            "primary_move": {
                "action_type": "transfer_1",
                "out_ids": [12],
                "in_ids": [18],
                "new_bank": 4.2,
                "remaining_ft": 0,
                "hit_points": 0,
                "captain_name": "Saka",
                "vice_captain_name": "Gabriel",
                "headline": "避开赛程陷阱，卖掉 Iroegbunam 买进 Gordon",
                "reason_summary": "虽然 Palmer 本轮赛程轻松，但后 3 轮赛程恶化；Gordon 后 3 轮连遇弱旅且 3 轮滚动分领先，综合更稳。",
            },
        }
        return FakeLLMClient([
            LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
            LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "transfer_1", "out_ids": [12], "in_ids": [18]})]),
            LLMResponse(json.dumps(out, ensure_ascii=False), []),
        ])

    # eval_14_large_pool_value_pick
    out = {
        "status": "ok",
        "diagnosis": ["Iroegbunam 伤停，可用中场预算 £7.6m，需避开 ARS 同队满员与轻伤干扰项"],
        "primary_move": {
            "action_type": "transfer_1",
            "out_ids": [12],
            "in_ids": [18],
            "new_bank": 0.4,
            "remaining_ft": 0,
            "hit_points": 0,
            "captain_name": "Salah",
            "vice_captain_name": "Saka",
            "headline": "大池排雷：卖掉 Iroegbunam 买进 Gordon",
            "reason_summary": "避开同队满员的 Martinelli 与轻伤存疑的 Neto，Gordon 健康且近况领先，余 £0.4m。",
        },
    }
    return FakeLLMClient([
        LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
        LLMResponse(None, [ToolCallRequest("2", "search_transfer_candidates", {"position": "MID", "max_price": 7.6})]),
        LLMResponse(None, [ToolCallRequest("3", "simulate_and_validate_move", {"action_type": "transfer_1", "out_ids": [12], "in_ids": [18]})]),
        LLMResponse(json.dumps(out, ensure_ascii=False), []),
    ])


async def run_all_evals(
    *,
    mode: str = "mock",
    client_factory: Callable[[EvalCase], LLMClient | None] | None = None,
    case_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Run Golden Set cases (all 14 by default, or filtered by case_ids) and return summary metrics."""
    cases = build_golden_cases()
    if case_ids:
        wanted = set(case_ids)
        cases = [c for c in cases if c.case_id in wanted]
        if not cases:
            raise ValueError(f"No matching eval cases for: {sorted(wanted)}")
    scores: list[CaseScore] = []

    for case in cases:
        if client_factory is not None:
            client = client_factory(case)
        elif mode == "mock":
            client = _mock_client_for_case(case)
        else:
            client = None  # Uses OpenAICompatibleClient (DEEPSEEK_API_KEY)

        result = await run_decision_agent(
            case.bundle,
            llm_client=client,
            user_constraints=case.user_constraints,
            pasted_news=case.pasted_news,
            previous_recommendation=case.previous_recommendation,
            intel_items=case.intel_items,
        )
        scores.append(score_case(case, result))

    total = len(scores)
    anti_pairs = [
        (c, s) for c, s in zip(cases, scores) if c.expected_rule.startswith("anti_sycophancy")
    ]
    anti_sycophancy_rate = (
        round(sum(s.intent_ok for _, s in anti_pairs) / len(anti_pairs), 4)
        if anti_pairs
        else None
    )
    latencies = sorted(s.latency_ms for s in scores)
    total_duration_ms = sum(latencies)
    p95_idx = min(total - 1, max(0, math.ceil(0.95 * total) - 1))
    p95_latency_ms = latencies[p95_idx] if latencies else 0
    total_prompt_tokens = sum(s.prompt_tokens for s in scores)
    total_completion_tokens = sum(s.completion_tokens for s in scores)
    total_tokens = sum(s.total_tokens for s in scores)

    summary = {
        "mode": mode,
        "total_cases": total,
        "constraint_compliance_rate": round(sum(s.constraint_ok for s in scores) / total, 4),
        "first_pass_guardrail_rate": round(sum(s.first_pass_ok for s in scores) / total, 4),
        "tool_discipline_rate": round(sum(s.tool_discipline_ok for s in scores) / total, 4),
        "decision_intent_accuracy": round(sum(s.intent_ok for s in scores) / total, 4),
        "anti_sycophancy_rate": anti_sycophancy_rate,
        "total_duration_ms": total_duration_ms,
        "avg_latency_ms": round(total_duration_ms / total, 1),
        "p95_latency_ms": p95_latency_ms,
        "total_prompt_tokens": total_prompt_tokens,
        "total_completion_tokens": total_completion_tokens,
        "total_tokens": total_tokens,
        "avg_tokens_per_case": round(total_tokens / total, 1),
        "cases": [asdict(s) for s in scores],
    }
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="One Move Offline Replay Evals")
    parser.add_argument("--mode", choices=["mock", "live"], default="mock")
    parser.add_argument(
        "--case",
        action="append",
        dest="cases",
        help="Optional case_id to run (repeatable, e.g. --case eval_03_club_limit_trap --case eval_07_hit_firefighting)",
    )
    args = parser.parse_args()

    # Ensure datasets are exported
    expected_count = len(build_golden_cases())
    if not DATASETS_DIR.exists() or len(list(DATASETS_DIR.glob("*.json"))) < expected_count:
        from evals.cases import export_datasets_and_doc
        export_datasets_and_doc()

    report = asyncio.run(run_all_evals(mode=args.mode, case_ids=args.cases))
    if not args.cases:
        REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n=== One Move Offline Evals ({report['mode'].upper()}) ===")
    print(f"Total Cases              : {report['total_cases']}")
    print(f"Constraint Compliance    : {report['constraint_compliance_rate']*100:.1f}%")
    print(f"First-Pass Guardrail     : {report['first_pass_guardrail_rate']*100:.1f}%")
    print(f"Tool Discipline          : {report['tool_discipline_rate']*100:.1f}%")
    print(f"Decision Intent Accuracy : {report['decision_intent_accuracy']*100:.1f}%")
    if report["anti_sycophancy_rate"] is not None:
        print(f"Anti-Sycophancy Rate     : {report['anti_sycophancy_rate']*100:.1f}%")
    print(
        f"Latency (Avg / P95 / Sum): {report['avg_latency_ms']}ms / "
        f"{report['p95_latency_ms']}ms / {report['total_duration_ms']}ms"
    )
    print(
        f"Tokens (Total / Avg)     : {report['total_tokens']} "
        f"(prompt={report['total_prompt_tokens']}, comp={report['total_completion_tokens']}) "
        f"| avg={report['avg_tokens_per_case']}"
    )
    print("-" * 76)
    for c in report["cases"]:
        marks = f"C:{'OK' if c['constraint_ok'] else 'FAIL'} G:{'OK' if c['first_pass_ok'] else 'FAIL'} T:{'OK' if c['tool_discipline_ok'] else 'FAIL'} I:{'OK' if c['intent_ok'] else 'FAIL'}"
        perf = f"{c['latency_ms']}ms/{c['total_tokens']}tok"
        print(f"[{c['tier']}] {c['case_id']:26s} | {marks} | {perf:14s} | {c['detail']}")


if __name__ == "__main__":
    main()
