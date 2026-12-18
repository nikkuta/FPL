"""Unit & rule-interception tests for Task 2 (backend.tools)."""

from __future__ import annotations

from backend.fpl_client import load_demo_snapshot
from backend.models import UniversePlayer
from backend.tools import FPLToolbox, OPENAI_TOOLS_SCHEMA


def _make_toolbox() -> FPLToolbox:
    bundle = load_demo_snapshot()
    return FPLToolbox(bundle)


# ---------------------------------------------------------------------------
# 1. Normal cases
# ---------------------------------------------------------------------------


def test_search_transfer_candidates_filters_squad_and_injured() -> None:
    tb = _make_toolbox()
    res = tb.search_transfer_candidates(position="MID", max_price=12.0)
    assert res["ok"] is True
    ids = [c["id"] for c in res["candidates"]]
    # Palmer (16, 11.0m) and Gordon (18, 7.2m) should appear; Saka (8) is already in squad; Iroegbunam (12) is injured & in squad
    assert 16 in ids
    assert 18 in ids
    assert 8 not in ids
    assert 12 not in ids


def test_get_player_detail_by_id_and_name() -> None:
    tb = _make_toolbox()
    res = tb.get_player_detail(player_name="Palmer")
    assert res["ok"] is True
    assert res["player"]["id"] == 16
    assert len(res["player"]["next_5_fdr"]) >= 3
    assert "DefCon" in res["player"]["note"]


def test_evaluate_hold_baseline_compares_as_is_vs_best_lineup() -> None:
    tb = _make_toolbox()
    res = tb.evaluate_hold_baseline()
    assert res["ok"] is True
    assert res["free_transfers"] == 3
    assert res["ft_threshold_pts"] == 2.0
    # Best no-transfer score should be >= as-is score
    assert res["best_no_transfer_score"] >= res["as_is_score"]
    assert res["recommended_no_transfer_lineup"]["captain"]["id"] == 9  # Salah highest xPts
    assert any("Iroegbunam" in note for note in res["pain_points"])


def test_simulate_transfer_1_valid_palmer_for_iroegbunam() -> None:
    tb = _make_toolbox()
    # Demo squad: bank=7.9, Iroegbunam(12) selling_price=4.4 -> available=12.3
    # Palmer(16) now_cost=11.0 -> new_bank=1.3, free_transfers=3 -> remaining_ft=2, hit_points=0
    res = tb.simulate_and_validate_move("transfer_1", out_ids=[12], in_ids=[16])
    assert res["valid"] is True
    assert res["new_bank"] == 1.3
    assert res["remaining_ft"] == 2
    assert res["hit_points"] == 0
    assert res["net_pts_gain"] > 0


def test_suggest_best_lineup_valid_formation_and_exclude() -> None:
    tb = _make_toolbox()
    squad_ids = [p.id for p in tb.snapshot.players]
    res = tb.suggest_best_lineup(squad_ids, exclude_player_ids=[9])  # Exclude Salah via news
    assert res["ok"] is True
    assert res["captain"]["id"] != 9
    assert len(res["starters"]) == 11
    assert len(res["bench"]) == 4


# ---------------------------------------------------------------------------
# 2. Boundary cases
# ---------------------------------------------------------------------------


def test_ft_5_threshold_is_zero_and_hit_points_calculated() -> None:
    bundle = load_demo_snapshot()
    bundle.snapshot.free_transfers = 5
    tb_5 = FPLToolbox(bundle)
    assert tb_5.evaluate_hold_baseline()["ft_threshold_pts"] == 0.0

    # With 1 FT, transfer_2 should incur 4 hit points
    bundle.snapshot.free_transfers = 1
    tb_1 = FPLToolbox(bundle)
    # Sell Iroegbunam (12, MID, 4.4) + Wood (14, FWD, 6.5) -> available = 7.9 + 4.4 + 6.5 = 18.8
    # Buy Gordon (18, MID, 7.2) + Isak (17, FWD, 8.5) -> cost = 15.7 -> valid, hit=4, rem_ft=0
    res = tb_1.simulate_and_validate_move("transfer_2", out_ids=[12, 14], in_ids=[18, 17])
    assert res["valid"] is True
    assert res["hit_points"] == 4
    assert res["remaining_ft"] == 0


