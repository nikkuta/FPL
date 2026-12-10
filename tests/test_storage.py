"""Unit & fault-injection tests for Task 4 (backend.storage)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.agent import AgentOutputPayload, AgentRunResult, PrimaryMove
from backend.fpl_client import load_demo_snapshot
from backend.storage import (
    PostGWReview,
    SQLiteStorage,
    StorageError,
    apply_calibration,
    auto_review_pending_runs,
    compute_post_gw_review,
)
from backend.tools import FPLToolbox


def _make_sample_agent_result(out_ids: list[int], in_ids: list[int], action_type: str) -> AgentRunResult:
    bundle = load_demo_snapshot()
    tb = FPLToolbox(bundle)
    sim = tb.simulate_and_validate_move(action_type, out_ids=out_ids, in_ids=in_ids)  # type: ignore[arg-type]
    assert sim["valid"] is True

    payload = AgentOutputPayload(
        status="ok",
        diagnosis=["测试体检"],
        primary_move=PrimaryMove(
            action_type=action_type,  # type: ignore[arg-type]
            out_ids=out_ids,
            in_ids=in_ids,
            new_bank=sim["new_bank"],
            remaining_ft=sim["remaining_ft"],
            hit_points=sim["hit_points"],
            captain_name=sim["lineup"]["captain"]["name"],
            vice_captain_name=sim["lineup"]["vice_captain"]["name"],
            headline="测试建议",
            reason_summary="测试理由",
        ),
    )
    return AgentRunResult(status="ok", recommendation=payload, validated_move_detail=sim)


# ---------------------------------------------------------------------------
# 1. Normal cases
# ---------------------------------------------------------------------------


def test_calibration_save_load_and_apply(tmp_path: Path) -> None:
    db = SQLiteStorage(tmp_path / "test.db")
    bundle = load_demo_snapshot()
    snap = bundle.snapshot

    db.save_calibration(
        snap.team_id,
        calibrated_ft=2,
        selling_price_overrides={9: 12.6},  # Salah calibrated from 12.9 to 12.6
    )
    cal = db.get_calibration(snap.team_id)
    assert cal is not None
    assert cal.calibrated_ft == 2

    updated = apply_calibration(snap, cal)
    assert updated.free_transfers == 2
    assert updated.ft_is_calibrated is True
    salah = next(p for p in updated.players if p.id == 9)
    assert salah.selling_price == 12.6
    assert salah.price_is_estimated is False


def test_save_decision_run_update_action_and_post_gw_review_with_subs(tmp_path: Path) -> None:
    db = SQLiteStorage(tmp_path / "test.db")
    bundle = load_demo_snapshot()
    snap = bundle.snapshot

    # Recommended move: sell Iroegbunam(12), buy Palmer(16)
    res = _make_sample_agent_result([12], [16], "transfer_1")
    rec = db.save_decision_run("run-1", snap, res, user_constraints="测试约束")
    assert rec.user_action == "pending"

    rec = db.update_user_action("run-1", "adopted_move")
    assert rec.user_action == "adopted_move"

    # Build live scores:
    # Original captain Salah(9) plays 0 mins -> VC Saka(8) gets 2x (10*2=20 instead of 10)!
    # Original starter Joao Pedro(15) plays 0 mins -> bench #2 Aina(6, DEF) subs in (6 pts)!
    # Palmer(16) scores 15 pts!
    live: dict[int, tuple[int, int]] = {p.id: (2, 90) for p in snap.players}
    live[9] = (0, 0)    # Salah absent
    live[8] = (10, 90)  # Saka VC
    live[15] = (0, 0)   # Joao Pedro absent
    live[6] = (6, 90)   # Aina on bench
    live[16] = (15, 90) # Palmer bought in!

    review = compute_post_gw_review(rec, live, gw_finished=True, gw_average_points=51)
    db.save_review(review)

    loaded = db.get_review("run-1")
    assert loaded is not None
    # Palmer(15) makes adopted_move score > hold_baseline_points
    assert loaded.actual_points > loaded.hold_baseline_points
    assert loaded.delta == loaded.actual_points - loaded.hold_baseline_points
    assert loaded.gw_average_points == 51
    assert loaded.delta_vs_average == loaded.actual_points - 51


# ---------------------------------------------------------------------------
# 2. Boundary cases: idempotency, adopted_hold, hit deduction, lazy auto-review
# ---------------------------------------------------------------------------


def test_idempotent_save_and_adopted_hold_and_hit_deduction(tmp_path: Path) -> None:
    db = SQLiteStorage(tmp_path / "test.db")
    bundle = load_demo_snapshot()
    bundle.snapshot.free_transfers = 1  # So transfer_2 has hit_points = 4
    tb = FPLToolbox(bundle)
    sim = tb.simulate_and_validate_move("transfer_2", out_ids=[12, 14], in_ids=[18, 17])
    assert sim["hit_points"] == 4

    payload = AgentOutputPayload(
        status="ok",
        diagnosis=["双换"],
        primary_move=PrimaryMove(
            action_type="transfer_2",
            out_ids=[12, 14],
            in_ids=[18, 17],
            new_bank=sim["new_bank"],
            remaining_ft=sim["remaining_ft"],
            hit_points=4,
            captain_name=sim["lineup"]["captain"]["name"],
            vice_captain_name=sim["lineup"]["vice_captain"]["name"],
            headline="双换",
            reason_summary="测试扣4分",
        ),
    )
    res = AgentRunResult(status="ok", recommendation=payload, validated_move_detail=sim)

    # Save twice with same run_id -> idempotent!
    db.save_decision_run("run-dup", bundle.snapshot, res)
    db.save_decision_run("run-dup", bundle.snapshot, res, user_action="adopted_move")
    assert len(db.list_decision_runs(bundle.snapshot.team_id)) == 1

    run = db.get_decision_run("run-dup")
    # Every player scores 2 pts for 90 mins -> both lineups score 12*2=24, minus 4 hit = 20!
    live = {pid: (2, 90) for pid in bundle.universe.players}
    rev_hit = compute_post_gw_review(run, live, gw_finished=True)
    assert rev_hit.hold_baseline_points == 24
    assert rev_hit.actual_points == 20
    assert rev_hit.delta == -4
    assert rev_hit.gw_average_points is None
    assert rev_hit.delta_vs_average is None

    # If user chose adopted_hold -> delta == 0
    run_hold = db.update_user_action("run-dup", "adopted_hold")
    rev_hold = compute_post_gw_review(run_hold, live, gw_finished=True)
    assert rev_hold.actual_points == rev_hold.hold_baseline_points
    assert rev_hold.delta == 0


def test_lazy_auto_review_skips_unfinished_and_caps_at_2(tmp_path: Path) -> None:
    db = SQLiteStorage(tmp_path / "test.db")
    bundle = load_demo_snapshot()
    res = _make_sample_agent_result([12], [16], "transfer_1")

    db.save_decision_run("r-gw2", bundle.snapshot, res, user_action="adopted_move")
    snap_gw3 = bundle.snapshot.model_copy(update={"gw": 3})
    db.save_decision_run("r-gw3", snap_gw3, res, user_action="adopted_move")

    # GW12 is finished (with average 52), GW3 is NOT finished
    async def fake_live(gw: int):
        live = {pid: (2, 90) for pid in bundle.universe.players}
        return (gw == 12), live, (52 if gw == 12 else None)

    created = asyncio.run(
        auto_review_pending_runs(db, bundle.snapshot.team_id, live_fetcher=fake_live, limit=2)
    )
    assert len(created) == 1
    assert created[0].run_id == "r-gw2"
    saved = db.get_review("r-gw2")
    assert saved is not None
    assert saved.gw_average_points == 52
    assert saved.delta_vs_average == saved.actual_points - 52
    assert db.get_review("r-gw3") is None


def test_fetch_gw_live_scores_extracts_average_and_migrates_legacy_db(tmp_path: Path) -> None:
    import sqlite3
    import httpx
    from backend.storage import fetch_gw_live_scores

    # 1. Verify fetch_gw_live_scores parses average_entry_score from bootstrap-static
    def handler(request: httpx.Request) -> httpx.Response:
        if "bootstrap-static" in str(request.url):
            return httpx.Response(
                200,
                json={"events": [{"id": 12, "finished": True, "average_entry_score": 54}]},
            )
        return httpx.Response(
            200,
            json={"elements": [{"id": 16, "stats": {"total_points": 15, "minutes": 90}}]},
        )

    finished, scores, avg_pts = asyncio.run(
        fetch_gw_live_scores(12, transport=httpx.MockTransport(handler))
    )
    assert finished is True
    assert scores[16] == (15, 90)
    assert avg_pts == 54

    # 2. Verify legacy SQLite table without average columns auto-migrates cleanly
    legacy_db_path = tmp_path / "legacy.db"
    with sqlite3.connect(legacy_db_path) as conn:
        conn.execute(
            """
            CREATE TABLE post_gw_reviews (
                run_id TEXT PRIMARY KEY,
                gw INTEGER NOT NULL,
                actual_points INTEGER NOT NULL,
                hold_baseline_points INTEGER NOT NULL,
                delta INTEGER NOT NULL,
                bad_case_tag TEXT NOT NULL DEFAULT '',
                reviewed_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "INSERT INTO post_gw_reviews VALUES ('old-1', 11, 60, 50, 10, '', '2026-01-01T00:00:00Z')"
        )

    migrated = SQLiteStorage(legacy_db_path)
    old_rev = migrated.get_review("old-1")
    assert old_rev is not None
    assert old_rev.actual_points == 60
    assert old_rev.gw_average_points is None
    assert old_rev.delta_vs_average is None


