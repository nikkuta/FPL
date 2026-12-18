"""FastAPI interface layer, SSE streaming, concurrency lock & cost rate limiter (Task 5)."""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from collections import defaultdict, deque
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from backend.agent import (
    AgentOutputPayload,
    ChatTurn,
    IntentHint,
    LLMClient,
    LLMClientError,
    OpenAICompatibleClient,
    TraceStep,
    _GREETING_RE,
    run_routed_agent,
)
from backend.fpl_client import FPLClientError, fetch_team_snapshot
from backend.intel import IntelRefreshResult, get_or_refresh_gw_intel
from backend.models import IntelItem, IntelRunMeta, SnapshotBundle
from backend.storage import (
    LiveFetcher,
    SQLiteStorage,
    StorageError,
    UserAction,
    apply_calibration,
    auto_review_pending_runs,
    compute_intel_ttl_seconds,
    compute_post_gw_review,
    fetch_gw_live_scores,
    is_intel_run_fresh,
    unpack_live_result,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_INDEX = PROJECT_ROOT / "frontend" / "index.html"


def load_dotenv_file(env_path: Path | None = None) -> None:
    """Load key=value pairs from project root .env without overwriting existing env vars."""
    path = env_path or (PROJECT_ROOT / ".env")
    if not path.is_file():
        return
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            if key:
                os.environ.setdefault(key, val)
    except OSError:
        return


load_dotenv_file()

SnapshotFetcher = Callable[..., Awaitable[SnapshotBundle]]
LLMClientFactory = Callable[[], LLMClient | None]


class TokenCostLimiter:
    """In-memory cost guard: daily global cap + per-IP sliding-window limit."""

    def __init__(self, max_daily_runs: int = 50, max_per_ip_per_minute: int = 5) -> None:
        self.max_daily_runs = max_daily_runs
        self.max_per_ip_per_minute = max_per_ip_per_minute
        self._current_date = date.today()
        self._daily_count = 0
        self._ip_timestamps: dict[str, deque[float]] = defaultdict(deque)

    def check_and_record(self, client_ip: str) -> None:
        today = date.today()
        if today != self._current_date:
            self._current_date = today
            self._daily_count = 0

        if self._daily_count >= self.max_daily_runs:
            raise HTTPException(
                status_code=429,
                detail="今日 AI 推演演示额度已用完，请明天再试。",
            )

        now = time.monotonic()
        dq = self._ip_timestamps[client_ip]
        while dq and now - dq[0] > 60.0:
            dq.popleft()
        if len(dq) >= self.max_per_ip_per_minute:
            raise HTTPException(
                status_code=429,
                detail="操作过于频繁，请 1 分钟后再试。",
            )

        dq.append(now)
        self._daily_count += 1


# ---------------------------------------------------------------------------
# Request Schemas
# ---------------------------------------------------------------------------


class SnapshotRequest(BaseModel):
    team_id_or_url: str | int = ""
    demo: bool = False


class CalibrateRequest(BaseModel):
    team_id: int
    calibrated_ft: int | None = Field(default=None, ge=1, le=5)
    selling_price_overrides: dict[int, float] | None = None
    reset: bool = False
    demo: bool = False


class AgentRunRequest(BaseModel):
    team_id: int
    demo: bool = False
    user_constraints: str = ""
    pasted_news: str = ""
    previous_run_id: str | None = None
    intent_hint: IntentHint = "auto"
    chat_history: list[ChatTurn] = Field(default_factory=list)


class ConfirmDecisionRequest(BaseModel):
    run_id: str
    user_action: UserAction


class ReviewRequest(BaseModel):
    run_id: str
    manual_actual_points: int | None = None
    bad_case_tag: str | None = None


class IntelRefreshRequest(BaseModel):
    team_id: int
    demo: bool = False


IntelRefresher = Callable[..., Awaitable[IntelRefreshResult]]


def _format_sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _parse_env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        val = int(raw.strip())
    except ValueError:
        return default
    return max(minimum, val)


def _resolve_db_path(raw: str | None = None) -> Path:
    val = (raw if raw is not None else os.getenv("DB_PATH", "data/onemove.db")).strip() or "data/onemove.db"
    p = Path(val)
    if not p.is_absolute():
        return PROJECT_ROOT / p
    return p


def create_app(
    *,
    storage: SQLiteStorage | None = None,
    snapshot_fetcher: SnapshotFetcher | None = None,
    llm_client_factory: LLMClientFactory | None = None,
    live_fetcher: LiveFetcher | None = None,
    intel_refresher: IntelRefresher | None = None,
    enable_auto_intel: bool | None = None,
    max_daily_runs: int | None = None,
    max_runs_per_ip_per_minute: int | None = None,
) -> FastAPI:
    app = FastAPI(title="One Move FPL Decision Agent")

    db = storage or SQLiteStorage(_resolve_db_path())
    fetch_snap = snapshot_fetcher or fetch_team_snapshot
    fetch_live = live_fetcher or fetch_gw_live_scores
    get_llm = llm_client_factory or (lambda: None)
    run_intel = intel_refresher or get_or_refresh_gw_intel
    if enable_auto_intel is not None:
        auto_intel_on = enable_auto_intel
    else:
        auto_intel_on = os.getenv("ONE_MOVE_AUTO_INTEL", "1") != "0" and (
            intel_refresher is not None or snapshot_fetcher is None
        )

    daily_cap = (
        max_daily_runs
        if max_daily_runs is not None
        else _parse_env_int("MAX_DAILY_AGENT_RUNS", 50)
    )
    ip_cap = (
        max_runs_per_ip_per_minute
        if max_runs_per_ip_per_minute is not None
        else _parse_env_int("MAX_RUNS_PER_IP_PER_MINUTE", 5)
    )
    limiter = TokenCostLimiter(max_daily_runs=daily_cap, max_per_ip_per_minute=ip_cap)

    CACHE_TTL_SECONDS = 900.0
    bundle_cache: dict[int, tuple[float, SnapshotBundle]] = {}
    active_team_locks: set[int] = set()
    active_intel_locks: set[int] = set()
    background_tasks: set[asyncio.Task[Any]] = set()

    def _get_cached_bundle(team_id: int) -> SnapshotBundle | None:
        entry = bundle_cache.get(team_id)
        if entry is None:
            return None
        ts, cached_bundle = entry
        if time.monotonic() - ts > CACHE_TTL_SECONDS:
            bundle_cache.pop(team_id, None)
            return None
        return cached_bundle

    def _set_cached_bundle(team_id: int, cached_bundle: SnapshotBundle) -> None:
        bundle_cache[team_id] = (time.monotonic(), cached_bundle)

    def _build_history_items(team_id: int, limit: int = 10) -> list[dict[str, Any]]:
        history_runs = db.list_decision_runs(team_id, limit=100)
        by_gw: dict[int, list[Any]] = {}
        for r in history_runs:
            if (
                r.user_action in ("adopted_move", "adopted_hold")
                and r.recommendation is not None
                and r.recommendation.primary_move is not None
            ):
                by_gw.setdefault(r.gw, []).append(r)

        history_items: list[dict[str, Any]] = []
        for gw in sorted(by_gw.keys(), reverse=True)[:limit]:
            r = by_gw[gw][0]
            rev = db.get_review(r.run_id)
            history_items.append(
                {
                    "run_id": r.run_id,
                    "gw": r.gw,
                    "user_action": r.user_action,
                    "created_at": r.created_at,
                    "headline": r.recommendation.primary_move.headline,
                    "alternatives": [
                        alt.model_dump() for alt in (r.recommendation.alternatives or [])
                    ],
                    "review": rev.model_dump() if rev else None,
                }
            )
        return history_items

    def _get_latest_gw_run(team_id: int, gw: int) -> dict[str, Any] | None:
        runs = [
            r for r in db.list_decision_runs(team_id, limit=30)
            if r.gw == gw
            and r.recommendation is not None
            and r.recommendation.primary_move is not None
        ]
        if not runs:
            return None
        chosen = runs[0]
        return {
            "run_id": chosen.run_id,
            "status": chosen.recommendation.status,
            "recommendation": chosen.recommendation.model_dump(),
            "validated_move_detail": chosen.validated_move_detail,
            "reasoning_trace": [s.model_dump() for s in chosen.reasoning_trace],
            "user_action": chosen.user_action,
            "created_at": chosen.created_at,
        }

    # Expose state for test inspection if needed
    app.state.storage = db
    app.state.active_team_locks = active_team_locks
    app.state.active_intel_locks = active_intel_locks
    app.state.background_tasks = background_tasks
    app.state.bundle_cache = bundle_cache
    app.state.limiter = limiter

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/")
    async def index() -> Any:
        if FRONTEND_INDEX.exists():
            return FileResponse(FRONTEND_INDEX)
        return JSONResponse({"service": "One Move FPL API", "status": "ok"})

    @app.get("/api/history/{team_id}")
    async def api_history(team_id: int) -> dict[str, Any]:
        return {"history": _build_history_items(team_id, limit=10)}

    def _resolve_intel_llm() -> LLMClient | None:
        client = get_llm()
        if client is not None:
            return client
        try:
            intel_model = os.getenv("INTEL_MODEL", "deepseek-chat")
            return OpenAICompatibleClient(
                model=intel_model,
                timeout_seconds=25.0,
                max_retries=1,
                response_format={"type": "json_object"},
            )
        except LLMClientError:
            return None

    def _squad_intel_map(bundle: SnapshotBundle, items: list[IntelItem]) -> dict[str, Any]:
        squad_ids = {p.id for p in bundle.snapshot.players}
        return {
            str(item.player_id): item.model_dump()
            for item in items
            if item.player_id in squad_ids
        }

    @app.post("/api/snapshot")
    async def api_snapshot(req: SnapshotRequest) -> dict[str, Any]:
        try:
            bundle = await fetch_snap(req.team_id_or_url, demo=req.demo)
        except FPLClientError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        cal = db.get_calibration(bundle.snapshot.team_id)
        calibrated_snap = apply_calibration(bundle.snapshot, cal)
        calibrated_bundle = SnapshotBundle(snapshot=calibrated_snap, universe=bundle.universe)
        _set_cached_bundle(calibrated_snap.team_id, calibrated_bundle)

        # Lazy auto-review of previous unfinished/unreviewed GWs (0 LLM Tokens)
        new_reviews = []
        try:
            new_reviews = await auto_review_pending_runs(
                db, calibrated_snap.team_id, live_fetcher=fetch_live, limit=2
            )
        except FPLClientError:
            # Auto-review failure must not block the snapshot首屏
            new_reviews = []

        async def _run_background_intel(gw: int, universe: Any) -> None:
            if gw in active_intel_locks:
                return
            active_intel_locks.add(gw)
            try:
                await asyncio.wait_for(
                    run_intel(
                        gw=gw,
                        universe=universe,
                        storage=db,
                        llm_client=_resolve_intel_llm(),
                        force_refresh=False,
                    ),
                    timeout=25.0,
                )
            except asyncio.TimeoutError:
                failed_meta = IntelRunMeta(
                    gw=gw,
                    fetched_at=datetime.now(timezone.utc).isoformat(),
                    ttl_seconds=compute_intel_ttl_seconds(universe.deadline_time),
                    status="failed",
                    sources_ok=[],
                    sources_failed=["外部情报拉取超时（25s）"],
                )
                db.save_intel_run(failed_meta)
            except Exception:
                # External intel failure must never crash background worker
                pass
            finally:
                active_intel_locks.discard(gw)

        # Non-blocking pre-match intel load: return cached intel immediately; refresh in background if stale/not ok
        intel_items = db.list_intel_items(calibrated_snap.gw)
        intel_meta = db.get_intel_run(calibrated_snap.gw)
        if (
            auto_intel_on
            and not req.demo
            and not is_intel_run_fresh(
                intel_meta, deadline_time=calibrated_bundle.universe.deadline_time
            )
            and calibrated_snap.gw not in active_intel_locks
        ):
            task = asyncio.create_task(
                _run_background_intel(calibrated_snap.gw, calibrated_bundle.universe)
            )
            background_tasks.add(task)
            task.add_done_callback(background_tasks.discard)

        return {
            "snapshot": calibrated_snap.model_dump(),
            "new_reviews": [rv.model_dump() for rv in new_reviews],
            "history": _build_history_items(calibrated_snap.team_id, limit=10),
            "latest_gw_run": _get_latest_gw_run(calibrated_snap.team_id, calibrated_snap.gw),
            "squad_intel": _squad_intel_map(calibrated_bundle, intel_items),
            "intel_meta": intel_meta.model_dump() if intel_meta else None,
        }

    @app.post("/api/intel/refresh")
    async def api_intel_refresh(req: IntelRefreshRequest) -> dict[str, Any]:
        bundle = _get_cached_bundle(req.team_id)
        if bundle is None:
            try:
                bundle = await fetch_snap(req.team_id, demo=req.demo)
            except FPLClientError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
            cal = db.get_calibration(req.team_id)
            bundle = SnapshotBundle(
                snapshot=apply_calibration(bundle.snapshot, cal),
                universe=bundle.universe,
            )
            _set_cached_bundle(req.team_id, bundle)

        gw = bundle.snapshot.gw
        if gw in active_intel_locks:
            raise HTTPException(status_code=409, detail="该轮次赛前情报正在刷新中，请稍候。")
        active_intel_locks.add(gw)
        try:
            intel_res = await run_intel(
                gw=gw,
                universe=bundle.universe,
                storage=db,
                llm_client=_resolve_intel_llm(),
                force_refresh=True,
            )
        finally:
            active_intel_locks.discard(gw)

        squad_intel = _squad_intel_map(bundle, intel_res.items)
        if intel_res.cooldown_hit:
            message = "刚刷新过赛前情报，请 5 分钟后再试。"
        elif intel_res.meta and intel_res.meta.status == "failed":
            message = "外部情报源暂不可用，当前仅依据官方数据。"
        else:
            message = f"已更新 GW{gw} 赛前情报（队内命中 {len(squad_intel)} 条提醒）。"

        return {
            "meta": intel_res.meta.model_dump() if intel_res.meta else None,
            "squad_intel": squad_intel,
            "cooldown_hit": intel_res.cooldown_hit,
            "message": message,
        }

    @app.post("/api/calibrate")
    async def api_calibrate(req: CalibrateRequest) -> dict[str, Any]:
        cached = _get_cached_bundle(req.team_id)
        if req.reset:
            cal = db.save_calibration(req.team_id, reset=True)
            bundle_cache.pop(req.team_id, None)
            return {"calibration": cal.model_dump(), "snapshot": None}

        if cached is None:
            try:
                cached = await fetch_snap(req.team_id, demo=req.demo)
            except FPLClientError:
                cached = None

        ft_gw = cached.snapshot.gw if cached is not None else None
        cal = db.save_calibration(
            req.team_id,
            calibrated_ft=req.calibrated_ft,
            calibrated_ft_gw=ft_gw,
            selling_price_overrides=req.selling_price_overrides,
        )
        if cached is not None:
            updated_snap = apply_calibration(cached.snapshot, cal)
            _set_cached_bundle(
                req.team_id,
                SnapshotBundle(snapshot=updated_snap, universe=cached.universe),
            )
            return {"calibration": cal.model_dump(), "snapshot": updated_snap.model_dump()}
        return {"calibration": cal.model_dump(), "snapshot": None}

    @app.post("/api/agent/run")
    async def api_agent_run(req: AgentRunRequest, request: Request) -> StreamingResponse:
        # 1. Per-team concurrency lock
        if req.team_id in active_team_locks:
            raise HTTPException(status_code=409, detail="该球队正在推演中，请勿重复提交。")
        active_team_locks.add(req.team_id)

        try:
            bundle = _get_cached_bundle(req.team_id)
            if bundle is None:
                bundle = await fetch_snap(req.team_id, demo=req.demo)
            cal = db.get_calibration(req.team_id)
            calibrated_snap = apply_calibration(bundle.snapshot, cal)
            bundle = SnapshotBundle(snapshot=calibrated_snap, universe=bundle.universe)
            _set_cached_bundle(req.team_id, bundle)

            prev_rec: AgentOutputPayload | None = None
            prev_detail: dict[str, Any] | None = None
            if req.previous_run_id:
                try:
                    prev_run = db.get_decision_run(req.previous_run_id)
                    if prev_run.team_id == req.team_id:
                        prev_rec = prev_run.recommendation
                        prev_detail = prev_run.validated_move_detail
                except StorageError:
                    prev_rec = None
                    prev_detail = None

            # 2. Token cost rate-limit guard (0-token greetings are exempt)
            is_zero_token_greeting = (
                req.intent_hint == "auto"
                and not req.pasted_news.strip()
                and bool(_GREETING_RE.match(req.user_constraints.strip()))
            )
            if not is_zero_token_greeting:
                client_ip = request.client.host if request.client else "unknown"
                limiter.check_and_record(client_ip)
        except FPLClientError as exc:
            active_team_locks.discard(req.team_id)
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        except Exception:
            active_team_locks.discard(req.team_id)
            raise

        cached_intel_items = db.list_intel_items(bundle.snapshot.gw)

        async def event_stream() -> AsyncIterator[str]:
            queue: asyncio.Queue[TraceStep | None] = asyncio.Queue()

            async def on_event(step: TraceStep) -> None:
                await queue.put(step)

            async def _run() -> Any:
                try:
                    return await run_routed_agent(
                        bundle,
                        llm_client=get_llm(),
                        user_constraints=req.user_constraints,
                        pasted_news=req.pasted_news,
                        intent_hint=req.intent_hint,
                        previous_recommendation=prev_rec,
                        previous_move_detail=prev_detail,
                        chat_history=req.chat_history,
                        intel_items=cached_intel_items,
                        on_event=on_event,
                    )
                finally:
                    await queue.put(None)

            task = asyncio.create_task(_run())
            try:
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    yield _format_sse("step", item.model_dump())

                result = await task
                if result.status == "error":
                    yield _format_sse(
                        "error",
                        {
                            "mode": result.mode,
                            "status": "error",
                            "error_message": result.error_message or "AI 推理异常，请重试。",
                            "reasoning_trace": [s.model_dump() for s in result.reasoning_trace],
                        },
                    )
                elif result.mode == "oos":
                    yield _format_sse(
                        "final",
                        {
                            "mode": "oos",
                            "status": "ok",
                            "reply": result.oos_reply or "",
                        },
                    )
                elif result.mode == "fast_qa":
                    yield _format_sse(
                        "final",
                        {
                            "mode": "fast_qa",
                            "status": "ok",
                            "fast_qa": (
                                result.fast_qa.model_dump()
                                if result.fast_qa
                                else None
                            ),
                            "reasoning_trace": [s.model_dump() for s in result.reasoning_trace],
                        },
                    )
                elif result.mode == "chat_explain":
                    yield _format_sse(
                        "final",
                        {
                            "mode": "chat_explain",
                            "status": "ok",
                            "reply": result.chat_reply or "",
                            "reasoning_trace": [s.model_dump() for s in result.reasoning_trace],
                        },
                    )
                else:
                    run_id = str(uuid.uuid4())
                    squad_ids = {p.id for p in bundle.snapshot.players}
                    squad_intel_snapshot = [
                        item for item in cached_intel_items if item.player_id in squad_ids
                    ]
                    db.save_decision_run(
                        run_id,
                        bundle.snapshot,
                        result,
                        user_constraints=req.user_constraints,
                        pasted_news=req.pasted_news,
                        intel_snapshot=squad_intel_snapshot,
                    )
                    yield _format_sse(
                        "final",
                        {
                            "mode": "decision",
                            "run_id": run_id,
                            "status": result.status,
                            "recommendation": (
                                result.recommendation.model_dump()
                                if result.recommendation
                                else None
                            ),
                            "validated_move_detail": result.validated_move_detail,
                            "reasoning_trace": [s.model_dump() for s in result.reasoning_trace],
                        },
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                yield _format_sse(
                    "error",
                    {
                        "status": "error",
                        "error_message": f"推演服务发生异常：{exc}",
                        "reasoning_trace": [],
                    },
                )
            finally:
                active_team_locks.discard(req.team_id)
                if not task.done():
                    task.cancel()

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    @app.post("/api/decision/confirm")
    async def api_decision_confirm(req: ConfirmDecisionRequest) -> dict[str, Any]:
        try:
            updated = db.update_user_action(req.run_id, req.user_action)
        except StorageError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return {"run_id": updated.run_id, "user_action": updated.user_action}

    @app.post("/api/review")
    async def api_review(req: ReviewRequest) -> dict[str, Any]:
        try:
            run = db.get_decision_run(req.run_id)
            if run.user_action not in ("adopted_move", "adopted_hold"):
                raise StorageError("仅已确认采纳或决定不动的记录才可进行赛后复盘。", status_code=400)
            existing = db.get_review(req.run_id)
            if existing is not None and req.bad_case_tag is not None and req.manual_actual_points is None:
                updated = db.update_bad_case_tag(req.run_id, req.bad_case_tag)
                return {"review": updated.model_dump()}

            gw_finished, live_elements, gw_average_points = unpack_live_result(
                await fetch_live(run.gw)
            )
            review = compute_post_gw_review(
                run,
                live_elements,
                gw_finished=gw_finished,
                gw_average_points=gw_average_points,
                manual_actual_points=req.manual_actual_points,
                bad_case_tag=req.bad_case_tag or (existing.bad_case_tag if existing else ""),
            )
            db.save_review(review)
            return {"review": review.model_dump()}
        except StorageError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        except FPLClientError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    return app


app = create_app()