def test_swap_within_maxed_out_club_allowed() -> None:
    tb = _make_toolbox()
    # Demo squad already has 3 ARS players: Raya(1), Gabriel(3), Saka(8).
    # Selling Gabriel(3, DEF, 6.3) and buying Saliba(19, DEF, 6.0) keeps ARS at 3 -> valid!
    res = tb.simulate_and_validate_move("transfer_1", out_ids=[3], in_ids=[19])
    assert res["valid"] is True
    # Note: upgrading/downgrading healthy Gabriel to Saliba should have negative or small gain -> advice_note triggered
    assert res["advice_note"] != ""


def test_get_player_detail_ambiguous_name() -> None:
    bundle = load_demo_snapshot()
    # Add a second "Gordon" to test ambiguity
    bundle.universe.players[999] = UniversePlayer(
        id=999,
        name="Gordon",
        full_name="Kaide Gordon",
        team_id=6,
        team="LIV",
        pos="MID",
        now_cost=4.5,
        status="a",
    )
    tb = FPLToolbox(bundle)
    res = tb.get_player_detail(player_name="Gordon")
    assert res["ok"] is False
    assert "匹配到多个球员" in res["error"]


# ---------------------------------------------------------------------------
# 3. Failure / rule-interception cases
# ---------------------------------------------------------------------------


def test_simulate_blocks_over_budget() -> None:
    bundle = load_demo_snapshot()
    bundle.snapshot.bank = 0.0  # Total available selling Iroegbunam = 4.4
    tb = FPLToolbox(bundle)
    res = tb.simulate_and_validate_move("transfer_1", out_ids=[12], in_ids=[16])  # Palmer 11.0
    assert res["valid"] is False
    assert "超预算" in res["error"]


def test_simulate_blocks_4th_player_from_same_club() -> None:
    tb = _make_toolbox()
    # Already 3 ARS (Raya, Gabriel, Saka). Selling Gvardiol (MCI, DEF) and buying Saliba (ARS, DEF) -> 4 ARS
    res = tb.simulate_and_validate_move("transfer_1", out_ids=[5], in_ids=[19])
    assert res["valid"] is False
    assert "ARS" in res["error"]
    assert "3 人" in res["error"]


def test_simulate_blocks_wrong_position_swap() -> None:
    tb = _make_toolbox()
    # Sell MID Iroegbunam(12), buy FWD Isak(17)
    res = tb.simulate_and_validate_move("transfer_1", out_ids=[12], in_ids=[17])
    assert res["valid"] is False
    assert "位置配额" in res["error"]


def test_search_candidates_low_budget_and_schema_present() -> None:
    tb = _make_toolbox()
    res = tb.search_transfer_candidates(position="FWD", max_price=3.0)
    assert res["ok"] is False
    assert "无可用健康候选人" in res["error"]
    assert len(OPENAI_TOOLS_SCHEMA) == 5


def test_role_tags_and_xgi_exposed_without_altering_expected_pts() -> None:
    bundle_plain = load_demo_snapshot()
    tb_plain = FPLToolbox(bundle_plain)
    palmer_pts_before = tb_plain.expected_pts(16)
    saka_pts_before = tb_plain.expected_pts(8)

    bundle_enriched = load_demo_snapshot()
    palmer = bundle_enriched.universe.players[16]
    palmer.penalties_order = 1
    palmer.corners_order = 1
    palmer.xgi_per_90 = 0.92
    palmer.starts_per_90 = 1.0
    palmer.role_tags = ["头号点球手", "主罚角球"]

    saka = bundle_enriched.universe.players[8]
    saka.penalties_order = 1
    saka.xgi_per_90 = 0.85
    saka.role_tags = ["头号点球手"]

    tb_enriched = FPLToolbox(bundle_enriched)

    # Core guardrail: compute_expected_pts must remain 100% invariant
    assert tb_enriched.expected_pts(16) == palmer_pts_before
    assert tb_enriched.expected_pts(8) == saka_pts_before

    # Exposed in search_transfer_candidates
    cand_res = tb_enriched.search_transfer_candidates(position="MID", max_price=12.0)
    palmer_cand = next(c for c in cand_res["candidates"] if c["id"] == 16)
    assert palmer_cand["role_tags"] == ["头号点球手", "主罚角球"]
    assert palmer_cand["xgi_per_90"] == 0.92

    # Exposed in get_player_detail
    detail_res = tb_enriched.get_player_detail(player_id=16)
    assert detail_res["ok"] is True
    assert detail_res["player"]["penalties_order"] == 1
    assert detail_res["player"]["role_tags"] == ["头号点球手", "主罚角球"]
    assert detail_res["player"]["xgi_per_90"] == 0.92
    assert detail_res["player"]["starts_per_90"] == 1.0

    # Exposed in suggest_best_lineup
    squad_ids = [p.id for p in bundle_enriched.snapshot.players]
    lineup_res = tb_enriched.suggest_best_lineup(squad_ids)
    saka_starter = next(p for p in lineup_res["starters"] if p["id"] == 8)
    assert saka_starter["role_tags"] == ["头号点球手"]
    assert saka_starter["xgi_per_90"] == 0.85