# ---------------------------------------------------------------------------
# 3. Failure cases
# ---------------------------------------------------------------------------


def test_unfinished_gw_and_missing_run_id_errors(tmp_path: Path) -> None:
    db = SQLiteStorage(tmp_path / "test.db")
    bundle = load_demo_snapshot()
    res = _make_sample_agent_result([12], [16], "transfer_1")
    run_pending = db.save_decision_run("r-1", bundle.snapshot, res)

    with pytest.raises(StorageError) as exc_pending:
        compute_post_gw_review(run_pending, {}, gw_finished=True)
    assert exc_pending.value.status_code == 400
    assert "仅已确认采纳" in exc_pending.value.message

    run = db.update_user_action("r-1", "adopted_move")
    with pytest.raises(StorageError) as exc_unfin:
        compute_post_gw_review(run, {}, gw_finished=False)
    assert exc_unfin.value.status_code == 409
    assert "尚未全部结束" in exc_unfin.value.message

    with pytest.raises(StorageError) as exc_missing:
        db.get_decision_run("does-not-exist")
    assert "未找到" in exc_missing.value.message


def test_b04_single_confirmed_per_gw_and_skip_pending_auto_review(tmp_path: Path) -> None:
    db = SQLiteStorage(tmp_path / "test.db")
    bundle = load_demo_snapshot()
    res = _make_sample_agent_result([12], [16], "transfer_1")

    db.save_decision_run("run-a", bundle.snapshot, res)
    db.save_decision_run("run-b", bundle.snapshot, res)

    # Pure pending runs must never enter auto-review
    async def fake_live(gw: int) -> tuple[bool, dict[int, tuple[int, int]]]:
        return True, {i: (5, 90) for i in range(1, 20)}

    reviews_pending = asyncio.run(
        auto_review_pending_runs(db, bundle.snapshot.team_id, live_fetcher=fake_live, limit=5)
    )
    assert reviews_pending == []

    # Confirm run-b first, then change mind and confirm older run-a -> run-b becomes ignored
    db.update_user_action("run-b", "adopted_move")
    db.update_user_action("run-a", "adopted_hold")

    assert db.get_decision_run("run-b").user_action == "ignored"
    assert db.get_decision_run("run-a").user_action == "adopted_hold"

    unreviewed = db.list_unreviewed_runs(bundle.snapshot.team_id, limit=5)
    assert [r.run_id for r in unreviewed] == ["run-a"]

    reviews = asyncio.run(
        auto_review_pending_runs(db, bundle.snapshot.team_id, live_fetcher=fake_live, limit=5)
    )
    assert [rv.run_id for rv in reviews] == ["run-a"]


