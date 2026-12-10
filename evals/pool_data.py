"""Controlled 85+ player pool & 5-GW fixture expansion for Offline Replay Evals (B-16)."""

from __future__ import annotations

from typing import Any

EXTRA_TEAMS: list[dict[str, Any]] = [
    {"id": 11, "short_name": "TOT"},
    {"id": 12, "short_name": "MUN"},
    {"id": 13, "short_name": "BRE"},
    {"id": 14, "short_name": "CRY"},
]

# Full GW12-GW16 fixtures for teams 11..14 so every expanded player has 5-GW next_5_fdr
EXTRA_TEAM_FIXTURES: list[dict[str, Any]] = [
    {"event": 12, "team_h": 11, "team_a": 12, "team_h_difficulty": 3, "team_a_difficulty": 3, "finished": False},
    {"event": 12, "team_h": 13, "team_a": 14, "team_h_difficulty": 2, "team_a_difficulty": 3, "finished": False},
    {"event": 13, "team_h": 12, "team_a": 13, "team_h_difficulty": 2, "team_a_difficulty": 4, "finished": False},
    {"event": 13, "team_h": 14, "team_a": 11, "team_h_difficulty": 4, "team_a_difficulty": 2, "finished": False},
    {"event": 14, "team_h": 11, "team_a": 13, "team_h_difficulty": 2, "team_a_difficulty": 4, "finished": False},
    {"event": 14, "team_h": 14, "team_a": 12, "team_h_difficulty": 3, "team_a_difficulty": 3, "finished": False},
    {"event": 15, "team_h": 12, "team_a": 11, "team_h_difficulty": 3, "team_a_difficulty": 3, "finished": False},
    {"event": 15, "team_h": 14, "team_a": 13, "team_h_difficulty": 2, "team_a_difficulty": 3, "finished": False},
    {"event": 16, "team_h": 13, "team_a": 12, "team_h_difficulty": 3, "team_a_difficulty": 3, "finished": False},
    {"event": 16, "team_h": 11, "team_a": 14, "team_h_difficulty": 2, "team_a_difficulty": 4, "finished": False},
]


def _p(
    pid: int,
    web_name: str,
    team_id: int,
    pos_type: int,
    cost_tenths: int,
    form: str,
    ppg: str,
    *,
    status: str = "a",
    chance: int = 100,
    news: str = "",
    minutes: int = 880,
    selected: str = "8.5",
    defcon: int = 20,
    pen_order: int | None = None,
    xgi90: float = 0.25,
    starts90: float = 0.88,
) -> dict[str, Any]:
    return {
        "id": pid,
        "web_name": web_name,
        "first_name": web_name,
        "second_name": web_name,
        "team": team_id,
        "element_type": pos_type,
        "now_cost": cost_tenths,
        "status": status,
        "chance_of_playing_next_round": chance,
        "news": news,
        "form": form,
        "points_per_game": ppg,
        "total_points": int(float(ppg) * 10),
        "minutes": minutes,
        "selected_by_percent": selected,
        "defensive_contribution": defcon,
        "penalties_order": pen_order,
        "xgi_per_90": xgi90,
        "starts_per_90": starts90,
    }