def test_ft_threshold_scales_per_free_transfer_used() -> None:
    # FT=2: transfer_1 -> 2.0, transfer_2 -> 4.0
    b2 = load_demo_snapshot()
    b2.snapshot.free_transfers = 2
    b2.snapshot.bank = 10.0
    tb2 = FPLToolbox(b2)
    r1 = tb2.simulate_and_validate_move("transfer_1", [12], [16])
    r2 = tb2.simulate_and_validate_move("transfer_2", [12, 14], [16, 17])
    assert r1["valid"] is True and r1["ft_threshold_pts"] == 2.0
    assert r2["valid"] is True and r2["ft_threshold_pts"] == 4.0

    # FT=1: transfer_2 uses 1 FT + 4 hit points -> ft_threshold_pts == 2.0 (no double counting)
    b1 = load_demo_snapshot()
    b1.snapshot.free_transfers = 1
    b1.snapshot.bank = 10.0
    tb1 = FPLToolbox(b1)
    r_hit = tb1.simulate_and_validate_move("transfer_2", [12, 14], [16, 17])
    assert r_hit["valid"] is True
    assert r_hit["hit_points"] == 4
    assert r_hit["ft_threshold_pts"] == 2.0

    # FT=5 (capped): 1st FT is free (0.0), 2nd FT costs 2.0
    b5 = load_demo_snapshot()
    b5.snapshot.free_transfers = 5
    b5.snapshot.bank = 10.0
    tb5 = FPLToolbox(b5)
    r5_1 = tb5.simulate_and_validate_move("transfer_1", [12], [16])
    r5_2 = tb5.simulate_and_validate_move("transfer_2", [12, 14], [16, 17])
    assert r5_1["valid"] is True and r5_1["ft_threshold_pts"] == 0.0
    assert r5_2["valid"] is True and r5_2["ft_threshold_pts"] == 2.0


def test_v22_multi_gw_horizon_and_fixture_swing() -> None:
    from backend.models import FixtureInfo
    from backend.tools import compute_fixture_swing, compute_horizon_pts

    bundle = load_demo_snapshot()
    next_gw = bundle.universe.next_gw  # 12
    # Clear existing fixtures and craft deterministic 5-GW fixtures for team 1 (turning_up) & team 2 (turning_down) & team 3 (dgw_ahead)
    bundle.universe.fixtures = [
        # Team 1: GW12=5 (hard), GW13=2, GW14=2, GW15=2 -> turning_up
        FixtureInfo(event=next_gw, team_h=1, team_a=9, team_h_difficulty=5, team_a_difficulty=3),
        FixtureInfo(event=next_gw + 1, team_h=1, team_a=9, team_h_difficulty=2, team_a_difficulty=3),
        FixtureInfo(event=next_gw + 2, team_h=1, team_a=9, team_h_difficulty=2, team_a_difficulty=3),
        FixtureInfo(event=next_gw + 3, team_h=1, team_a=9, team_h_difficulty=2, team_a_difficulty=3),
        # Team 2: GW12=2 (easy), GW13=4, GW14=5, GW15=4 -> turning_down
        FixtureInfo(event=next_gw, team_h=2, team_a=9, team_h_difficulty=2, team_a_difficulty=3),
        FixtureInfo(event=next_gw + 1, team_h=2, team_a=9, team_h_difficulty=4, team_a_difficulty=3),
        FixtureInfo(event=next_gw + 2, team_h=2, team_a=9, team_h_difficulty=5, team_a_difficulty=3),
        FixtureInfo(event=next_gw + 3, team_h=2, team_a=9, team_h_difficulty=4, team_a_difficulty=3),
        # Team 3: DGW in GW13 -> dgw_ahead
        FixtureInfo(event=next_gw, team_h=3, team_a=9, team_h_difficulty=3, team_a_difficulty=3),
        FixtureInfo(event=next_gw + 1, team_h=3, team_a=9, team_h_difficulty=2, team_a_difficulty=3),
        FixtureInfo(event=next_gw + 1, team_h=3, team_a=10, team_h_difficulty=2, team_a_difficulty=3),
    ]
    p_up = next(p for p in bundle.universe.players.values() if p.team_id == 1)
    p_down = next(p for p in bundle.universe.players.values() if p.team_id == 2)
    p_dgw = next(p for p in bundle.universe.players.values() if p.team_id == 3)

    assert compute_fixture_swing(p_up, bundle)[0] == "turning_up"
    assert compute_fixture_swing(p_down, bundle)[0] == "turning_down"
    assert compute_fixture_swing(p_dgw, bundle)[0] == "dgw_ahead"

    h3_up = compute_horizon_pts(p_up, bundle, horizon=3)
    h5_up = compute_horizon_pts(p_up, bundle, horizon=5)
    assert h5_up > h3_up > 0

    tb = FPLToolbox(bundle)
    base = tb.evaluate_hold_baseline()
    assert base["squad_3gw_pts"] > 0
    assert "FT" in base["roll_ft_hint"]
    assert len(base["swing_alerts"]) > 0

    sim = tb.simulate_and_validate_move("transfer_1", [12], [16])
    assert sim["valid"] is True
    assert "horizon_3gw_net_gain" in sim
    assert "horizon_5gw_net_gain" in sim
    assert sim["out_players"][0]["fixture_swing_label"] != ""
    assert sim["in_players"][0]["fixture_swing_label"] != ""


