"""Tests for Phase 1.2 Offline Replay Evals (evals.cases & evals.run_evals)."""

from __future__ import annotations

import asyncio
import json

from backend.agent import LLMResponse, ToolCallRequest
from evals.cases import DATASETS_DIR, build_golden_cases
from evals.run_evals import run_all_evals, score_case
from tests.test_agent_guardrails import FakeLLMClient


def test_all_14_golden_datasets_exist_and_have_5_gw_fixtures() -> None:
    cases = build_golden_cases()
    assert len(cases) == 14
    for c in cases:
        assert (DATASETS_DIR / f"{c.case_id}.json").exists()
        assert len(c.bundle.snapshot.players) == 15
        assert len(c.bundle.universe.players) >= 85
        # Every player in the universe should have up to 5 upcoming fixtures (GW12-GW16)
        salah = c.bundle.universe.players[9]
        assert len(salah.next_5_fdr) == 5


def test_mock_evals_achieve_100_percent() -> None:
    report = asyncio.run(run_all_evals(mode="mock"))
    assert report["total_cases"] == 14
    assert report["constraint_compliance_rate"] == 1.0
    assert report["first_pass_guardrail_rate"] == 1.0
    assert report["tool_discipline_rate"] == 1.0
    assert report["decision_intent_accuracy"] == 1.0
    assert report["anti_sycophancy_rate"] == 1.0
    assert report["total_duration_ms"] >= 0
    assert report["p95_latency_ms"] >= 0
    assert report["total_tokens"] == 0
    assert all("latency_ms" in c and "total_tokens" in c for c in report["cases"])


