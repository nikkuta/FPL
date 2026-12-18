"""SQLite persistence & deterministic post-GW review scoring (Task 4)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

import httpx
from pydantic import BaseModel, Field

from backend.agent import AgentOutputPayload, AgentRunResult, TokenUsage, TraceStep
from backend.fpl_client import FPL_BASE_URL, FPLUpstreamError
from backend.models import IntelItem, IntelRunMeta, Position, TeamSnapshot

UserAction = Literal["pending", "adopted_move", "adopted_hold", "ignored"]

INTEL_TTL_NORMAL_SECONDS = 6 * 3600
INTEL_TTL_PRE_DEADLINE_SECONDS = 2 * 3600
INTEL_PRE_DEADLINE_WINDOW_SECONDS = 24 * 3600
INTEL_RETENTION_HOURS = 72
INTEL_MANUAL_REFRESH_COOLDOWN_SECONDS = 300


class StorageError(Exception):
    """User-facing storage or review error."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class TeamCalibration(BaseModel):
    team_id: int
    calibrated_ft: int | None = Field(default=None, ge=1, le=5)
    calibrated_ft_gw: int | None = None
    selling_price_overrides: dict[int, float] = Field(default_factory=dict)
    updated_at: str


class DecisionRunRecord(BaseModel):
    run_id: str
    team_id: int
    gw: int
    snapshot: TeamSnapshot
    user_constraints: str = ""
    pasted_news: str = ""
    recommendation: AgentOutputPayload | None = None
    validated_move_detail: dict[str, Any] | None = None
    reasoning_trace: list[TraceStep] = Field(default_factory=list)
    model_name: str = ""
    prompt_version: str = ""
    intel_snapshot: list[IntelItem] = Field(default_factory=list)
    latency_ms: int = 0
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    user_action: UserAction = "pending"
    created_at: str


class PostGWReview(BaseModel):
    run_id: str
    gw: int
    actual_points: int
    hold_baseline_points: int
    delta: int
    gw_average_points: int | None = None
    delta_vs_average: int | None = None
    bad_case_tag: str = ""
    reviewed_at: str


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = value.strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_intel_ttl_seconds(
    deadline_time: str | None,
    *,
    now: datetime | None = None,
) -> int:
    """Return dynamic refresh TTL: 2h within 24h of deadline, else 6h."""
    deadline_dt = _parse_iso_utc(deadline_time)
    if deadline_dt is None:
        return INTEL_TTL_NORMAL_SECONDS
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    remaining = (deadline_dt - current).total_seconds()
    if 0 < remaining <= INTEL_PRE_DEADLINE_WINDOW_SECONDS:
        return INTEL_TTL_PRE_DEADLINE_SECONDS
    return INTEL_TTL_NORMAL_SECONDS


def is_intel_run_fresh(
    run: IntelRunMeta | None,
    deadline_time: str | None = None,
    *,
    now: datetime | None = None,
) -> bool:
    """Return True if the latest intel fetch is still within the active refresh interval."""
    if run is None or run.status == "failed":
        return False
    if run.status == "partial" and any("提炼" in s for s in run.sources_failed):
        return False
    fetched_dt = _parse_iso_utc(run.fetched_at)
    if fetched_dt is None:
        return False
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    active_ttl = compute_intel_ttl_seconds(deadline_time, now=current)
    age = (current - fetched_dt).total_seconds()
    return age < active_ttl


def is_in_manual_refresh_cooldown(
    run: IntelRunMeta | None,
    *,
    now: datetime | None = None,
    cooldown_seconds: int = INTEL_MANUAL_REFRESH_COOLDOWN_SECONDS,
) -> bool:
    """Return True if the latest fetch occurred less than `cooldown_seconds` ago."""
    if run is None:
        return False
    fetched_dt = _parse_iso_utc(run.fetched_at)
    if fetched_dt is None:
        return False
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    age = (current - fetched_dt).total_seconds()
    return 0 <= age < cooldown_seconds