# ---------------------------------------------------------------------------
# 4. V2.0 Step 2: GW Intel Cache & Deadline-Aware TTL
# ---------------------------------------------------------------------------


def test_intel_dynamic_ttl_freshness_and_manual_cooldown() -> None:
    from datetime import datetime, timezone
    from backend.models import IntelRunMeta
    from backend.storage import (
        INTEL_TTL_NORMAL_SECONDS,
        INTEL_TTL_PRE_DEADLINE_SECONDS,
        compute_intel_ttl_seconds,
        is_in_manual_refresh_cooldown,
        is_intel_run_fresh,
    )

    deadline = "2026-12-05T11:00:00Z"

    # 30 hours before deadline -> 6h TTL
    now_normal = datetime(2026, 12, 4, 5, 0, tzinfo=timezone.utc)
    assert compute_intel_ttl_seconds(deadline, now=now_normal) == INTEL_TTL_NORMAL_SECONDS

    # 10 hours before deadline -> 2h TTL
    now_pre = datetime(2026, 12, 5, 1, 0, tzinfo=timezone.utc)
    assert compute_intel_ttl_seconds(deadline, now=now_pre) == INTEL_TTL_PRE_DEADLINE_SECONDS

    # Missing or invalid deadline safely falls back to 6h
    assert compute_intel_ttl_seconds(None, now=now_pre) == INTEL_TTL_NORMAL_SECONDS
    assert compute_intel_ttl_seconds("not-a-date", now=now_pre) == INTEL_TTL_NORMAL_SECONDS

    # Run fetched 3h before now_pre: fresh under 6h, but stale under 2h pre-deadline window!
    run = IntelRunMeta(
        gw=15,
        fetched_at="2026-12-04T22:00:00Z",
        ttl_seconds=INTEL_TTL_NORMAL_SECONDS,
        status="ok",
    )
    assert is_intel_run_fresh(run, deadline_time=None, now=now_pre) is True
    assert is_intel_run_fresh(run, deadline_time=deadline, now=now_pre) is False

    # Manual refresh cooldown: 2 min ago -> in cooldown; 6 min ago -> allowed
    recent_run = IntelRunMeta(
        gw=15,
        fetched_at="2026-12-05T00:58:00Z",
        ttl_seconds=INTEL_TTL_PRE_DEADLINE_SECONDS,
        status="ok",
    )
    older_run = IntelRunMeta(
        gw=15,
        fetched_at="2026-12-05T00:54:00Z",
        ttl_seconds=INTEL_TTL_PRE_DEADLINE_SECONDS,
        status="ok",
    )
    assert is_in_manual_refresh_cooldown(recent_run, now=now_pre) is True
    assert is_in_manual_refresh_cooldown(older_run, now=now_pre) is False


