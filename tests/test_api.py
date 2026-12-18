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
    assert isinstance(s2["history"][0]["alternatives"], list)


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


def test_v2_intel_snapshot_refresh_and_agent_injection(tmp_path: Path) -> None:
    from datetime import datetime, timezone
    from backend.intel import IntelRefreshResult
    from backend.models import IntelItem, IntelRunMeta
    from backend.tools import FPLToolbox

    db = SQLiteStorage(tmp_path / "intel_api.db")
    now_iso = datetime.now(timezone.utc).isoformat()
    saka_item = IntelItem(
        gw=12,
        player_id=8,
        player_name="Saka",
        team="ARS",
        signal_type="injury",
        risk_level="medium",
        summary_zh="训练轻微磕碰，赛前再评估",
        evidence_snippet="Saka had a slight knock in training.",
        source_name="Sky Sports",
        article_title="Arsenal team news",
        article_url="https://www.skysports.com/football/news/saka-knock",
        published_at=now_iso,
        confidence="high",
    )
    palmer_item = IntelItem(
        gw=12,
        player_id=16,  # Not in demo squad -> must NOT be dumped in squad_intel
        player_name="Palmer",
        team="CHE",
        signal_type="rotation",
        risk_level="low",
        summary_zh="常规体能管理",
        evidence_snippet="Palmer managed minutes.",
        source_name="Sky Sports",
        article_title="Chelsea news",
        article_url="https://www.skysports.com/football/news/palmer",
        published_at=now_iso,
        confidence="medium",
    )
    meta = IntelRunMeta(
        gw=12,
        fetched_at=now_iso,
        ttl_seconds=21600,
        status="ok",
        sources_ok=["Sky Sports"],
        raw_count=10,
        filtered_count=2,
        extracted_count=2,
    )

    force_calls = 0

    async def fake_refresher(**kwargs) -> IntelRefreshResult:
        nonlocal force_calls
        is_force = bool(kwargs.get("force_refresh"))
        if is_force:
            force_calls += 1
        db.upsert_intel_items([saka_item, palmer_item])
        db.save_intel_run(meta)
        return IntelRefreshResult(
            items=[saka_item, palmer_item],
            meta=meta,
            from_cache=False,
            cooldown_hit=(is_force and force_calls > 1),
        )

    async def fake_fetch(team_id_or_url, *, demo: bool = False):
        return load_demo_snapshot()

    captured_prompts: list[str] = []

    class CapturingFastQALLM:
        async def complete(self, messages, tools):
            captured_prompts.append(messages[-1]["content"])
            return LLMResponse(
                content=json.dumps(
                    {
                        "qa_type": "captain",
                        "answer": "据 Sky Sports 报道 Saka 训练轻伤待评估，队长更稳妥选 Salah。",
                        "highlights": [{"label": "推荐队长", "value": "Salah", "note": "稳妥"}],
                    },
                    ensure_ascii=False,
                ),
                tool_calls=[],
            )

    app = create_app(
        storage=db,
        snapshot_fetcher=fake_fetch,
        llm_client_factory=lambda: CapturingFastQALLM(),
        intel_refresher=fake_refresher,
        enable_auto_intel=True,
    )
    client = TestClient(app)

    # 1. /api/snapshot returns immediately (non-blocking) and triggers background refresh;
    # subsequent /api/snapshot returns cached squad_intel (only Saka id=8, NOT Palmer id=16)
    snap_resp_cold = client.post("/api/snapshot", json={"team_id_or_url": "999001", "demo": False})
    assert snap_resp_cold.status_code == 200
    snap_resp = client.post("/api/snapshot", json={"team_id_or_url": "999001", "demo": False})
    assert snap_resp.status_code == 200
    snap_data = snap_resp.json()
    assert "8" in snap_data["squad_intel"]
    assert "16" not in snap_data["squad_intel"]
    assert snap_data["intel_meta"]["status"] == "ok"

    # 2. /api/intel/refresh works & returns cooldown message when hit
    ref1 = client.post("/api/intel/refresh", json={"team_id": 999001, "demo": False}).json()
    assert ref1["cooldown_hit"] is False
    assert "队内命中 1 条" in ref1["message"]

    ref2 = client.post("/api/intel/refresh", json={"team_id": 999001, "demo": False}).json()
    assert ref2["cooldown_hit"] is True
    assert "5 分钟" in ref2["message"]

    # 3. /api/agent/run injects squad-only intel into prompt without leaking Palmer
    ev_qa = _parse_sse(
        client.post(
            "/api/agent/run",
            json={
                "team_id": 999001,
                "demo": False,
                "user_constraints": "谁当队长最稳？",
                "intent_hint": "fast_qa",
            },
        ).text
    )
    assert ev_qa[-1][0] == "final"
    assert len(captured_prompts) == 1
    assert "Saka" in captured_prompts[0]
    assert "Sky Sports" in captured_prompts[0]
    assert "常规体能管理" not in captured_prompts[0]

    # 4. Toolbox surfaces intel_alert in evaluate_hold_baseline pain_points without changing xPts
    bundle = load_demo_snapshot()
    tb_with_intel = FPLToolbox(bundle, intel_by_player_id={8: saka_item})
    tb_plain = FPLToolbox(bundle)
    assert tb_with_intel.expected_pts(8) == tb_plain.expected_pts(8)
    baseline = tb_with_intel.evaluate_hold_baseline()
    assert any("Sky Sports" in p and "Saka" in p for p in baseline["pain_points"])