def apply_calibration(
    snapshot: TeamSnapshot, calibration: TeamCalibration | None
) -> TeamSnapshot:
    """Return a copy of TeamSnapshot with saved FT (matching GW) & selling price overrides applied."""
    if calibration is None:
        return snapshot

    updated = snapshot.model_copy(deep=True)
    if calibration.calibrated_ft is not None and (
        calibration.calibrated_ft_gw is None or calibration.calibrated_ft_gw == snapshot.gw
    ):
        updated.free_transfers = calibration.calibrated_ft
        updated.ft_is_calibrated = True

    for p in updated.players:
        if p.id in calibration.selling_price_overrides:
            p.selling_price = round(float(calibration.selling_price_overrides[p.id]), 1)
            p.price_is_estimated = False

    return updated


class SQLiteStorage:
    """Single-file SQLite ledger for calibrations, decision runs, reviews, and GW intel cache."""

    def __init__(self, db_path: str | Path = "data/onemove.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS team_calibrations (
                    team_id INTEGER PRIMARY KEY,
                    calibrated_ft INTEGER,
                    calibrated_ft_gw INTEGER,
                    selling_price_overrides TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS decision_runs (
                    run_id TEXT PRIMARY KEY,
                    team_id INTEGER NOT NULL,
                    gw INTEGER NOT NULL,
                    snapshot_json TEXT NOT NULL,
                    user_constraints TEXT NOT NULL DEFAULT '',
                    pasted_news TEXT NOT NULL DEFAULT '',
                    recommendation_json TEXT,
                    validated_move_json TEXT,
                    reasoning_trace_json TEXT NOT NULL DEFAULT '[]',
                    model_name TEXT NOT NULL DEFAULT '',
                    prompt_version TEXT NOT NULL DEFAULT '',
                    intel_snapshot_json TEXT NOT NULL DEFAULT '[]',
                    latency_ms INTEGER NOT NULL DEFAULT 0,
                    token_usage_json TEXT NOT NULL DEFAULT '{}',
                    user_action TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_runs_team_gw
                ON decision_runs (team_id, gw, created_at DESC);

                CREATE TABLE IF NOT EXISTS post_gw_reviews (
                    run_id TEXT PRIMARY KEY,
                    gw INTEGER NOT NULL,
                    actual_points INTEGER NOT NULL,
                    hold_baseline_points INTEGER NOT NULL,
                    delta INTEGER NOT NULL,
                    gw_average_points INTEGER,
                    delta_vs_average INTEGER,
                    bad_case_tag TEXT NOT NULL DEFAULT '',
                    reviewed_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS gw_intel_runs (
                    gw INTEGER PRIMARY KEY,
                    fetched_at TEXT NOT NULL,
                    ttl_seconds INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    sources_ok TEXT NOT NULL DEFAULT '[]',
                    sources_failed TEXT NOT NULL DEFAULT '[]',
                    raw_count INTEGER NOT NULL DEFAULT 0,
                    filtered_count INTEGER NOT NULL DEFAULT 0,
                    extracted_count INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS gw_intel_items (
                    gw INTEGER NOT NULL,
                    player_id INTEGER NOT NULL,
                    player_name TEXT NOT NULL,
                    team TEXT NOT NULL,
                    signal_type TEXT NOT NULL,
                    risk_level TEXT NOT NULL,
                    summary_zh TEXT NOT NULL,
                    evidence_snippet TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    article_title TEXT NOT NULL,
                    article_url TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    confidence TEXT NOT NULL DEFAULT 'medium',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (gw, player_id)
                );

                CREATE INDEX IF NOT EXISTS idx_intel_gw_published
                ON gw_intel_items (gw, published_at DESC);
                """
            )
            cal_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(team_calibrations)").fetchall()
            }
            if "calibrated_ft_gw" not in cal_cols:
                conn.execute("ALTER TABLE team_calibrations ADD COLUMN calibrated_ft_gw INTEGER")

            run_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(decision_runs)").fetchall()
            }
            if "model_name" not in run_cols:
                conn.execute("ALTER TABLE decision_runs ADD COLUMN model_name TEXT NOT NULL DEFAULT ''")
            if "prompt_version" not in run_cols:
                conn.execute("ALTER TABLE decision_runs ADD COLUMN prompt_version TEXT NOT NULL DEFAULT ''")
            if "intel_snapshot_json" not in run_cols:
                conn.execute("ALTER TABLE decision_runs ADD COLUMN intel_snapshot_json TEXT NOT NULL DEFAULT '[]'")
            if "latency_ms" not in run_cols:
                conn.execute("ALTER TABLE decision_runs ADD COLUMN latency_ms INTEGER NOT NULL DEFAULT 0")
            if "token_usage_json" not in run_cols:
                conn.execute("ALTER TABLE decision_runs ADD COLUMN token_usage_json TEXT NOT NULL DEFAULT '{}'")

            rev_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(post_gw_reviews)").fetchall()
            }
            if "gw_average_points" not in rev_cols:
                conn.execute("ALTER TABLE post_gw_reviews ADD COLUMN gw_average_points INTEGER")
            if "delta_vs_average" not in rev_cols:
                conn.execute("ALTER TABLE post_gw_reviews ADD COLUMN delta_vs_average INTEGER")

    # ------------------------------------------------------------------
    # Table 1: team_calibrations
    # ------------------------------------------------------------------
    def save_calibration(
        self,
        team_id: int,
        *,
        calibrated_ft: int | None = None,
        calibrated_ft_gw: int | None = None,
        selling_price_overrides: dict[int, float] | None = None,
        reset: bool = False,
    ) -> TeamCalibration:
        if reset:
            now = _now_iso()
            with self._connect() as conn:
                conn.execute("DELETE FROM team_calibrations WHERE team_id = ?", (team_id,))
            return TeamCalibration(
                team_id=team_id,
                calibrated_ft=None,
                calibrated_ft_gw=None,
                selling_price_overrides={},
                updated_at=now,
            )

        existing = self.get_calibration(team_id)
        if calibrated_ft is not None:
            merged_ft: int | None = calibrated_ft
            merged_ft_gw: int | None = calibrated_ft_gw
        else:
            merged_ft = existing.calibrated_ft if existing else None
            merged_ft_gw = existing.calibrated_ft_gw if existing else None

        merged_prices = dict(existing.selling_price_overrides) if existing else {}
        if selling_price_overrides:
            for pid, price in selling_price_overrides.items():
                merged_prices[int(pid)] = round(float(price), 1)

        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO team_calibrations (
                    team_id, calibrated_ft, calibrated_ft_gw, selling_price_overrides, updated_at
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(team_id) DO UPDATE SET
                    calibrated_ft = excluded.calibrated_ft,
                    calibrated_ft_gw = excluded.calibrated_ft_gw,
                    selling_price_overrides = excluded.selling_price_overrides,
                    updated_at = excluded.updated_at
                """,
                (
                    team_id,
                    merged_ft,
                    merged_ft_gw,
                    json.dumps({str(k): v for k, v in merged_prices.items()}),
                    now,
                ),
            )
        return TeamCalibration(
            team_id=team_id,
            calibrated_ft=merged_ft,
            calibrated_ft_gw=merged_ft_gw,
            selling_price_overrides=merged_prices,
            updated_at=now,
        )

    def get_calibration(self, team_id: int) -> TeamCalibration | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM team_calibrations WHERE team_id = ?", (team_id,)
            ).fetchone()
        if row is None:
            return None
        raw_overrides = json.loads(row["selling_price_overrides"] or "{}")
        return TeamCalibration(
            team_id=int(row["team_id"]),
            calibrated_ft=row["calibrated_ft"],
            calibrated_ft_gw=row["calibrated_ft_gw"],
            selling_price_overrides={int(k): float(v) for k, v in raw_overrides.items()},
            updated_at=row["updated_at"],
        )

    # ------------------------------------------------------------------
    # Table 2: decision_runs
    # ------------------------------------------------------------------
    def save_decision_run(
        self,
        run_id: str,
        snapshot: TeamSnapshot,
        agent_result: AgentRunResult,
        *,
        user_constraints: str = "",
        pasted_news: str = "",
        intel_snapshot: list[IntelItem] | None = None,
        user_action: UserAction = "pending",
    ) -> DecisionRunRecord:
        now = _now_iso()
        rec_json = (
            agent_result.recommendation.model_dump_json()
            if agent_result.recommendation is not None
            else None
        )
        val_json = (
            json.dumps(agent_result.validated_move_detail, ensure_ascii=False)
            if agent_result.validated_move_detail is not None
            else None
        )
        trace_json = json.dumps(
            [s.model_dump() for s in agent_result.reasoning_trace], ensure_ascii=False
        )
        intel_json = json.dumps(
            [item.model_dump() for item in (intel_snapshot or [])], ensure_ascii=False
        )
        usage_json = agent_result.token_usage.model_dump_json()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO decision_runs (
                    run_id, team_id, gw, snapshot_json, user_constraints, pasted_news,
                    recommendation_json, validated_move_json, reasoning_trace_json,
                    model_name, prompt_version, intel_snapshot_json, latency_ms, token_usage_json,
                    user_action, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    snapshot_json = excluded.snapshot_json,
                    user_constraints = excluded.user_constraints,
                    pasted_news = excluded.pasted_news,
                    recommendation_json = excluded.recommendation_json,
                    validated_move_json = excluded.validated_move_json,
                    reasoning_trace_json = excluded.reasoning_trace_json,
                    model_name = excluded.model_name,
                    prompt_version = excluded.prompt_version,
                    intel_snapshot_json = excluded.intel_snapshot_json,
                    latency_ms = excluded.latency_ms,
                    token_usage_json = excluded.token_usage_json,
                    user_action = excluded.user_action
                """,
                (
                    run_id,
                    snapshot.team_id,
                    snapshot.gw,
                    snapshot.model_dump_json(),
                    user_constraints,
                    pasted_news,
                    rec_json,
                    val_json,
                    trace_json,
                    agent_result.model_name,
                    agent_result.prompt_version,
                    intel_json,
                    int(agent_result.latency_ms),
                    usage_json,
                    user_action,
                    now,
                ),
            )
        return self.get_decision_run(run_id)

    def _row_to_run(self, row: sqlite3.Row) -> DecisionRunRecord:
        rec_raw = row["recommendation_json"]
        val_raw = row["validated_move_json"]
        trace_raw = json.loads(row["reasoning_trace_json"] or "[]")
        intel_raw = json.loads(row["intel_snapshot_json"] or "[]")
        usage_raw = row["token_usage_json"] or "{}"
        return DecisionRunRecord(
            run_id=row["run_id"],
            team_id=int(row["team_id"]),
            gw=int(row["gw"]),
            snapshot=TeamSnapshot.model_validate_json(row["snapshot_json"]),
            user_constraints=row["user_constraints"],
            pasted_news=row["pasted_news"],
            recommendation=AgentOutputPayload.model_validate_json(rec_raw) if rec_raw else None,
            validated_move_detail=json.loads(val_raw) if val_raw else None,
            reasoning_trace=[TraceStep.model_validate(item) for item in trace_raw],
            model_name=row["model_name"] or "",
            prompt_version=row["prompt_version"] or "",
            intel_snapshot=[IntelItem.model_validate(item) for item in intel_raw],
            latency_ms=int(row["latency_ms"] or 0),
            token_usage=TokenUsage.model_validate_json(usage_raw),
            user_action=row["user_action"],
            created_at=row["created_at"],
        )

    def get_decision_run(self, run_id: str) -> DecisionRunRecord:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM decision_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        if row is None:
            raise StorageError(f"未找到对应的决策记录（run_id={run_id}）。", status_code=404)
        return self._row_to_run(row)

    def update_user_action(self, run_id: str, user_action: UserAction) -> DecisionRunRecord:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT team_id, gw FROM decision_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if row is None:
                raise StorageError(f"未找到对应的决策记录（run_id={run_id}）。", status_code=404)

            # Enforce at most one active confirmed decision per (team_id, gw)
            if user_action in ("adopted_move", "adopted_hold"):
                conn.execute(
                    """
                    UPDATE decision_runs
                    SET user_action = 'ignored'
                    WHERE team_id = ?
                      AND gw = ?
                      AND run_id != ?
                      AND user_action IN ('adopted_move', 'adopted_hold')
                    """,
                    (int(row["team_id"]), int(row["gw"]), run_id),
                )

            conn.execute(
                "UPDATE decision_runs SET user_action = ? WHERE run_id = ?",
                (user_action, run_id),
            )
        return self.get_decision_run(run_id)

    def list_decision_runs(self, team_id: int, limit: int = 20) -> list[DecisionRunRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM decision_runs WHERE team_id = ? ORDER BY created_at DESC LIMIT ?",
                (team_id, limit),
            ).fetchall()
        return [self._row_to_run(r) for r in rows]

    def list_unreviewed_runs(self, team_id: int, limit: int = 2) -> list[DecisionRunRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT d.* FROM decision_runs d
                LEFT JOIN post_gw_reviews r ON d.run_id = r.run_id
                WHERE d.team_id = ?
                  AND r.run_id IS NULL
                  AND d.validated_move_json IS NOT NULL
                  AND d.user_action IN ('adopted_move', 'adopted_hold')
                ORDER BY d.created_at DESC
                LIMIT ?
                """,
                (team_id, limit),
            ).fetchall()
        return [self._row_to_run(r) for r in rows]

    # ------------------------------------------------------------------
    # Table 3: post_gw_reviews
    # ------------------------------------------------------------------
    def save_review(self, review: PostGWReview) -> PostGWReview:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO post_gw_reviews (
                    run_id, gw, actual_points, hold_baseline_points, delta,
                    gw_average_points, delta_vs_average, bad_case_tag, reviewed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    actual_points = excluded.actual_points,
                    hold_baseline_points = excluded.hold_baseline_points,
                    delta = excluded.delta,
                    gw_average_points = excluded.gw_average_points,
                    delta_vs_average = excluded.delta_vs_average,
                    bad_case_tag = excluded.bad_case_tag,
                    reviewed_at = excluded.reviewed_at
                """,
                (
                    review.run_id,
                    review.gw,
                    review.actual_points,
                    review.hold_baseline_points,
                    review.delta,
                    review.gw_average_points,
                    review.delta_vs_average,
                    review.bad_case_tag,
                    review.reviewed_at,
                ),
            )
        return review

    def get_review(self, run_id: str) -> PostGWReview | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM post_gw_reviews WHERE run_id = ?", (run_id,)
            ).fetchone()
        if row is None:
            return None
        return PostGWReview(
            run_id=row["run_id"],
            gw=int(row["gw"]),
            actual_points=int(row["actual_points"]),
            hold_baseline_points=int(row["hold_baseline_points"]),
            delta=int(row["delta"]),
            gw_average_points=(
                int(row["gw_average_points"]) if row["gw_average_points"] is not None else None
            ),
            delta_vs_average=(
                int(row["delta_vs_average"]) if row["delta_vs_average"] is not None else None
            ),
            bad_case_tag=row["bad_case_tag"],
            reviewed_at=row["reviewed_at"],
        )

    def update_bad_case_tag(self, run_id: str, bad_case_tag: str) -> PostGWReview:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE post_gw_reviews SET bad_case_tag = ? WHERE run_id = ?",
                (bad_case_tag, run_id),
            )
            if cur.rowcount == 0:
                raise StorageError(f"未找到对应的复盘记录（run_id={run_id}）。", status_code=404)
        review = self.get_review(run_id)
        assert review is not None
        return review

    # ------------------------------------------------------------------
    # Table 4 & 5: gw_intel_runs & gw_intel_items (V2.0 B-07)
    # ------------------------------------------------------------------
    def save_intel_run(self, meta: IntelRunMeta) -> IntelRunMeta:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO gw_intel_runs (
                    gw, fetched_at, ttl_seconds, status,
                    sources_ok, sources_failed,
                    raw_count, filtered_count, extracted_count
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(gw) DO UPDATE SET
                    fetched_at = excluded.fetched_at,
                    ttl_seconds = excluded.ttl_seconds,
                    status = excluded.status,
                    sources_ok = excluded.sources_ok,
                    sources_failed = excluded.sources_failed,
                    raw_count = excluded.raw_count,
                    filtered_count = excluded.filtered_count,
                    extracted_count = excluded.extracted_count
                """,
                (
                    meta.gw,
                    meta.fetched_at,
                    meta.ttl_seconds,
                    meta.status,
                    json.dumps(meta.sources_ok, ensure_ascii=False),
                    json.dumps(meta.sources_failed, ensure_ascii=False),
                    meta.raw_count,
                    meta.filtered_count,
                    meta.extracted_count,
                ),
            )
        return meta

    def get_intel_run(self, gw: int) -> IntelRunMeta | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM gw_intel_runs WHERE gw = ?", (gw,)).fetchone()
        if row is None:
            return None
        return IntelRunMeta(
            gw=int(row["gw"]),
            fetched_at=row["fetched_at"],
            ttl_seconds=int(row["ttl_seconds"]),
            status=row["status"],
            sources_ok=json.loads(row["sources_ok"] or "[]"),
            sources_failed=json.loads(row["sources_failed"] or "[]"),
            raw_count=int(row["raw_count"]),
            filtered_count=int(row["filtered_count"]),
            extracted_count=int(row["extracted_count"]),
        )

    def upsert_intel_items(self, items: list[IntelItem]) -> int:
        """Incrementally merge intel items by (gw, player_id) without deleting other players.

        If an item already exists for (gw, player_id), only overwrite when the incoming
        `published_at` is newer than or equal to the stored `published_at`.
        """
        if not items:
            return 0

        written = 0
        now_str = _now_iso()
        with self._connect() as conn:
            for item in items:
                existing = conn.execute(
                    "SELECT published_at FROM gw_intel_items WHERE gw = ? AND player_id = ?",
                    (item.gw, item.player_id),
                ).fetchone()
                if existing is not None:
                    existing_dt = _parse_iso_utc(existing["published_at"])
                    incoming_dt = _parse_iso_utc(item.published_at)
                    if existing_dt is not None and incoming_dt is not None:
                        if incoming_dt < existing_dt:
                            continue
                    elif item.published_at < str(existing["published_at"]):
                        continue

                updated_at = item.updated_at or now_str
                conn.execute(
                    """
                    INSERT INTO gw_intel_items (
                        gw, player_id, player_name, team, signal_type, risk_level,
                        summary_zh, evidence_snippet, source_name, article_title,
                        article_url, published_at, confidence, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(gw, player_id) DO UPDATE SET
                        player_name = excluded.player_name,
                        team = excluded.team,
                        signal_type = excluded.signal_type,
                        risk_level = excluded.risk_level,
                        summary_zh = excluded.summary_zh,
                        evidence_snippet = excluded.evidence_snippet,
                        source_name = excluded.source_name,
                        article_title = excluded.article_title,
                        article_url = excluded.article_url,
                        published_at = excluded.published_at,
                        confidence = excluded.confidence,
                        updated_at = excluded.updated_at
                    """,
                    (
                        item.gw,
                        item.player_id,
                        item.player_name,
                        item.team,
                        item.signal_type,
                        item.risk_level,
                        item.summary_zh,
                        item.evidence_snippet,
                        item.source_name,
                        item.article_title,
                        item.article_url,
                        item.published_at,
                        item.confidence,
                        updated_at,
                    ),
                )
                written += 1
        return written

    def list_intel_items(
        self,
        gw: int,
        *,
        retention_hours: int = INTEL_RETENTION_HOURS,
        now: datetime | None = None,
    ) -> list[IntelItem]:
        """Return active intel items for `gw` within the retention window (default 72h)."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM gw_intel_items
                WHERE gw = ?
                ORDER BY published_at DESC, player_id ASC
                """,
                (gw,),
            ).fetchall()

        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        cutoff = current - timedelta(hours=retention_hours)

        result: list[IntelItem] = []
        for row in rows:
            pub_dt = _parse_iso_utc(row["published_at"])
            if pub_dt is not None and pub_dt < cutoff:
                continue
            result.append(
                IntelItem(
                    gw=int(row["gw"]),
                    player_id=int(row["player_id"]),
                    player_name=row["player_name"],
                    team=row["team"],
                    signal_type=row["signal_type"],
                    risk_level=row["risk_level"],
                    summary_zh=row["summary_zh"],
                    evidence_snippet=row["evidence_snippet"],
                    source_name=row["source_name"],
                    article_title=row["article_title"],
                    article_url=row["article_url"],
                    published_at=row["published_at"],
                    confidence=row["confidence"],
                    updated_at=row["updated_at"],
                )
            )
        return result



# ------------------------------------------------------------------
# Deterministic Post-GW Live Scoring (0 LLM Tokens)
# ------------------------------------------------------------------


def score_lineup_from_live(
    starters: list[tuple[int, Position]],
    bench: list[tuple[int, Position]],
    captain_id: int,
    vice_captain_id: int,
    live_elements: dict[int, tuple[int, int]],
) -> int:
    """Score a 15-man lineup from live `(total_points, minutes)` with auto-subs & VC."""
    def _pts(pid: int) -> int:
        return live_elements.get(pid, (0, 0))[0]

    def _mins(pid: int) -> int:
        return live_elements.get(pid, (0, 0))[1]

    final_xi: list[tuple[int, Position]] = []
    used_bench: set[int] = set()

    bench_gkps = [b for b in bench if b[1] == "GKP"]
    bench_outfield = [b for b in bench if b[1] != "GKP"]

    # First pass: keep playing starters, track absent ones
    absent_starters: list[tuple[int, Position]] = []
    for pid, pos in starters:
        if _mins(pid) > 0:
            final_xi.append((pid, pos))
        else:
            absent_starters.append((pid, pos))

    # Auto-sub GKP if needed
    for pid, pos in absent_starters:
        if pos == "GKP":
            for b_id, b_pos in bench_gkps:
                if b_id not in used_bench and _mins(b_id) > 0:
                    final_xi.append((b_id, b_pos))
                    used_bench.add(b_id)
                    break

    # Auto-sub outfielders preserving >=3 DEF and >=1 FWD
    for pid, pos in absent_starters:
        if pos == "GKP":
            continue
        cur_defs = sum(1 for _, p in final_xi if p == "DEF")
        cur_fwds = sum(1 for _, p in final_xi if p == "FWD")
        remaining_abs = len([x for x in absent_starters if x[1] != "GKP"]) - len(
            [bid for bid in used_bench if any(b[0] == bid and b[1] != "GKP" for b in bench)]
        )
        # Try bench outfielders in order
        for b_id, b_pos in bench_outfield:
            if b_id in used_bench or _mins(b_id) <= 0:
                continue
            new_defs = cur_defs + (1 if b_pos == "DEF" else 0)
            new_fwds = cur_fwds + (1 if b_pos == "FWD" else 0)
            slots_after = max(0, remaining_abs - 1)
            if new_defs + slots_after >= 3 and new_fwds + slots_after >= 1:
                final_xi.append((b_id, b_pos))
                used_bench.add(b_id)
                break

    total = sum(_pts(pid) for pid, _ in final_xi)
    final_ids = {pid for pid, _ in final_xi}

    if captain_id in final_ids and _mins(captain_id) > 0:
        total += _pts(captain_id)
    elif vice_captain_id in final_ids and _mins(vice_captain_id) > 0:
        total += _pts(vice_captain_id)

    return total


def compute_post_gw_review(
    run: DecisionRunRecord,
    live_elements: dict[int, tuple[int, int]],
    *,
    gw_finished: bool,
    gw_average_points: int | None = None,
    manual_actual_points: int | None = None,
    bad_case_tag: str = "",
) -> PostGWReview:
    """Compute Hold Baseline & Global Average vs Actual/Adopted score for a DecisionRunRecord."""
    if run.user_action not in ("adopted_move", "adopted_hold"):
        raise StorageError("仅已确认采纳或决定不动的记录才可进行赛后复盘。", status_code=400)
    if not gw_finished:
        raise StorageError(f"第 {run.gw} 轮比赛尚未全部结束，暂不可进行赛后复盘。", status_code=409)

    snap = run.snapshot
    orig_starters = [(p.id, p.pos) for p in snap.players if p.is_starter]
    orig_bench = [
        (p.id, p.pos)
        for p in sorted((p for p in snap.players if not p.is_starter), key=lambda x: x.bench_order)
    ]
    orig_cap = next((p.id for p in snap.players if p.is_captain), orig_starters[0][0])
    orig_vc = next((p.id for p in snap.players if p.is_vice_captain), orig_starters[1][0])

    hold_pts = score_lineup_from_live(
        orig_starters, orig_bench, orig_cap, orig_vc, live_elements
    )

    if manual_actual_points is not None:
        actual_pts = int(manual_actual_points)
    elif run.user_action in ("adopted_hold", "ignored"):
        actual_pts = hold_pts
    elif (
        run.recommendation is not None
        and run.recommendation.primary_move is not None
        and run.recommendation.primary_move.action_type == "hold"
    ):
        actual_pts = hold_pts
    elif (
        run.validated_move_detail is not None
        and run.validated_move_detail.get("action_type") != "hold"
        and "lineup" in run.validated_move_detail
    ):
        lineup = run.validated_move_detail["lineup"]
        rec_starters = [(int(p["id"]), p["pos"]) for p in lineup["starters"]]
        rec_bench = [(int(p["id"]), p["pos"]) for p in lineup["bench"]]
        rec_cap = int(lineup["captain"]["id"])
        rec_vc = int(lineup["vice_captain"]["id"])
        hit_pts = int(run.validated_move_detail.get("hit_points", 0))
        actual_pts = (
            score_lineup_from_live(rec_starters, rec_bench, rec_cap, rec_vc, live_elements)
            - hit_pts
        )
    else:
        actual_pts = hold_pts

    delta_vs_avg = (actual_pts - gw_average_points) if gw_average_points is not None else None

    return PostGWReview(
        run_id=run.run_id,
        gw=run.gw,
        actual_points=actual_pts,
        hold_baseline_points=hold_pts,
        delta=actual_pts - hold_pts,
        gw_average_points=gw_average_points,
        delta_vs_average=delta_vs_avg,
        bad_case_tag=bad_case_tag,
        reviewed_at=_now_iso(),
    )


def unpack_live_result(
    raw: tuple[bool, dict[int, tuple[int, int]]]
    | tuple[bool, dict[int, tuple[int, int]], int | None],
) -> tuple[bool, dict[int, tuple[int, int]], int | None]:
    """Accept both legacy 2-tuple `(finished, scores)` and 3-tuple `(finished, scores, avg)`."""
    if len(raw) == 2:
        finished, scores = raw
        return finished, scores, None
    finished, scores, avg_pts = raw
    return finished, scores, avg_pts


async def fetch_gw_live_scores(
    gw: int,
    *,
    timeout_seconds: float = 10.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[bool, dict[int, tuple[int, int]], int | None]:
    """Fetch `(gw_finished, {player_id: (total_points, minutes)}, gw_average_points)` from FPL API."""
    async with httpx.AsyncClient(
        timeout=timeout_seconds,
        headers={"User-Agent": "OneMoveFPL/0.1"},
        transport=transport,
    ) as client:
        try:
            boot_resp = await client.get(f"{FPL_BASE_URL}/bootstrap-static/")
            live_resp = await client.get(f"{FPL_BASE_URL}/event/{gw}/live/")
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            raise FPLUpstreamError("网络超时") from exc

    if boot_resp.status_code >= 400 or live_resp.status_code >= 400:
        code = max(boot_resp.status_code, live_resp.status_code)
        raise FPLUpstreamError(str(code), status_code=code)

    boot_data = boot_resp.json()
    live_data = live_resp.json()

    ev = next((e for e in boot_data.get("events", []) if int(e.get("id", 0)) == gw), None)
    gw_finished = bool(ev.get("finished", False)) if ev else False
    raw_avg = ev.get("average_entry_score") if ev else None
    gw_average_points: int | None = None
    if raw_avg is not None:
        parsed_avg = int(raw_avg)
        if parsed_avg > 0:
            gw_average_points = parsed_avg

    scores: dict[int, tuple[int, int]] = {}
    for el in live_data.get("elements", []):
        pid = int(el["id"])
        stats = el.get("stats", {})
        scores[pid] = (int(stats.get("total_points", 0)), int(stats.get("minutes", 0)))

    return gw_finished, scores, gw_average_points


LiveFetcher = Callable[
    [int],
    Awaitable[
        tuple[bool, dict[int, tuple[int, int]]]
        | tuple[bool, dict[int, tuple[int, int]], int | None]
    ],
]


async def auto_review_pending_runs(
    storage: SQLiteStorage,
    team_id: int,
    *,
    live_fetcher: LiveFetcher | None = None,
    limit: int = 2,
) -> list[PostGWReview]:
    """Lazy auto-review up to `limit` unreviewed runs for `team_id` when finished (0 LLM tokens)."""
    pending = storage.list_unreviewed_runs(team_id, limit=limit)
    if not pending:
        return []

    fetcher = live_fetcher or fetch_gw_live_scores
    reviews: list[PostGWReview] = []
    gw_cache: dict[int, tuple[bool, dict[int, tuple[int, int]], int | None]] = {}

    for run in pending:
        if run.gw not in gw_cache:
            gw_cache[run.gw] = unpack_live_result(await fetcher(run.gw))
        finished, live_elements, gw_avg = gw_cache[run.gw]
        if not finished:
            continue
        review = compute_post_gw_review(
            run,
            live_elements,
            gw_finished=True,
            gw_average_points=gw_avg,
        )
        storage.save_review(review)
        reviews.append(review)

    return reviews