def test_intel_incremental_upsert_latest_wins_and_72h_retention(tmp_path: Path) -> None:
    from datetime import datetime, timezone
    from backend.models import IntelItem, IntelRunMeta

    db = SQLiteStorage(tmp_path / "intel.db")

    meta = IntelRunMeta(
        gw=15,
        fetched_at="2026-12-04T15:00:00Z",
        ttl_seconds=21600,
        status="ok",
        sources_ok=["Sky Sports", "Fantasy Football Scout"],
        sources_failed=["BBC Sport: timeout"],
        raw_count=60,
        filtered_count=18,
        extracted_count=2,
    )
    db.save_intel_run(meta)
    loaded_meta = db.get_intel_run(15)
    assert loaded_meta is not None
    assert loaded_meta.sources_ok == ["Sky Sports", "Fantasy Football Scout"]
    assert loaded_meta.sources_failed == ["BBC Sport: timeout"]

    # Pass 1: Saka injured at 14:00
    saka_injury = IntelItem(
        gw=15,
        player_id=8,
        player_name="Saka",
        team="ARS",
        signal_type="injury",
        risk_level="medium",
        summary_zh="训练轻微磕碰，赛前再评估",
        evidence_snippet="Saka suffered a slight knock in training.",
        source_name="Sky Sports",
        article_title="Arsenal team news",
        article_url="https://www.skysports.com/football/news/1",
        published_at="2026-12-04T14:00:00Z",
        confidence="high",
    )
    assert db.upsert_intel_items([saka_injury]) == 1

    # Pass 2: Next refresh only returns Haaland (17:30); Saka must NOT be lost!
    haaland_rot = IntelItem(
        gw=15,
        player_id=14,
        player_name="Haaland",
        team="MCI",
        signal_type="rotation",
        risk_level="high",
        summary_zh="周中踢满全场，本轮可能轮休",
        evidence_snippet="Haaland could be rested after playing 90 minutes midweek.",
        source_name="Fantasy Football Scout",
        article_title="Man City press conference",
        article_url="https://www.fantasyfootballscout.co.uk/2026/12/04/city",
        published_at="2026-12-04T17:30:00Z",
        confidence="medium",
    )
    assert db.upsert_intel_items([haaland_rot]) == 1

    now = datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)
    items = db.list_intel_items(15, now=now)
    assert {i.player_id for i in items} == {8, 14}

    # Pass 3: Newer update for Saka (19:00 return) overwrites 14:00 injury
    saka_return = saka_injury.model_copy(
        update={
            "signal_type": "return",
            "risk_level": "low",
            "summary_zh": "已参加赛前合练，预计可正常出战",
            "published_at": "2026-12-04T19:00:00Z",
        }
    )
    assert db.upsert_intel_items([saka_return]) == 1
    by_pid = {i.player_id: i for i in db.list_intel_items(15, now=now)}
    assert by_pid[8].signal_type == "return"
    assert by_pid[8].risk_level == "low"

    # Pass 4: Older stale report for Saka (15:00) must NOT overwrite newer 19:00 return
    saka_older = saka_injury.model_copy(update={"published_at": "2026-12-04T15:00:00Z"})
    assert db.upsert_intel_items([saka_older]) == 0
    by_pid = {i.player_id: i for i in db.list_intel_items(15, now=now)}
    assert by_pid[8].signal_type == "return"

    # Pass 5: 72h retention window filters out expired items & isolates across GWs
    old_item = saka_injury.model_copy(
        update={"player_id": 9, "player_name": "Salah", "published_at": "2026-12-01T10:00:00Z"}
    )
    other_gw_item = saka_injury.model_copy(update={"gw": 14, "player_id": 99})
    db.upsert_intel_items([old_item, other_gw_item])

    active_gw15 = db.list_intel_items(15, retention_hours=72, now=now)
    assert {i.player_id for i in active_gw15} == {8, 14}