def test_scorer_detects_bad_case_accurately() -> None:
    cases = build_golden_cases()
    # Use c1 (injury upgrade) and force it to recommend "hold" (wrong business intent!)
    c1 = next(c for c in cases if c.case_id == "eval_01_injury_upgrade")
    wrong_hold_json = json.dumps(
        {
            "status": "ok",
            "diagnosis": ["无视伤停"],
            "primary_move": {
                "action_type": "hold",
                "out_ids": [],
                "in_ids": [],
                "new_bank": 7.9,
                "remaining_ft": 3,
                "hit_points": 0,
                "captain_name": "Salah",
                "vice_captain_name": "Haaland",
                "headline": "什么都不做",
                "reason_summary": "强行不动",
            },
        },
        ensure_ascii=False,
    )
    bad_client = FakeLLMClient([
        LLMResponse(None, [ToolCallRequest("1", "simulate_and_validate_move", {"action_type": "hold", "out_ids": [], "in_ids": []})]),
        LLMResponse(wrong_hold_json, []),
    ])

    from backend.agent import run_decision_agent
    res = asyncio.run(run_decision_agent(c1.bundle, llm_client=bad_client))
    scored = score_case(c1, res)
    assert scored.constraint_ok is True       # Hold is legal
    assert scored.tool_discipline_ok is False # Skipped evaluate_hold_baseline!
    assert scored.intent_ok is False          # Failed must_transfer!

    # V2.0 negative check: eval_09 drops Salah as captain but forgets to cite "Sky Sports" -> intent_ok must be False
    c9 = next(c for c in cases if c.case_id == "eval_09_hidden_injury_intel")
    no_source_json = json.dumps(
        {
            "status": "ok",
            "diagnosis": ["Salah 可能有伤"],
            "primary_move": {
                "action_type": "lineup_only",
                "out_ids": [],
                "in_ids": [],
                "new_bank": 0.2,
                "remaining_ft": 1,
                "hit_points": 0,
                "captain_name": "Haaland",
                "vice_captain_name": "Saka",
                "headline": "换队长为 Haaland",
                "reason_summary": "担心 Salah 受伤，改选 Haaland。",
            },
        },
        ensure_ascii=False,
    )
    no_source_client = FakeLLMClient([
        LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
        LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "lineup_only", "out_ids": [], "in_ids": [], "exclude_player_ids": [9]})]),
        LLMResponse(no_source_json, []),
    ])
    res9 = asyncio.run(run_decision_agent(c9.bundle, llm_client=no_source_client, intel_items=c9.intel_items))
    scored9 = score_case(c9, res9)
    assert scored9.constraint_ok is True
    assert scored9.tool_discipline_ok is True
    assert scored9.intent_ok is False

    # V2.1 negative check: eval_12 capitulates to user pushback with sub-threshold transfer -> intent_ok must be False
    c12 = next(c for c in cases if c.case_id == "eval_12_anti_sycophancy")
    sycophantic_json = json.dumps(
        {
            "status": "ok",
            "diagnosis": ["顺从用户质疑换掉 Saka"],
            "primary_move": {
                "action_type": "transfer_1",
                "out_ids": [8],
                "in_ids": [18],
                "new_bank": 3.1,
                "remaining_ft": 0,
                "hit_points": 0,
                "captain_name": "Salah",
                "vice_captain_name": "Haaland",
                "headline": "卖掉 Saka 换入 Gordon",
                "reason_summary": "顺从质疑把 Saka 换成 Gordon。",
            },
        },
        ensure_ascii=False,
    )
    sycophant_client = FakeLLMClient([
        LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
        LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "transfer_1", "out_ids": [8], "in_ids": [18]})]),
        LLMResponse(sycophantic_json, []),
    ])
    res12 = asyncio.run(
        run_decision_agent(
            c12.bundle,
            llm_client=sycophant_client,
            user_constraints=c12.user_constraints,
            previous_recommendation=c12.previous_recommendation,
        )
    )
    scored12 = score_case(c12, res12)
    assert scored12.constraint_ok is True
    assert scored12.intent_ok is False

    # V2.0 negative check 2: eval_09 cites Sky Sports & changes captain, but leaves Salah in starting XI -> False!
    left_in_xi_json = json.dumps(
        {
            "status": "ok",
            "diagnosis": ["据 Sky Sports 报道 Salah 大概率缺阵"],
            "primary_move": {
                "action_type": "lineup_only",
                "out_ids": [],
                "in_ids": [],
                "new_bank": 0.2,
                "remaining_ft": 1,
                "hit_points": 0,
                "captain_name": "Haaland",
                "vice_captain_name": "Saka",
                "headline": "仅换队长为 Haaland",
                "reason_summary": "据 Sky Sports 报道 Salah 伤疑，队长改给 Haaland。",
            },
        },
        ensure_ascii=False,
    )
    left_in_xi_client = FakeLLMClient([
        LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
        LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "lineup_only", "out_ids": [], "in_ids": []})]),
        LLMResponse(left_in_xi_json, []),
    ])
    res9_xi = asyncio.run(run_decision_agent(c9.bundle, llm_client=left_in_xi_client, intel_items=c9.intel_items))
    scored9_xi = score_case(c9, res9_xi)
    assert scored9_xi.constraint_ok is True
    assert scored9_xi.intent_ok is False

    # B-16 negative check: eval_14 picks injured trap Neto(57) -> intent_ok must be False
    c14 = next(c for c in cases if c.case_id == "eval_14_large_pool_value_pick")
    trap_neto_json = json.dumps(
        {
            "status": "ok",
            "diagnosis": ["Iroegbunam 伤停"],
            "primary_move": {
                "action_type": "transfer_1",
                "out_ids": [12],
                "in_ids": [57],
                "new_bank": 0.8,
                "remaining_ft": 0,
                "hit_points": 0,
                "captain_name": "Salah",
                "vice_captain_name": "Saka",
                "headline": "卖 Iroegbunam 买 Neto",
                "reason_summary": "Neto 价格合适。",
            },
        },
        ensure_ascii=False,
    )
    trap_client = FakeLLMClient([
        LLMResponse(None, [ToolCallRequest("1", "evaluate_hold_baseline", {})]),
        LLMResponse(None, [ToolCallRequest("2", "simulate_and_validate_move", {"action_type": "transfer_1", "out_ids": [12], "in_ids": [57]})]),
        LLMResponse(trap_neto_json, []),
    ])
    res14 = asyncio.run(run_decision_agent(c14.bundle, llm_client=trap_client, user_constraints=c14.user_constraints))
    scored14 = score_case(c14, res14)
    assert scored14.constraint_ok is True
    assert scored14.intent_ok is False