def test_v21_api_chat_explain_with_ledger_and_no_db_write(tmp_path: Path) -> None:
    from backend.agent import AgentOutputPayload, AgentRunResult, PrimaryMove

    db = SQLiteStorage(tmp_path / "chat_explain.db")
    bundle = load_demo_snapshot()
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
            reason_summary="净收益未达 2.0 分门槛。",
        ),
    )
    prev_res = AgentRunResult(
        status="ok",
        recommendation=prev_rec,
        validated_move_detail={"action_type": "hold", "net_pts_gain": 0.0},
    )
    db.save_decision_run("run-prev-1", bundle.snapshot, prev_res)

    captured_prompts: list[str] = []

    class CapturingChatLLM:
        async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
            captured_prompts.append(messages[-1]["content"])
            return LLMResponse(
                content="维持不动是因为换人净收益未达 2.0 分门槛，留着 2 个 FT 更灵活。",
                tool_calls=[],
            )

    async def fake_fetch(*a, **kw):
        return bundle

    app = create_app(
        storage=db,
        snapshot_fetcher=fake_fetch,
        llm_client_factory=lambda: CapturingChatLLM(),
        enable_auto_intel=False,
    )
    client = TestClient(app)
    client.post("/api/snapshot", json={"team_id_or_url": "", "demo": True})

    ev_ce = _parse_sse(
        client.post(
            "/api/agent/run",
            json={
                "team_id": 999001,
                "demo": True,
                "user_constraints": "为什么不换掉边缘球员？",
                "previous_run_id": "run-prev-1",
                "intent_hint": "chat_explain",
                "chat_history": [
                    {"role": "user", "content": "先体检一下"},
                    {"role": "assistant", "content": "本周建议完全不动"},
                ],
            },
        ).text
    )
    assert ev_ce[-1][0] == "final"
    assert ev_ce[-1][1]["mode"] == "chat_explain"
    assert "2.0 分门槛" in ev_ce[-1][1]["reply"]
    assert len(captured_prompts) == 1
    assert "本周建议完全不动" in captured_prompts[0]
    assert "先体检一下" in captured_prompts[0]
    # chat_explain must NOT write a new decision_runs row
    assert len(db.list_decision_runs(999001)) == 1


