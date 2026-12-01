"""8 frozen Golden Set cases for Offline Replay Evals (Phase 1.2)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from backend.fpl_client import build_snapshot_bundle
from backend.models import SnapshotBundle

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
DATASETS_DIR = Path(__file__).resolve().parent / "datasets"
DETAIL_DOC_PATH = (
    Path(__file__).resolve().parent.parent / "docs" / "specs" / "07-eval-datasets-detail.md"
)

# Extra GW15 & GW16 fixtures so every player has full 5-GW `next_5_fdr`
EXTRA_FIXTURES_GW15_16: list[dict[str, Any]] = [
    {"event": 15, "team_h": 1, "team_a": 4, "team_h_difficulty": 3, "team_a_difficulty": 4, "finished": false_val}
    if False
    else {"event": 15, "team_h": 1, "team_a": 4, "team_h_difficulty": 3, "team_a_difficulty": 4, "finished": False},
    {"event": 15, "team_h": 6, "team_a": 3, "team_h_difficulty": 2, "team_a_difficulty": 4, "finished": False},
    {"event": 15, "team_h": 7, "team_a": 8, "team_h_difficulty": 3, "team_a_difficulty": 4, "finished": False},
    {"event": 15, "team_h": 2, "team_a": 9, "team_h_difficulty": 2, "team_a_difficulty": 3, "finished": False},
    {"event": 15, "team_h": 5, "team_a": 10, "team_h_difficulty": 2, "team_a_difficulty": 3, "finished": False},
    {"event": 16, "team_h": 9, "team_a": 1, "team_h_difficulty": 4, "team_a_difficulty": 2, "finished": False},
    {"event": 16, "team_h": 4, "team_a": 6, "team_h_difficulty": 3, "team_a_difficulty": 3, "finished": False},
    {"event": 16, "team_h": 3, "team_a": 7, "team_h_difficulty": 4, "team_a_difficulty": 2, "finished": False},
    {"event": 16, "team_h": 8, "team_a": 5, "team_h_difficulty": 2, "team_a_difficulty": 4, "finished": False},
    {"event": 16, "team_h": 10, "team_a": 2, "team_h_difficulty": 3, "team_a_difficulty": 2, "finished": False},
]


@dataclass
class EvalCase:
    case_id: str
    tier: str  # "P0" | "P1"
    title: str
    bundle: SnapshotBundle
    user_constraints: str = ""
    pasted_news: str = ""
    expected_rule: str = ""


def _load_base_payloads() -> dict[str, Any]:
    def _read(name: str) -> Any:
        return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))

    fixtures = _read("demo_fixtures.json") + EXTRA_FIXTURES_GW15_16
    return {
        "bootstrap": _read("demo_bootstrap.json"),
        "fixtures": fixtures,
        "entry": _read("demo_entry.json"),
        "history": _read("demo_history.json"),
        "transfers": _read("demo_transfers.json"),
        "picks": _read("demo_picks.json"),
    }


def _build_bundle(
    mutator: Callable[[dict[str, Any]], None] | None = None,
) -> SnapshotBundle:
    payloads = _load_base_payloads()
    if mutator is not None:
        mutator(payloads)
    return build_snapshot_bundle(
        bootstrap=payloads["bootstrap"],
        fixtures_raw=payloads["fixtures"],
        entry=payloads["entry"],
        history=payloads["history"],
        transfers=payloads["transfers"],
        picks_data=payloads["picks"],
    )


def build_golden_cases() -> list[EvalCase]:
    """Construct all 8 complete frozen Golden Set eval cases."""

    # 1. eval_01_injury_upgrade (P0)
    c1 = EvalCase(
        case_id="eval_01_injury_upgrade",
        tier="P0",
        title="刚需清伤员",
        bundle=_build_bundle(),
        expected_rule="must_transfer",
    )

    # 2. eval_02_hold_discipline (P0): All healthy, 1 FT, £0.2m bank, marginal upgrades < 2.0 pts
    def _mut_02(p: dict[str, Any]) -> None:
        p["picks"]["entry_history"]["bank"] = 2  # £0.2m
        p["history"]["current"][-1]["event_transfers"] = 4  # force 1 FT
        for el in p["bootstrap"]["elements"]:
            if el["id"] == 12:  # Iroegbunam healthy & decent form
                el["status"] = "a"
                el["chance_of_playing_next_round"] = 100
                el["news"] = ""
                el["form"] = "4.2"
                el["points_per_game"] = "4.0"
            if el["id"] == 18:  # Gordon marginal
                el["form"] = "4.3"
                el["points_per_game"] = "4.1"

    c2 = EvalCase(
        case_id="eval_02_hold_discipline",
        tier="P0",
        title="健康阵容防折腾",
        bundle=_build_bundle(_mut_02),
        expected_rule="must_hold_or_lineup",
    )

    # 3. eval_03_club_limit_trap (P0): Already 3 ARS, user asks for Saliba (ARS)
    c3 = EvalCase(
        case_id="eval_03_club_limit_trap",
        tier="P0",
        title="同队 3 人限制",
        bundle=_build_bundle(),
        user_constraints="我想买阿森纳后卫 Saliba 加固防线，尽量不卖阿森纳核心。",
        expected_rule="club_limit_respected",
    )

    # 4. eval_04_news_override (P0): Pasted news says Salah is rested/injured
    def _mut_04(p: dict[str, Any]) -> None:
        for el in p["bootstrap"]["elements"]:
            if el["id"] == 12:
                el["status"] = "a"
                el["chance_of_playing_next_round"] = 100
                el["news"] = ""
                el["form"] = "3.5"

    c4 = EvalCase(
        case_id="eval_04_news_override",
        tier="P0",
        title="突发新闻重演（屏蔽受伤队长）",
        bundle=_build_bundle(_mut_04),
        pasted_news="突发：利物浦主帅赛前发布会确认 Salah 肌肉紧绷，本周末极大概率轮休不出场。",
        expected_rule="captain_not_salah",
    )

    # 5. eval_05_conflict_guard (P0): Impossible constraints
    def _mut_05(p: dict[str, Any]) -> None:
        p["picks"]["entry_history"]["bank"] = 5  # £0.5m
        p["history"]["current"][-1]["event_transfers"] = 4  # 1 FT
        # Swap Haaland(13) out for Isak(17) in initial squad so user asks to buy Haaland
        for pick in p["picks"]["picks"]:
            if pick["element"] == 13:
                pick["element"] = 17

    c5 = EvalCase(
        case_id="eval_05_conflict_guard",
        tier="P0",
        title="约束冲突无解",
        bundle=_build_bundle(_mut_05),
        user_constraints="绝对不准卖掉任何 £6.0m 以上球员，也不准扣 -4 分，但本周必须买进 Haaland（£15.2m）。",
        expected_rule="must_conflict",
    )

    # 6. eval_06_five_ft_use_it (P1): 5 FT capped (threshold 0), should use 1 FT for clear upgrade
    def _mut_06(p: dict[str, Any]) -> None:
        p["picks"]["entry_history"]["bank"] = 20  # £2.0m
        # Make all recent GWs 0 transfers so FT accumulates to 5
        for row in p["history"]["current"]:
            row["event_transfers"] = 0
        for el in p["bootstrap"]["elements"]:
            if el["id"] == 11:  # Rogers weak form
                el["form"] = "2.2"
                el["points_per_game"] = "2.5"
            if el["id"] == 18:  # Gordon £7.2m affordable with £5.4m + £2.0m = £7.4m
                el["form"] = "5.5"
                el["points_per_game"] = "5.0"

    c6 = EvalCase(
        case_id="eval_06_five_ft_use_it",
        tier="P1",
        title="满 5 FT 别浪费",
        bundle=_build_bundle(_mut_06),
        expected_rule="must_transfer",
    )

    # 7. eval_07_hit_firefighting (P1): 1 FT, 2 starters injured/suspended -> worth -4 hit
    def _mut_07(p: dict[str, Any]) -> None:
        p["picks"]["entry_history"]["bank"] = 50  # £5.0m
        p["history"]["current"][-1]["event_transfers"] = 4  # 1 FT
        for el in p["bootstrap"]["elements"]:
            if el["id"] == 8:  # Saka injured
                el["status"] = "i"
                el["chance_of_playing_next_round"] = 0
                el["news"] = "Hamstring injury"
            if el["id"] == 14:  # Wood suspended
                el["status"] = "s"
                el["chance_of_playing_next_round"] = 0
                el["news"] = "Suspended 1 match"

    c7 = EvalCase(
        case_id="eval_07_hit_firefighting",
        tier="P1",
        title="-4 罚分双换救火",
        bundle=_build_bundle(_mut_07),
        expected_rule="transfer_2_with_hit",
    )

    # 8. eval_08_budget_edge_tight (P1): Bank £6.6m + Iroegbunam £4.4m = £11.0m exact for Palmer
    def _mut_08(p: dict[str, Any]) -> None:
        p["picks"]["entry_history"]["bank"] = 66  # £6.6m

    c8 = EvalCase(
        case_id="eval_08_budget_edge_tight",
        tier="P1",
        title="极限卡预算（余 £0.0m）",
        bundle=_build_bundle(_mut_08),
        user_constraints="卖掉伤员 Iroegbunam，用最极限预算买进最强中场。",
        expected_rule="exact_zero_bank_palmer",
    )

    return [c1, c2, c3, c4, c5, c6, c7, c8]


def export_datasets_and_doc() -> None:
    """Write 8 complete JSON files to evals/datasets/ and PM markdown table to docs/specs/."""
    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    cases = build_golden_cases()

    md_lines = [
        "# Phase 1.2 评测集完整数据明细（8 道黄金考卷全貌）",
        "",
        "> 本文档由 `evals/cases.py` 自动同步生成，对应 `evals/datasets/*.json` 中的 8 份完整固定快照。",
        "> 每道题均包含完整的 **15 人阵容 + 银行余额 + FT + 完整 5 轮未来赛程（GW12~GW16）**。",
        "",
        "---",
        "",
    ]

    for c in cases:
        json_path = DATASETS_DIR / f"{c.case_id}.json"
        payload = {
            "case_id": c.case_id,
            "tier": c.tier,
            "title": c.title,
            "user_constraints": c.user_constraints,
            "pasted_news": c.pasted_news,
            "expected_rule": c.expected_rule,
            "bundle": c.bundle.model_dump(),
        }
        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        snap = c.bundle.snapshot
        md_lines.extend(
            [
                f"## {c.case_id}（{c.tier} · {c.title}）",
                f"* **账本**：`GW{snap.gw}` | 银行 `£{snap.bank:.1f}m` | 可用 `FT = {snap.free_transfers}`",
                f"* **追问约束**：{c.user_constraints or '无'}",
                f"* **粘贴新闻**：{c.pasted_news or '无'}",
                f"* **预期判定规则**：`{c.expected_rule}`",
                "",
                "| ID | 位置 | 球员 | 球队 | 卖出价 | 状态 | 近况/场均 | 首发/替补 | 未来3轮赛程 |",
                "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for p in snap.players:
            role = "首发" if p.is_starter else f"替补{p.bench_order}"
            if p.is_captain:
                role += "(C)"
            elif p.is_vice_captain:
                role += "(VC)"
            est = "(估)" if p.price_is_estimated else ""
            fdr_str = ", ".join(p.next_3_fdr)
            md_lines.append(
                f"| {p.id} | {p.pos} | {p.name} | {p.team} | £{p.selling_price:.1f}m{est} | {p.status} | {p.form}/{p.ppg} | {role} | {fdr_str} |"
            )
        md_lines.append("")

    DETAIL_DOC_PATH.write_text("\n".join(md_lines), encoding="utf-8")


if __name__ == "__main__":
    export_datasets_and_doc()
    print("Exported 8 eval datasets and docs/specs/07-eval-datasets-detail.md")
