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

