"""Unit & guardrail tests for Task 3 (backend.agent)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from backend.agent import (
    AgentOutputPayload,
    LLMClientError,
    LLMResponse,
    ToolCallRequest,
    run_decision_agent,
)
from backend.fpl_client import load_demo_snapshot


class FakeLLMClient:
    """Replayable fake LLM client for deterministic testing of Agent loops & guardrails."""

    def __init__(self, responses: list[LLMResponse | Exception]) -> None:
        self._responses = list(responses)
        self.calls: list[list[dict[str, Any]]] = []

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        self.calls.append(list(messages))
        if not self._responses:
            raise RuntimeError("FakeLLMClient ran out of scripted responses")
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def _valid_palmer_json() -> str:
    return json.dumps(
        {
            "status": "ok",
            "diagnosis": ["替补中场 Iroegbunam 伤停", "银行余额充裕 (£7.9m) 且手握 3 FT"],
            "primary_move": {
                "action_type": "transfer_1",
                "out_ids": [12],
                "in_ids": [16],
                "new_bank": 1.3,
                "remaining_ft": 2,
                "hit_points": 0,
                "captain_name": "Salah",
                "vice_captain_name": "Palmer",
                "headline": "卖掉伤员 Iroegbunam，免扣分买进 Palmer",
                "reason_summary": "Palmer 近况极佳，净收益远超 2.0 分 FT 出手门槛。",
            },
            "alternatives": [
                {
                    "action_type": "hold",
                    "summary": "本周不动并调整首发",
                    "why_not_primary": "手握 3 FT 且余额充裕，放着高分中场不买浪费得分机会",
                }
            ],
        },
        ensure_ascii=False,
    )


# ---------------------------------------------------------------------------
# 1. Normal case & event streaming callback
# ---------------------------------------------------------------------------


def test_agent_normal_flow_and_streaming_events() -> None:
    bundle = load_demo_snapshot()
    events: list[str] = []

    fake = FakeLLMClient(
        [
            LLMResponse(
                content=None,
                tool_calls=[ToolCallRequest(id="c1", name="evaluate_hold_baseline", arguments={})],
            ),
            LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="c2",
                        name="search_transfer_candidates",
                        arguments={"position": "MID", "max_price": 12.3},
                    )
                ],
            ),
            LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="c3",
                        name="simulate_and_validate_move",
                        arguments={"action_type": "transfer_1", "out_ids": [12], "in_ids": [16]},
                    )
                ],
            ),
            LLMResponse(content=_valid_palmer_json(), tool_calls=[]),
        ]
    )

    result = asyncio.run(
        run_decision_agent(
            bundle,
            llm_client=fake,
            on_event=lambda step: events.append(step.event_type),
        )
    )

    assert result.status == "ok"
    assert result.recommendation is not None
    assert result.recommendation.primary_move is not None
    assert result.recommendation.primary_move.in_ids == [16]
    assert result.validated_move_detail is not None
    assert result.validated_move_detail["new_bank"] == 1.3
    assert "tool_call" in events
    assert "tool_result" in events
    assert events[-1] == "final"


# ---------------------------------------------------------------------------
# 2. Boundary cases: self-correction & conflict handling
# ---------------------------------------------------------------------------


def test_agent_self_corrects_after_club_limit_error() -> None:
    bundle = load_demo_snapshot()
    # Step 1: AI tries to buy 4th ARS player (Saliba id=19 for Gvardiol id=5) -> tool rejects!
    # Step 2: AI reads error, switches to Palmer(16) for Iroegbunam(12) -> valid!
    # Step 3: AI outputs final JSON.
    fake = FakeLLMClient(
        [
            LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="c1",
                        name="simulate_and_validate_move",
                        arguments={"action_type": "transfer_1", "out_ids": [5], "in_ids": [19]},
                    )
                ],
            ),
            LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="c2",
                        name="simulate_and_validate_move",
                        arguments={"action_type": "transfer_1", "out_ids": [12], "in_ids": [16]},
                    )
                ],
            ),
            LLMResponse(content=_valid_palmer_json(), tool_calls=[]),
        ]
    )

    result = asyncio.run(run_decision_agent(bundle, llm_client=fake))
    assert result.status == "ok"
    # Verify the first tool_result in trace recorded valid=False (self-correction occurred)
    tool_results = [s for s in result.reasoning_trace if s.event_type == "tool_result"]
    assert tool_results[0].result_summary is not None
    assert tool_results[0].result_summary["valid"] is False
    assert tool_results[1].result_summary is not None
    assert tool_results[1].result_summary["valid"] is True


def test_agent_returns_conflict_with_relax_suggestions() -> None:
    bundle = load_demo_snapshot()
    prev = AgentOutputPayload.model_validate_json(_valid_palmer_json())

    conflict_json = json.dumps(
        {
            "status": "conflict",
            "diagnosis": ["当前约束无法同时满足"],
            "conflict_info": {
                "conflict_reason": "要求不卖任何高价球员且 0 扣分，但可用预算不足以买进目标双核心。",
                "relax_suggestions": ["允许消耗 -4 扣分做双笔转会", "放宽预算限制，改选 £8.5m 以下前锋"],
            },
        },
        ensure_ascii=False,
    )

    fake = FakeLLMClient(
        [
            LLMResponse(
                content=None,
                tool_calls=[ToolCallRequest(id="c1", name="evaluate_hold_baseline", arguments={})],
            ),
            LLMResponse(content=conflict_json, tool_calls=[]),
        ]
    )
    result = asyncio.run(
        run_decision_agent(
            bundle,
            llm_client=fake,
            user_constraints="不准卖任何人但必须买进 Isak 和 Palmer",
            previous_recommendation=prev,
        )
    )
    assert result.status == "conflict"
    assert result.recommendation is not None
    assert result.recommendation.conflict_info is not None
    assert len(result.recommendation.conflict_info.relax_suggestions) == 2


# ---------------------------------------------------------------------------
# 3. Failure / Guardrail & Circuit-Breaker cases
# ---------------------------------------------------------------------------


def test_guardrail_blocks_unvalidated_move_then_recovers() -> None:
    bundle = load_demo_snapshot()
    # Step 1: AI tries to submit JSON without calling simulate_and_validate_move -> guardrail rejects!
    # Step 2: AI calls simulate_and_validate_move -> valid
    # Step 3: AI submits JSON -> passes!
    fake = FakeLLMClient(
        [
            LLMResponse(content=_valid_palmer_json(), tool_calls=[]),
            LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="c1",
                        name="simulate_and_validate_move",
                        arguments={"action_type": "transfer_1", "out_ids": [12], "in_ids": [16]},
                    )
                ],
            ),
            LLMResponse(content=_valid_palmer_json(), tool_calls=[]),
        ]
    )

    result = asyncio.run(run_decision_agent(bundle, llm_client=fake))
    assert result.status == "ok"
    retries = [s for s in result.reasoning_trace if s.event_type == "guardrail_retry"]
    assert len(retries) == 1
    assert "simulate_and_validate_move" in retries[0].message


def test_guardrail_catches_hallucinated_hit_points_and_fuses_after_2_retries() -> None:
    bundle = load_demo_snapshot()
    bundle.snapshot.free_transfers = 1  # So transfer_2 incurs hit_points = 4

    hallucinated_json = json.dumps(
        {
            "status": "ok",
            "diagnosis": ["需要双换"],
            "primary_move": {
                "action_type": "transfer_2",
                "out_ids": [12, 14],
                "in_ids": [18, 17],
                "new_bank": 3.1,
                "remaining_ft": 0,
                "hit_points": 0,  # HALLUCINATED! Tool returned 4
                "captain_name": "Salah",
                "vice_captain_name": "Haaland",
                "headline": "双换升级",
                "reason_summary": "免扣分双换",
            },
        },
        ensure_ascii=False,
    )

    fake = FakeLLMClient(
        [
            LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="c1",
                        name="simulate_and_validate_move",
                        arguments={"action_type": "transfer_2", "out_ids": [12, 14], "in_ids": [18, 17]},
                    )
                ],
            ),
            # 3 bad attempts (initial + 2 retries) -> should fuse!
            LLMResponse(content=hallucinated_json, tool_calls=[]),
            LLMResponse(content=hallucinated_json, tool_calls=[]),
            LLMResponse(content=hallucinated_json, tool_calls=[]),
        ]
    )

    result = asyncio.run(run_decision_agent(bundle, llm_client=fake))
    assert result.status == "error"
    assert result.error_message is not None
    assert "hit_points" in result.error_message


def test_circuit_breaker_at_8_steps_and_api_timeout() -> None:
    bundle = load_demo_snapshot()

    # 8 consecutive tool calls without stopping
    loop_forever = [
        LLMResponse(
            content=None,
            tool_calls=[ToolCallRequest(id=f"c{i}", name="evaluate_hold_baseline", arguments={})],
        )
        for i in range(8)
    ]
    res_loop = asyncio.run(run_decision_agent(bundle, llm_client=FakeLLMClient(loop_forever)))
    assert res_loop.status == "error"
    assert "8 步" in (res_loop.error_message or "")

    # API timeout
    res_timeout = asyncio.run(
        run_decision_agent(
            bundle,
            llm_client=FakeLLMClient([LLMClientError("大模型接口响应超时，请稍后重试。")]),
        )
    )
    assert res_timeout.status_code if hasattr(res_timeout, "status_code") else res_timeout.status == "error"
    assert "超时" in (res_timeout.error_message or "")


def test_p0_tool_bad_args_and_captain_guardrail_and_zero_tool_conflict() -> None:
    from backend.tools import FPLToolbox

    bundle = load_demo_snapshot()
    tb = FPLToolbox(bundle)

    # P0-1: bad tool arguments return structured error instead of crashing
    bad_arg_res = tb.execute("evaluate_hold_baseline", {"team_id": 999001})
    assert bad_arg_res["ok"] is False
    assert "工具参数错误" in bad_arg_res["error"]

    non_dict_res = tb.execute("search_transfer_candidates", ["MID", 10.0])
    assert non_dict_res["ok"] is False
    assert "JSON 对象" in non_dict_res["error"]

    # P0-2: simulate_and_validate_move respects exclude_player_ids
    sim_excl = tb.simulate_and_validate_move("lineup_only", exclude_player_ids=[9])
    assert sim_excl["valid"] is True
    assert sim_excl["lineup"]["captain"]["id"] != 9

    # P0-3: hold preserves original as-is lineup rather than optimizing
    sim_hold = tb.simulate_and_validate_move("hold")
    assert sim_hold["valid"] is True
    orig_cap = next(p for p in bundle.snapshot.players if p.is_captain)
    assert sim_hold["lineup"]["captain"]["id"] == orig_cap.id

    # P0-2 guardrail: reject hallucinated captain not in starters
    bad_cap_data = json.loads(_valid_palmer_json())
    bad_cap_data["primary_move"]["captain_name"] = "Ronaldo"
    bad_cap_json = json.dumps(bad_cap_data, ensure_ascii=False)
    fake_bad_cap = FakeLLMClient(
        [
            LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="c1",
                        name="simulate_and_validate_move",
                        arguments={"action_type": "transfer_1", "out_ids": [12], "in_ids": [16]},
                    )
                ],
            ),
            LLMResponse(content=bad_cap_json, tool_calls=[]),
            LLMResponse(content=bad_cap_json, tool_calls=[]),
            LLMResponse(content=bad_cap_json, tool_calls=[]),
        ]
    )
    res_bad_cap = asyncio.run(run_decision_agent(bundle, llm_client=fake_bad_cap))
    assert res_bad_cap.status == "error"
    assert "队长" in (res_bad_cap.error_message or "")

    # P0-4: zero-tool conflict is rejected
    conflict_json = json.dumps(
        {
            "status": "conflict",
            "diagnosis": ["x"],
            "conflict_info": {"conflict_reason": "无解", "relax_suggestions": ["放宽"]},
        }
    )
    fake_zero_conflict = FakeLLMClient(
        [
            LLMResponse(content=conflict_json, tool_calls=[]),
            LLMResponse(content=conflict_json, tool_calls=[]),
            LLMResponse(content=conflict_json, tool_calls=[]),
        ]
    )
    res_zero = asyncio.run(run_decision_agent(bundle, llm_client=fake_zero_conflict))
    assert res_zero.status == "error"
    assert "未调用任何工具" in (res_zero.error_message or "")


def test_v15_intent_router_and_fast_qa_tool_isolation() -> None:
    from backend.agent import (
        FAST_QA_ALLOWED_TOOLS,
        classify_intent,
        run_fast_qa,
        run_routed_agent,
    )

    bundle = load_demo_snapshot()

    class RecordingLLM:
        def __init__(self, responses: list[LLMResponse]) -> None:
            self._responses = list(responses)
            self.seen_tool_names: list[set[str]] = []
            self.calls = 0

        async def complete(self, messages: list[dict], tools: list[dict]) -> LLMResponse:
            self.calls += 1
            self.seen_tool_names.append(
                {t.get("function", {}).get("name", "") for t in tools}
            )
            return self._responses.pop(0)

    # 1. Level-1 greeting bypasses LLM (0 calls) and returns OOS greeting
    rec_unused = RecordingLLM([])
    res_greet = asyncio.run(
        run_routed_agent(bundle, llm_client=rec_unused, user_constraints="你好！")
    )
    assert res_greet.status == "ok"
    assert res_greet.mode == "oos"
    assert res_greet.oos_reply is not None and "One Move" in res_greet.oos_reply
    assert rec_unused.calls == 0

    # 2. Level-1 explicit intent_hint skips classifier
    mode_hint, _, _ = asyncio.run(
        classify_intent("随便说点什么", intent_hint="fast_qa", llm_client=rec_unused)
    )
    assert mode_hint == "fast_qa"
    assert rec_unused.calls == 0

    # 3. Level-2 classifier returns oos for out-of-scope free text
    rec_oos = RecordingLLM([LLMResponse(content='{"intent": "oos"}', tool_calls=[])])
    res_oos = asyncio.run(
        run_routed_agent(bundle, router_client=rec_oos, llm_client=rec_unused, user_constraints="帮我写个周报")
    )
    assert res_oos.mode == "oos"
    assert "英超 FPL" in (res_oos.oos_reply or "")
    assert rec_oos.calls == 1
    assert rec_unused.calls == 0

    # 4. Level-2 classifier malformed JSON conservatively falls back to decision
    rec_bad_cls = RecordingLLM([LLMResponse(content="not-json", tool_calls=[])])
    mode_fb, _, _ = asyncio.run(
        classify_intent("中场太弱怎么办", intent_hint="auto", llm_client=rec_bad_cls)
    )
    assert mode_fb == "decision"

    # 5. Fast QA physical tool isolation + deterministic suggested_lineup injection
    qa_json = json.dumps(
        {
            "qa_type": "lineup",
            "answer": "建议维持 3-4-3，队长首选 Salah，副队长 Haaland。",
            "highlights": [{"label": "推荐队长", "value": "Salah", "note": "预期分最高"}],
        },
        ensure_ascii=False,
    )
    rec_router_qa = RecordingLLM([LLMResponse(content='{"intent": "fast_qa"}', tool_calls=[])])
    rec_qa = RecordingLLM(
        [
            LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="q1",
                        name="suggest_best_lineup",
                        arguments={"squad_15_ids": [p.id for p in bundle.snapshot.players]},
                    ),
                    # Even if mocked LLM tries to call transfer tool, Fast QA blocks it
                    ToolCallRequest(
                        id="q2",
                        name="simulate_and_validate_move",
                        arguments={"action_type": "transfer_1", "out_ids": [12], "in_ids": [16]},
                    ),
                ],
            ),
            LLMResponse(content=qa_json, tool_calls=[]),
        ]
    )
    res_qa = asyncio.run(
        run_routed_agent(
            bundle,
            router_client=rec_router_qa,
            llm_client=rec_qa,
            user_constraints="帮我排最强首发和替补顺位",
        )
    )
    assert res_qa.status == "ok"
    assert res_qa.mode == "fast_qa"
    assert res_qa.fast_qa is not None
    assert res_qa.fast_qa.qa_type == "lineup"
    assert res_qa.fast_qa.suggested_lineup is not None
    assert len(res_qa.fast_qa.suggested_lineup["starters"]) == 11
    # Classifier call had 0 tools; Fast QA calls only saw FAST_QA_ALLOWED_TOOLS
    assert rec_router_qa.seen_tool_names[0] == set()
    for tset in rec_qa.seen_tool_names:
        assert tset == set(FAST_QA_ALLOWED_TOOLS)
        assert "simulate_and_validate_move" not in tset
        assert "search_transfer_candidates" not in tset


def test_v21_chat_explain_routing_isolation_and_memory() -> None:
    from backend.agent import (
        CHAT_EXPLAIN_ALLOWED_TOOLS,
        PrimaryMove,
        classify_intent,
        run_routed_agent,
        sanitize_chat_history,
    )

    bundle = load_demo_snapshot()

    class CapturingLLM:
        def __init__(self, responses: list[LLMResponse]) -> None:
            self._responses = list(responses)
            self.seen_tool_names: list[set[str]] = []
            self.seen_messages: list[list[dict[str, Any]]] = []

        async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
            self.seen_tool_names.append(
                {t.get("function", {}).get("name", "") for t in tools}
            )
            self.seen_messages.append(messages)
            return self._responses.pop(0)

    prev_rec = AgentOutputPayload(
        status="ok",
        diagnosis=["阵容整体健康"],
        primary_move=PrimaryMove(
            action_type="hold",
            out_ids=[],
            in_ids=[],
            new_bank=1.5,
            remaining_ft=2,
            hit_points=0,
            captain_name="Salah",
            vice_captain_name="Haaland",
            headline="本周建议完全不动",
            reason_summary="可用转会净收益不足 2.0 分门槛，保留 FT 更划算。",
        ),
    )
    prev_detail = {"action_type": "hold", "net_pts_gain": 0.0, "out_players": [], "in_players": []}

    # 1. Without previous decision, chat_explain conservatively downgrades to fast_qa
    cls_no_prev = CapturingLLM([LLMResponse(content='{"intent": "chat_explain"}', tool_calls=[])])
    mode_no_prev, _, _ = asyncio.run(
        classify_intent("为什么留着他？", has_previous_decision=False, llm_client=cls_no_prev)
    )
    assert mode_no_prev == "fast_qa"

    # 2. Short-term memory sanitizer keeps at most 5 turns (10 messages) & truncates long content
    raw_history = [
        {"role": "system", "content": "ignored"},
        *[{"role": "user" if i % 2 == 0 else "assistant", "content": f"msg-{i}-" + ("x" * 450)} for i in range(14)],
    ]
    sanitized = sanitize_chat_history(raw_history, max_turns=5, max_chars=400)
    assert len(sanitized) == 10
    assert sanitized[0].content.startswith("msg-4-")
    assert sanitized[-1].content.endswith("…")
    assert len(sanitized[-1].content) == 401

    # 3. With previous decision, chat_explain runs with read-only tools + ledger + memory
    router_ce = CapturingLLM([LLMResponse(content='{"intent": "chat_explain"}', tool_calls=[])])
    chat_llm = CapturingLLM(
        [
            LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(id="c1", name="evaluate_hold_baseline", arguments={}),
                    ToolCallRequest(
                        id="c2",
                        name="simulate_and_validate_move",
                        arguments={"action_type": "transfer_1", "out_ids": [12], "in_ids": [16]},
                    ),
                ],
            ),
            LLMResponse(
                content="当前保留原阵是因为换人净收益未达每名额 2.0 分门槛。如确认强换，请告诉我把谁换成谁。",
                tool_calls=[],
            ),
        ]
    )
    res_ce = asyncio.run(
        run_routed_agent(
            bundle,
            router_client=router_ce,
            chat_client=chat_llm,
            user_constraints="为什么不把边缘中场卖掉？",
            previous_recommendation=prev_rec,
            previous_move_detail=prev_detail,
            chat_history=[{"role": "user", "content": "先帮我体检"}, {"role": "assistant", "content": "建议完全不动"}],
        )
    )
    assert res_ce.status == "ok"
    assert res_ce.mode == "chat_explain"
    assert "2.0 分门槛" in (res_ce.chat_reply or "")
    for tset in chat_llm.seen_tool_names:
        assert tset == set(CHAT_EXPLAIN_ALLOWED_TOOLS)
        assert "simulate_and_validate_move" not in tset
        assert "search_transfer_candidates" not in tset
    user_msg_content = chat_llm.seen_messages[0][1]["content"]
    assert "本周建议完全不动" in user_msg_content
    assert "先帮我体检" in user_msg_content


def test_prompt_version_and_token_accumulation() -> None:
    from backend.agent import PROMPT_BASE_VERSION, TokenUsage, get_prompt_version

    v1 = get_prompt_version()
    v2 = get_prompt_version("different prompt text")
    assert v1.startswith(f"{PROMPT_BASE_VERSION}#")
    assert len(v1.split("#")[1]) == 6
    assert v1 != v2

    bundle = load_demo_snapshot()
    fake = FakeLLMClient(
        [
            LLMResponse(
                content=None,
                tool_calls=[ToolCallRequest(id="c1", name="evaluate_hold_baseline", arguments={})],
                usage=TokenUsage(prompt_tokens=100, completion_tokens=20, total_tokens=120),
                model="deepseek-flash",
            ),
            LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="c2",
                        name="simulate_and_validate_move",
                        arguments={"action_type": "transfer_1", "out_ids": [12], "in_ids": [16]},
                    )
                ],
                usage=TokenUsage(prompt_tokens=200, completion_tokens=30, total_tokens=230),
                model="deepseek-flash",
            ),
            LLMResponse(
                content=_valid_palmer_json(),
                tool_calls=[],
                usage=TokenUsage(prompt_tokens=300, completion_tokens=50, total_tokens=350),
                model="deepseek-flash",
            ),
        ]
    )
    res = asyncio.run(run_decision_agent(bundle, llm_client=fake))
    assert res.status == "ok"
    assert res.model_name == "deepseek-flash"
    assert res.prompt_version == v1
    assert res.latency_ms >= 0
    assert res.token_usage.prompt_tokens == 600
    assert res.token_usage.completion_tokens == 100
    assert res.token_usage.total_tokens == 700


def test_token_accumulation_when_usage_missing() -> None:
    bundle = load_demo_snapshot()
    fake = FakeLLMClient(
        [
            LLMResponse(
                content=None,
                tool_calls=[ToolCallRequest(id="c1", name="evaluate_hold_baseline", arguments={})],
            ),
            LLMResponse(
                content=None,
                tool_calls=[
                    ToolCallRequest(
                        id="c2",
                        name="simulate_and_validate_move",
                        arguments={"action_type": "transfer_1", "out_ids": [12], "in_ids": [16]},
                    )
                ],
            ),
            LLMResponse(content=_valid_palmer_json(), tool_calls=[]),
        ]
    )
    res = asyncio.run(run_decision_agent(bundle, llm_client=fake))
    assert res.status == "ok"
    assert res.token_usage.prompt_tokens == 0
    assert res.token_usage.completion_tokens == 0
    assert res.token_usage.total_tokens == 0