# 68 extra players (IDs 20..87) -> total 87 players across 14 teams and all 4 positions
EXTRA_ELEMENTS: list[dict[str, Any]] = [
    # --- GKP (10 players: 20..29) ---
    _p(20, "Alisson", 6, 1, 55, "4.4", "4.3", defcon=0, xgi90=0.0),
    _p(21, "Ederson", 7, 1, 55, "4.1", "4.0", defcon=0, xgi90=0.0),
    _p(22, "Martinez", 2, 1, 50, "4.0", "3.9", defcon=0, xgi90=0.0),
    _p(23, "Pickford", 5, 1, 49, "4.2", "3.8", defcon=0, xgi90=0.0),
    _p(24, "Sanchez", 4, 1, 48, "3.9", "3.7", defcon=0, xgi90=0.0),
    _p(25, "Pope", 8, 1, 50, "4.1", "4.0", defcon=0, xgi90=0.0),
    _p(26, "Sels", 9, 1, 47, "4.3", "4.1", defcon=0, xgi90=0.0),
    _p(27, "Vicario", 11, 1, 50, "3.8", "3.7", defcon=0, xgi90=0.0),
    _p(28, "Onana", 12, 1, 51, "4.2", "4.0", defcon=0, xgi90=0.0),
    _p(29, "Fabianski", 10, 1, 40, "2.4", "2.5", minutes=360, starts90=0.4, defcon=0, xgi90=0.0),

    # --- DEF (20 players: 30..49) ---
    _p(30, "Virgil", 6, 2, 62, "4.7", "4.5", defcon=64, xgi90=0.12),
    _p(31, "Konate", 6, 2, 53, "4.1", "4.0", defcon=54, xgi90=0.08),
    _p(32, "Colwill", 4, 2, 46, "3.6", "3.5", defcon=48, xgi90=0.07),
    _p(33, "Gusto", 4, 2, 50, "3.8", "3.6", defcon=42, xgi90=0.18),
    _p(34, "Porro", 11, 2, 55, "4.3", "4.1", defcon=45, xgi90=0.22),
    _p(35, "Romero", 11, 2, 50, "3.4", "3.5", status="d", chance=50, news="Toe knock - 50%", defcon=50, xgi90=0.09),
    _p(36, "Mazraoui", 12, 2, 47, "4.0", "3.8", defcon=49, xgi90=0.11),
    _p(37, "Dalot", 12, 2, 52, "3.9", "3.7", defcon=47, xgi90=0.14),
    _p(38, "Hall", 8, 2, 46, "4.2", "3.9", defcon=44, xgi90=0.16),
    _p(39, "Livramento", 8, 2, 45, "3.5", "3.4", defcon=41, xgi90=0.10),
    _p(40, "Collins", 13, 2, 45, "3.7", "3.5", defcon=52, xgi90=0.08),
    _p(41, "Pinnock", 13, 2, 45, "3.4", "3.3", defcon=55, xgi90=0.07),
    _p(42, "Guehi", 14, 2, 45, "3.8", "3.6", defcon=58, xgi90=0.08),
    _p(43, "Munoz", 14, 2, 48, "4.1", "3.8", defcon=46, xgi90=0.19),
    _p(44, "Mykolenko", 5, 2, 44, "3.5", "3.4", defcon=49, xgi90=0.09),
    _p(45, "Branthwaite", 5, 2, 48, "3.7", "3.6", defcon=57, xgi90=0.06),
    _p(46, "Dunk", 3, 2, 45, "3.2", "3.3", defcon=48, xgi90=0.08),
    _p(47, "Estupinan", 3, 2, 50, "3.9", "3.7", defcon=40, xgi90=0.18),
    _p(48, "Konsa", 2, 2, 45, "3.6", "3.5", defcon=46, xgi90=0.07),
    _p(49, "Milenkovic", 9, 2, 46, "4.1", "3.9", defcon=61, xgi90=0.10),

    # --- MID (24 players: 50..73) ---
    _p(50, "Martinelli", 1, 3, 70, "5.3", "4.8", defcon=30, xgi90=0.44),
    _p(51, "Trossard", 1, 3, 69, "4.4", "4.2", minutes=640, starts90=0.65, defcon=24, xgi90=0.38),
    _p(52, "Odegaard", 1, 3, 83, "5.1", "4.9", defcon=35, xgi90=0.46),
    _p(53, "Foden", 7, 3, 92, "4.8", "4.7", defcon=22, xgi90=0.45),
    _p(54, "Bernardo", 7, 3, 65, "4.0", "3.9", defcon=31, xgi90=0.28),
    _p(55, "Diaz", 6, 3, 75, "5.0", "4.9", defcon=29, xgi90=0.47),
    _p(56, "Mac Allister", 6, 3, 63, "3.9", "3.8", defcon=44, xgi90=0.24),
    _p(57, "Neto", 4, 3, 68, "5.2", "4.8", status="d", chance=50, news="Hamstring tightness - 50%", defcon=25, xgi90=0.41),
    _p(58, "Madueke", 4, 3, 64, "4.3", "4.2", minutes=680, starts90=0.70, defcon=21, xgi90=0.39),
    _p(59, "Son", 11, 3, 98, "5.4", "5.3", pen_order=1, defcon=20, xgi90=0.52),
    _p(60, "Maddison", 11, 3, 76, "4.7", "4.6", defcon=28, xgi90=0.42),
    _p(61, "Johnson", 11, 3, 66, "4.5", "4.4", defcon=22, xgi90=0.40),
    _p(62, "Fernandes", 12, 3, 84, "5.2", "4.9", pen_order=1, defcon=38, xgi90=0.48),
    _p(63, "Garnacho", 12, 3, 63, "4.2", "4.1", defcon=20, xgi90=0.37),
    _p(64, "Barnes", 8, 3, 64, "4.1", "4.0", minutes=590, starts90=0.58, defcon=19, xgi90=0.36),
    _p(65, "Murphy", 8, 3, 50, "3.6", "3.4", defcon=23, xgi90=0.25),
    _p(66, "Damsgaard", 13, 3, 51, "4.1", "3.9", defcon=27, xgi90=0.29),
    _p(67, "Schade", 13, 3, 52, "3.8", "3.6", defcon=21, xgi90=0.31),
    _p(68, "Eze", 14, 3, 67, "4.4", "4.3", pen_order=1, defcon=25, xgi90=0.41),
    _p(69, "Sarr", 14, 3, 57, "4.0", "3.8", defcon=24, xgi90=0.32),
    _p(70, "Mitoma", 3, 3, 66, "4.5", "4.3", defcon=26, xgi90=0.36),
    _p(71, "McNeil", 5, 3, 55, "4.1", "4.0", defcon=30, xgi90=0.30),
    _p(72, "Bowen", 10, 3, 74, "4.8", "4.7", pen_order=1, defcon=28, xgi90=0.43),
    _p(73, "Gibbs-White", 9, 3, 64, "4.3", "4.2", defcon=29, xgi90=0.34),

    # --- FWD (14 players: 74..87) ---
    _p(74, "Watkins", 2, 4, 90, "5.4", "5.2", pen_order=1, defcon=14, xgi90=0.55),
    _p(75, "Jackson", 4, 4, 80, "5.2", "5.0", defcon=15, xgi90=0.51),
    _p(76, "Havertz", 1, 4, 81, "4.8", "4.7", defcon=18, xgi90=0.46),
    _p(77, "Solanke", 11, 4, 76, "4.7", "4.5", defcon=16, xgi90=0.44),
    _p(78, "Hojlund", 12, 4, 69, "4.1", "3.9", defcon=12, xgi90=0.36),
    _p(79, "Wissa", 13, 4, 62, "5.1", "4.8", defcon=13, xgi90=0.49),
    _p(80, "Mateta", 14, 4, 73, "4.6", "4.4", pen_order=1, defcon=14, xgi90=0.45),
    _p(81, "Welbeck", 3, 4, 59, "4.3", "4.2", defcon=13, xgi90=0.38),
    _p(82, "Calvert-Lewin", 5, 4, 56, "3.4", "3.5", defcon=14, xgi90=0.31),
    _p(83, "Antonio", 10, 4, 54, "3.2", "3.1", status="i", chance=0, news="Leg injury - Out", minutes=420, starts90=0.5, defcon=11, xgi90=0.24),
    _p(84, "Duran", 2, 4, 58, "4.0", "3.9", minutes=390, starts90=0.35, defcon=9, xgi90=0.48),
    _p(85, "Nunez", 6, 4, 71, "3.9", "3.8", minutes=510, starts90=0.52, defcon=14, xgi90=0.43),
    _p(86, "Delap", 9, 4, 56, "4.2", "4.0", defcon=12, xgi90=0.35),
    _p(87, "Archer", 10, 4, 50, "2.8", "2.7", minutes=440, starts90=0.45, defcon=10, xgi90=0.22),
]


def expand_base_payloads(payloads: dict[str, Any]) -> dict[str, Any]:
    """Expand the 19-player demo pool to 87 players across 14 teams for Evals."""
    bootstrap = payloads["bootstrap"]
    existing_team_ids = {t["id"] for t in bootstrap["teams"]}
    for team in EXTRA_TEAMS:
        if team["id"] not in existing_team_ids:
            bootstrap["teams"].append(dict(team))

    existing_el_ids = {el["id"] for el in bootstrap["elements"]}
    for el in EXTRA_ELEMENTS:
        if el["id"] not in existing_el_ids:
            bootstrap["elements"].append(dict(el))

    payloads["fixtures"].extend(dict(fx) for fx in EXTRA_TEAM_FIXTURES)
    return payloads