def test_calibrate_refetches_snapshot_when_cache_expired(tmp_path: Path) -> None:
    db = SQLiteStorage(tmp_path / "cal_cache_miss.db")
    bundle = load_demo_snapshot()
    fetch_calls = 0

    async def fake_fetch(*a, **kw):
        nonlocal fetch_calls
        fetch_calls += 1
        return bundle

    app = create_app(
        storage=db,
        snapshot_fetcher=fake_fetch,
        enable_auto_intel=False,
    )
    client = TestClient(app)

    # Simulate 15-minute cache expiry (no entry in bundle_cache)
    app.state.bundle_cache.clear()
    resp = client.post(
        "/api/calibrate",
        json={"team_id": 999001, "calibrated_ft": 4, "demo": True},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert fetch_calls == 1
    assert body["calibration"]["calibrated_ft"] == 4
    assert body["calibration"]["calibrated_ft_gw"] == bundle.snapshot.gw
    assert body["snapshot"] is not None
    assert body["snapshot"]["free_transfers"] == 4
    assert body["snapshot"]["ft_is_calibrated"] is True


def test_snapshot_intel_timeout_records_failed_meta_and_db_path_resolution(tmp_path: Path) -> None:
    import asyncio
    from backend.main import PROJECT_ROOT, _resolve_db_path

    # Relative DB_PATH resolves against PROJECT_ROOT; absolute path stays intact
    assert _resolve_db_path("data/onemove.db") == PROJECT_ROOT / "data" / "onemove.db"
    assert _resolve_db_path(str(tmp_path / "abs.db")) == tmp_path / "abs.db"

    db = SQLiteStorage(tmp_path / "intel_timeout.db")
    bundle = load_demo_snapshot()

    async def fake_fetch(*a, **kw):
        return bundle

    async def timeout_intel(**kw):
        raise asyncio.TimeoutError()

    app = create_app(
        storage=db,
        snapshot_fetcher=fake_fetch,
        intel_refresher=timeout_intel,
        enable_auto_intel=True,
    )
    client = TestClient(app)

    resp = client.post("/api/snapshot", json={"team_id_or_url": "999001", "demo": False})
    assert resp.status_code == 200
    assert db.get_intel_run(bundle.snapshot.gw) is not None
    assert db.get_intel_run(bundle.snapshot.gw).status == "failed"


def test_p2_greeting_exempt_from_limiter_intel_lock_and_safe_env_int(
    tmp_path: Path, monkeypatch
) -> None:
    from backend.main import _parse_env_int

    monkeypatch.setenv("MAX_DAILY_AGENT_RUNS", "")
    assert _parse_env_int("MAX_DAILY_AGENT_RUNS", 50) == 50
    monkeypatch.setenv("MAX_DAILY_AGENT_RUNS", "not-a-number")
    assert _parse_env_int("MAX_DAILY_AGENT_RUNS", 50) == 50
    monkeypatch.setenv("MAX_DAILY_AGENT_RUNS", "0")
    assert _parse_env_int("MAX_DAILY_AGENT_RUNS", 50, minimum=1) == 1

    db = SQLiteStorage(tmp_path / "p2_checks.db")
    bundle = load_demo_snapshot()

    async def fake_fetch(*a, **kw):
        return bundle

    app = create_app(
        storage=db,
        snapshot_fetcher=fake_fetch,
        enable_auto_intel=False,
        max_daily_runs=1,
        max_runs_per_ip_per_minute=1,
    )
    client = TestClient(app)
    client.post("/api/snapshot", json={"team_id_or_url": "", "demo": True})

    # 1. Zero-token greeting must NOT consume rate-limit quota (can send twice with cap=1)
    for _ in range(2):
        resp = client.post(
            "/api/agent/run",
            json={"team_id": 999001, "demo": True, "user_constraints": "你好"},
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        assert events[-1][1]["mode"] == "oos"
    assert app.state.limiter._daily_count == 0

    # 2. Per-GW concurrency lock on /api/intel/refresh returns 409
    app.state.active_intel_locks.add(bundle.snapshot.gw)
    try:
        lock_resp = client.post("/api/intel/refresh", json={"team_id": 999001, "demo": True})
        assert lock_resp.status_code == 409
    finally:
        app.state.active_intel_locks.discard(bundle.snapshot.gw)