def test_b29_delay_1gw_baseline_and_guards() -> None:
    from backend.models import FixtureInfo

    bundle = load_demo_snapshot()
    next_gw = bundle.universe.next_gw
    # Pick squad MID (id=12, team_id=4) and candidate MID (id=16, team_id=5) with equal base form/ppg
    out_p = bundle.universe.players[12]
    in_p = bundle.universe.players[16]
    out_p.form = 5.0
    out_p.ppg = 5.0
    out_p.status = "a"
    in_p.form = 5.0
    in_p.ppg = 5.0
    in_p.status = "a"

    # Craft fixtures: out_p has easy GW12 (diff=2) then hard (diff=5); in_p has hard GW12 (diff=5) then easy (diff=2)
    bundle.universe.fixtures = [
        f
        for f in bundle.universe.fixtures
        if f.team_h not in (out_p.team_id, in_p.team_id)
        and f.team_a not in (out_p.team_id, in_p.team_id)
    ] + [
        FixtureInfo(event=next_gw, team_h=out_p.team_id, team_a=99, team_h_difficulty=2, team_a_difficulty=3),
        FixtureInfo(event=next_gw + 1, team_h=out_p.team_id, team_a=99, team_h_difficulty=5, team_a_difficulty=3),
        FixtureInfo(event=next_gw + 2, team_h=out_p.team_id, team_a=99, team_h_difficulty=5, team_a_difficulty=3),
        FixtureInfo(event=next_gw, team_h=in_p.team_id, team_a=99, team_h_difficulty=5, team_a_difficulty=3),
        FixtureInfo(event=next_gw + 1, team_h=in_p.team_id, team_a=99, team_h_difficulty=2, team_a_difficulty=3),
        FixtureInfo(event=next_gw + 2, team_h=in_p.team_id, team_a=99, team_h_difficulty=2, team_a_difficulty=3),
    ]

    # 1. Normal case (FT=2 < 5, out_p healthy): delay 1 GW beats transferring now
    bundle.snapshot.free_transfers = 2
    tb = FPLToolbox(bundle)
    sim = tb.simulate_and_validate_move("transfer_1", [12], [16])
    assert sim["valid"] is True
    assert sim["delay_1gw_3gw_net_gain"] is not None
    assert sim["delay_1gw_3gw_net_gain"] > sim["horizon_3gw_net_gain"]
    assert "延迟 1 轮再换" in sim["advice_note"]

    # 2. Guard case A: FT=5 at cap -> delay_1gw_3gw_net_gain is None
    bundle.snapshot.free_transfers = 5
    tb_cap = FPLToolbox(bundle)
    sim_cap = tb_cap.simulate_and_validate_move("transfer_1", [12], [16])
    assert sim_cap["valid"] is True
    assert sim_cap["delay_1gw_3gw_net_gain"] is None

    # 3. Guard case B: out_p excluded (injured/unavailable) -> delay_1gw_3gw_net_gain is None
    bundle.snapshot.free_transfers = 2
    tb_inj = FPLToolbox(bundle)
    sim_inj = tb_inj.simulate_and_validate_move("transfer_1", [12], [16], exclude_player_ids=[12])
    assert sim_inj["valid"] is True
    assert sim_inj["delay_1gw_3gw_net_gain"] is None