def test_decision_run_audit_trail_persistence_and_migration(tmp_path: Path) -> None:
    import sqlite3
    from backend.agent import TokenUsage
    from backend.models import IntelItem

    db_path = tmp_path / "audit.db"
    # Simulate legacy DB created without B-23 columns
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE decision_runs (
                run_id TEXT PRIMARY KEY,
                team_id INTEGER NOT NULL,
                gw INTEGER NOT NULL,
                snapshot_json TEXT NOT NULL,
                user_constraints TEXT NOT NULL DEFAULT '',
                pasted_news TEXT NOT NULL DEFAULT '',
                recommendation_json TEXT,
                validated_move_json TEXT,
                reasoning_trace_json TEXT NOT NULL DEFAULT '[]',
                user_action TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            );
            """
        )

    bundle = load_demo_snapshot()
    db = SQLiteStorage(db_path)

    intel = IntelItem(
        gw=bundle.snapshot.gw,
        player_id=9,
        player_name="Salah",
        team="LIV",
        signal_type="injury",
        risk_level="high",
        summary_zh="赛前缺席合练",
        evidence_snippet="Salah missed training.",
        source_name="Sky Sports",
        article_title="Liverpool team news",
        article_url="https://www.skysports.com/football/news/2",
        published_at="2026-12-05T10:00:00Z",
        confidence="high",
    )
    res = AgentRunResult(
        status="ok",
        model_name="deepseek-flash",
        prompt_version="v2.2#abc123",
        latency_ms=1450,
        token_usage=TokenUsage(prompt_tokens=800, completion_tokens=150, total_tokens=950),
    )

    saved = db.save_decision_run(
        "run-audit-1",
        bundle.snapshot,
        res,
        intel_snapshot=[intel],
    )
    assert saved.model_name == "deepseek-flash"
    assert saved.prompt_version == "v2.2#abc123"
    assert saved.latency_ms == 1450
    assert saved.token_usage.total_tokens == 950
    assert len(saved.intel_snapshot) == 1
    assert saved.intel_snapshot[0].player_name == "Salah"


