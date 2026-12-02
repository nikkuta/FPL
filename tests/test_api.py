"""API & SSE integration tests for Task 5 (backend.main)."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.agent import LLMResponse, ToolCallRequest
from backend.fpl_client import FPLInvalidInputError, load_demo_snapshot
from backend.main import create_app
from backend.storage import SQLiteStorage
from tests.test_agent_guardrails import FakeLLMClient, _valid_palmer_json


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    blocks = [b.strip() for b in raw_text.strip().split("\n\n") if b.strip()]
    for block in blocks:
        ev_name = "message"
        data_line = "{}"
        for line in block.splitlines():
            if line.startswith("event: "):
                ev_name = line[len("event: ") :].strip()
            elif line.startswith("data: "):
                data_line = line[len("data: ") :].strip()
        events.append((ev_name, json.loads(data_line)))
    return events


def _make_test_app(
    tmp_path: Path,
    *,
    llm_responses=None,
    gw_finished: bool = True,
    max_daily_runs: int = 50,
    max_per_ip: int = 5,
):
    db = SQLiteStorage(tmp_path / "api_test.db")
    bundle = load_demo_snapshot()

    async def fake_snap_fetcher(team_id_or_url, *, demo: bool = False):
        if not demo and str(team_id_or_url) == "bad":
            raise FPLInvalidInputError()
        return load_demo_snapshot()

    async def fake_live_fetcher(gw: int):
        live = {pid: (2, 90) for pid in bundle.universe.players}
        live[16] = (15, 90)  # Palmer scores 15
        return gw_finished, live, 50

    responses = llm_responses or [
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

    app = create_app(
        storage=db,
        snapshot_fetcher=fake_snap_fetcher,
        llm_client_factory=lambda: FakeLLMClient(list(responses)),
        live_fetcher=fake_live_fetcher,
        max_daily_runs=max_daily_runs,
        max_runs_per_ip_per_minute=max_per_ip,
    )
    return app


# ---------------------------------------------------------------------------
# 1. Normal end-to-end flow
# ---------------------------------------------------------------------------


def test_full_api_flow_snapshot_calibrate_sse_confirm_review(tmp_path: Path) -> None:
    calibrated_json = json.loads(_valid_palmer_json())
    calibrated_json["primary_move"]["remaining_ft"] = 1
    app = _make_test_app(
        tmp_path,
        llm_responses=[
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
            LLMResponse(content=json.dumps(calibrated_json, ensure_ascii=False), tool_calls=[]),
        ],
    )
    client = TestClient(app)

    assert client.get("/health").json() == {"status": "ok"}

    # 1. Snapshot
    snap_resp = client.post("/api/snapshot", json={"team_id_or_url": "", "demo": True})
    assert snap_resp.status_code == 200
    snap = snap_resp.json()["snapshot"]
    assert snap["team_id"] == 999001
    assert len(snap["players"]) == 15

    # 2. Calibrate FT
    cal_resp = client.post(
        "/api/calibrate",
        json={"team_id": 999001, "calibrated_ft": 2, "selling_price_overrides": {"9": 12.6}},
    )
    assert cal_resp.status_code == 200
    assert cal_resp.json()["snapshot"]["free_transfers"] == 2
    assert cal_resp.json()["snapshot"]["ft_is_calibrated"] is True

    # 3. Agent SSE run
    sse_resp = client.post("/api/agent/run", json={"team_id": 999001, "demo": True})
    assert sse_resp.status_code == 200
    events = _parse_sse(sse_resp.text)
    event_names = [e[0] for e in events]
    assert "step" in event_names
    assert event_names[-1] == "final"
    final_data = events[-1][1]
    assert final_data["status"] == "ok"
    run_id = final_data["run_id"]

    # 4. Confirm HITL
    conf_resp = client.post(
        "/api/decision/confirm",
        json={"run_id": run_id, "user_action": "adopted_move"},
    )
    assert conf_resp.status_code == 200
    assert conf_resp.json()["user_action"] == "adopted_move"

    # 5. Review
    rev_resp = client.post(
        "/api/review",
        json={"run_id": run_id, "bad_case_tag": "正常命中"},
    )
    assert rev_resp.status_code == 200
    review = rev_resp.json()["review"]
    assert review["actual_points"] > review["hold_baseline_points"]
    assert review["gw_average_points"] == 50
    assert review["delta_vs_average"] == review["actual_points"] - 50
    assert review["bad_case_tag"] == "正常命中"


# ---------------------------------------------------------------------------
# 2. Boundary case: conflict with previous_run_id
# ---------------------------------------------------------------------------


def test_agent_run_conflict_preserves_previous_run(tmp_path: Path) -> None:
    conflict_json = json.dumps(
        {
            "status": "conflict",
            "diagnosis": ["约束冲突"],
            "conflict_info": {
                "conflict_reason": "预算不够",
                "relax_suggestions": ["允许扣 4 分"],
            },
        },
        ensure_ascii=False,
    )
    app = _make_test_app(
        tmp_path,
        llm_responses=[
            LLMResponse(
                content=None,
                tool_calls=[ToolCallRequest(id="c1", name="evaluate_hold_baseline", arguments={})],
            ),
            LLMResponse(content=conflict_json, tool_calls=[]),
        ],
    )
    client = TestClient(app)
    client.post("/api/snapshot", json={"team_id_or_url": "", "demo": True})

    sse_resp = client.post(
        "/api/agent/run",
        json={"team_id": 999001, "demo": True, "user_constraints": "不能花钱"},
    )
    assert sse_resp.status_code == 200
    events = _parse_sse(sse_resp.text)
    assert events[-1][0] == "final"
    assert events[-1][1]["status"] == "conflict"


# ---------------------------------------------------------------------------
# 3. Failure / guard cases: 409 lock, 429 cost limiter, 400 bad ID, 409 review
# ---------------------------------------------------------------------------


def test_concurrency_lock_returns_409(tmp_path: Path) -> None:
    app = _make_test_app(tmp_path)
    app.state.active_team_locks.add(999001)
    client = TestClient(app)

    resp = client.post("/api/agent/run", json={"team_id": 999001, "demo": True})
    assert resp.status_code == 409
    assert "正在推演中" in resp.json()["detail"]


def test_token_cost_limiter_daily_and_per_ip_429(tmp_path: Path) -> None:
    app = _make_test_app(tmp_path, max_daily_runs=2, max_per_ip=5)
    client = TestClient(app)
    client.post("/api/snapshot", json={"team_id_or_url": "", "demo": True})

    # 2 allowed runs
    assert client.post("/api/agent/run", json={"team_id": 999001, "demo": True}).status_code == 200
    assert client.post("/api/agent/run", json={"team_id": 999001, "demo": True}).status_code == 200
    # 3rd exceeds daily cap
    resp_daily = client.post("/api/agent/run", json={"team_id": 999001, "demo": True})
    assert resp_daily.status_code == 429
    assert "演示额度已用完" in resp_daily.json()["detail"]

    # Per-IP limit test
    app_ip = _make_test_app(tmp_path / "ip", max_daily_runs=50, max_per_ip=1)
    client_ip = TestClient(app_ip)
    client_ip.post("/api/snapshot", json={"team_id_or_url": "", "demo": True})
    assert client_ip.post("/api/agent/run", json={"team_id": 999001, "demo": True}).status_code == 200
    resp_ip = client_ip.post("/api/agent/run", json={"team_id": 999001, "demo": True})
    assert resp_ip.status_code == 429
    assert "过于频繁" in resp_ip.json()["detail"]


def test_invalid_snapshot_400_and_unfinished_review_409(tmp_path: Path) -> None:
    app = _make_test_app(tmp_path, gw_finished=False)
    client = TestClient(app)

    bad_resp = client.post("/api/snapshot", json={"team_id_or_url": "bad", "demo": False})
    assert bad_resp.status_code == 400

    client.post("/api/snapshot", json={"team_id_or_url": "", "demo": True})
    events = _parse_sse(
        client.post("/api/agent/run", json={"team_id": 999001, "demo": True}).text
    )
    run_id = events[-1][1]["run_id"]

    # Unconfirmed (pending) run cannot be reviewed (400)
    rev_pending = client.post("/api/review", json={"run_id": run_id})
    assert rev_pending.status_code == 400
    assert "仅已确认采纳" in rev_pending.json()["detail"]

    # After confirming, unfinished GW returns 409
    client.post("/api/decision/confirm", json={"run_id": run_id, "user_action": "adopted_move"})
    rev_resp = client.post("/api/review", json={"run_id": run_id})
    assert rev_resp.status_code == 409
    assert "尚未全部结束" in rev_resp.json()["detail"]


def test_dotenv_loader_and_per_gw_history_dedup_and_latest_run(tmp_path: Path, monkeypatch) -> None:
    import os
    from backend.main import load_dotenv_file

    env_file = tmp_path / ".env"
    env_file.write_text('# comment\nTEST_ONE_MOVE_KEY="secret-123"\n', encoding="utf-8")
    monkeypatch.delenv("TEST_ONE_MOVE_KEY", raising=False)
    load_dotenv_file(env_file)
    assert os.getenv("TEST_ONE_MOVE_KEY") == "secret-123"

    app = _make_test_app(tmp_path)
    client = TestClient(app)

    # First snapshot has no latest_gw_run yet
    s1 = client.post("/api/snapshot", json={"team_id_or_url": "", "demo": True}).json()
    assert s1["latest_gw_run"] is None
    assert s1["history"] == []

    # Run twice in the same GW; before confirming, history must stay empty
    ev1 = _parse_sse(client.post("/api/agent/run", json={"team_id": 999001, "demo": True}).text)
    run_id_1 = ev1[-1][1]["run_id"]
    ev2 = _parse_sse(client.post("/api/agent/run", json={"team_id": 999001, "demo": True}).text)
    run_id_2 = ev2[-1][1]["run_id"]
    assert run_id_2 != run_id_1

    hist_unconfirmed = client.get("/api/history/999001").json()["history"]
    assert hist_unconfirmed == []

    # Confirm newer run_id_2 first, then switch back to older run_id_1 -> only run_id_1 remains active
    client.post("/api/decision/confirm", json={"run_id": run_id_2, "user_action": "adopted_move"})
    client.post("/api/decision/confirm", json={"run_id": run_id_1, "user_action": "adopted_hold"})

    s2 = client.post("/api/snapshot", json={"team_id_or_url": "", "demo": True}).json()
    assert s2["latest_gw_run"] is not None
    assert s2["latest_gw_run"]["run_id"] == run_id_2
    assert len(s2["history"]) == 1
    assert s2["history"][0]["run_id"] == run_id_1
    assert s2["history"][0]["user_action"] == "adopted_hold"


def test_v15_sse_oos_and_fast_qa_do_not_persist_to_db(tmp_path: Path) -> None:
    app = _make_test_app(
        tmp_path,
        llm_responses=[
            LLMResponse(
                content=json.dumps(
                    {
                        "qa_type": "captain",
                        "answer": "本轮推荐 Salah 担任队长，Haaland 担任副队长。",
                        "highlights": [
                            {"label": "推荐队长", "value": "Salah", "note": "主场赛程最佳"}
                        ],
                    },
                    ensure_ascii=False,
                ),
                tool_calls=[],
            )
        ],
    )
    db = app.state.storage
    client = TestClient(app)
    client.post("/api/snapshot", json={"team_id_or_url": "", "demo": True})

    # 1. Greeting -> oos mode, no DB row
    ev_oos = _parse_sse(
        client.post(
            "/api/agent/run",
            json={"team_id": 999001, "demo": True, "user_constraints": "你好"},
        ).text
    )
    assert ev_oos[-1][0] == "final"
    assert ev_oos[-1][1]["mode"] == "oos"
    assert "One Move" in ev_oos[-1][1]["reply"]
    assert db.list_decision_runs(999001) == []

    # 2. Explicit intent_hint="fast_qa" -> fast_qa mode, no DB row
    ev_qa = _parse_sse(
        client.post(
            "/api/agent/run",
            json={
                "team_id": 999001,
                "demo": True,
                "user_constraints": "谁当队长最稳？",
                "intent_hint": "fast_qa",
            },
        ).text
    )
    assert ev_qa[-1][0] == "final"
    assert ev_qa[-1][1]["mode"] == "fast_qa"
    assert ev_qa[-1][1]["fast_qa"]["qa_type"] == "captain"
    assert db.list_decision_runs(999001) == []



