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

    review = compute_post_gw_review(rec, live, gw_finished=True)
    db.save_review(review)

    loaded = db.get_review("run-1")
    assert loaded is not None
    # Palmer(15) makes adopted_move score > hold_baseline_points
    assert loaded.actual_points > loaded.hold_baseline_points
    assert loaded.delta == loaded.actual_points - loaded.hold_baseline_points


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

    # GW12 is finished, GW3 is NOT finished
    async def fake_live(gw: int):
        live = {pid: (2, 90) for pid in bundle.universe.players}
        return (gw == 12), live

    created = asyncio.run(
        auto_review_pending_runs(db, bundle.snapshot.team_id, live_fetcher=fake_live, limit=2)
    )
    assert len(created) == 1
    assert created[0].run_id == "r-gw2"
    assert db.get_review("r-gw2") is not None
    assert db.get_review("r-gw3") is None


# ---------------------------------------------------------------------------
# 3. Failure cases
# ---------------------------------------------------------------------------


def test_unfinished_gw_and_missing_run_id_errors(tmp_path: Path) -> None:
    db = SQLiteStorage(tmp_path / "test.db")
    bundle = load_demo_snapshot()
    res = _make_sample_agent_result([12], [16], "transfer_1")
    run = db.save_decision_run("r-1", bundle.snapshot, res)

    with pytest.raises(StorageError) as exc_unfin:
        compute_post_gw_review(run, {}, gw_finished=False)
    assert "尚未全部结束" in exc_unfin.value.message

    with pytest.raises(StorageError) as exc_missing:
        db.get_decision_run("does-not-exist")
    assert "未找到" in exc_missing.value.message
