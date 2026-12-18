"""V2.0 B-07: Automatic pre-match intelligence pipeline (RSS fetch, pre-filter, LLM extraction, deterministic alignment)."""

from __future__ import annotations

import asyncio
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
from pydantic import BaseModel

from backend.agent import LLMClient, LLMClientError
from backend.models import FPLUniverse, IntelItem, IntelRunMeta
from backend.storage import (
    INTEL_RETENTION_HOURS,
    SQLiteStorage,
    compute_intel_ttl_seconds,
    is_in_manual_refresh_cooldown,
    is_intel_run_fresh,
)

RSS_FETCH_TIMEOUT_SECONDS = 6.0
MAX_FILTERED_ARTICLES = 30
MAX_SUMMARY_CHARS = 300


@dataclass(frozen=True)
class IntelSource:
    name: str
    url: str


DEFAULT_INTEL_SOURCES: tuple[IntelSource, ...] = (
    IntelSource("Fantasy Football Scout", "https://www.fantasyfootballscout.co.uk/feed/"),
    IntelSource("Sky Sports", "https://www.skysports.com/rss/12040"),
    IntelSource("BBC Sport", "https://feeds.bbci.co.uk/sport/football/rss.xml"),
)

INTEL_KEYWORDS: tuple[str, ...] = (
    "injury",
    "injured",
    "doubt",
    "ruled out",
    "press conference",
    "team news",
    "rotation",
    "rested",
    "training",
    "knock",
    "fit",
    "fitness",
    "return",
    "suspended",
    "suspension",
    "ban",
    "hamstring",
    "knee",
    "ankle",
    "illness",
    "ill",
    "lineup",
    "starter",
    "manager",
    "sacked",
    "penalty",
    "penalties",
    "tactical",
    "free-kick",
    "corner",
)

FPL_ROUNDUP_KEYWORDS: tuple[str, ...] = (
    "fpl",
    "fantasy premier league",
    "gameweek",
    "press conference",
    "team news",
    "injury news",
    "scout notes",
)

TEAM_ALIASES_BY_SHORT: dict[str, tuple[str, ...]] = {
    "ARS": ("arsenal", "gunners"),
    "AVL": ("aston villa", "villa"),
    "BHA": ("brighton", "seagulls"),
    "BOU": ("bournemouth", "cherries"),
    "BRE": ("brentford", "bees"),
    "BUR": ("burnley", "clarets"),
    "CHE": ("chelsea", "blues"),
    "CRY": ("crystal palace", "palace"),
    "EVE": ("everton", "toffees"),
    "FUL": ("fulham", "cottagers"),
    "IPS": ("ipswich",),
    "LEE": ("leeds",),
    "LEI": ("leicester", "foxes"),
    "LIV": ("liverpool", "reds"),
    "MCI": ("man city", "manchester city"),
    "MUN": ("man utd", "man united", "manchester united"),
    "NEW": ("newcastle", "magpies"),
    "NFO": ("nottingham forest", "nottm forest", "forest"),
    "SHU": ("sheffield united",),
    "SOU": ("southampton", "saints"),
    "SUN": ("sunderland",),
    "TOT": ("tottenham", "spurs"),
    "WHU": ("west ham", "hammers"),
    "WOL": ("wolves", "wolverhampton"),
}

INTEL_EXTRACTOR_SYSTEM_PROMPT = """你是 FPL 赛前情报提炼员。请只根据下方提供的英超新闻标题与摘要列表，提取明确提及具体英超球员的 4 类有效动态：
- injury（伤病/生病/停赛）
- rotation（可能轮休/替补风险）
- return（恢复合练/提前复出）
- role（换帅/点球手易主/战术位置显著变化）

严格遵守以下红线：
1. 绝不编造原文未提及的伤病或球员，没有明确点名具体球员的泛泛报道一律忽略；
2. 每条输出必须附上原文里的原句摘录（evidence_snippet）以及原文链接（article_url，必须与输入完全一致）；
3. 球员名使用英文原名（player_name），球队名使用英超官方英文队名或简称（team），summary_zh 用 1 句自然简洁中文总结；
4. risk_level 规则：大概率缺阵/停赛/轮休填 "high"，伤疑/赛前评估/轻度轮换风险填 "medium"，复出利好或纯角色提示填 "low"；
5. 仅输出合法 JSON，格式为：
{
  "items": [
    {
      "player_name": "Saka",
      "team": "Arsenal",
      "signal_type": "injury",
      "risk_level": "medium",
      "summary_zh": "训练轻微磕碰，赛前再评估，存在轮休或替补风险",
      "evidence_snippet": "Saka suffered a slight knock in training and will be assessed late.",
      "source_name": "Sky Sports",
      "article_title": "Arsenal team news",
      "article_url": "https://...",
      "published_at": "2026-12-04T14:00:00+00:00",
      "confidence": "high"
    }
  ]
}
若无有效球员动态则返回 {"items": []}。不要输出 JSON 以外的任何文字。"""

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class RawArticle(BaseModel):
    """Normalized RSS/Atom article entry prior to LLM extraction."""

    source_name: str
    title: str
    summary: str = ""
    url: str
    published_at: str


@dataclass
class IntelRefreshResult:
    items: list[IntelItem]
    meta: IntelRunMeta | None
    from_cache: bool
    cooldown_hit: bool = False


def _fold_text(text: str) -> str:
    """Lowercase and strip accents for robust player/team matching."""
    normalized = unicodedata.normalize("NFKD", text)
    ascii_only = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return _WHITESPACE_RE.sub(" ", ascii_only).strip().lower()


def _strip_html(raw: str) -> str:
    text = _HTML_TAG_RE.sub(" ", raw or "")
    return _WHITESPACE_RE.sub(" ", text).strip()


def _parse_pub_date(raw: str | None, *, fallback: datetime | None = None) -> str:
    if raw:
        val = raw.strip()
        try:
            dt = parsedate_to_datetime(val)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError):
            pass
        iso = val[:-1] + "+00:00" if val.endswith("Z") else val
        try:
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
        except ValueError:
            pass
    base = (fallback or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return base.isoformat()


def _parse_iso_utc(value: str) -> datetime | None:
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


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1].lower()
    return tag.lower()


def parse_rss_xml(
    xml_text: str,
    source_name: str,
    *,
    fallback_now: datetime | None = None,
) -> list[RawArticle]:
    """Deterministically parse RSS 2.0 or Atom XML into RawArticle list."""
    if not xml_text or not xml_text.strip():
        raise ValueError("Empty RSS payload")

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid XML from {source_name}: {exc}") from exc

    root_tag = _local_tag(root.tag)
    if root_tag == "html":
        raise ValueError(f"HTML challenge/page returned instead of RSS XML from {source_name}")

    articles: list[RawArticle] = []
    nodes = [el for el in root.iter() if _local_tag(el.tag) in ("item", "entry")]

    for node in nodes:
        title = ""
        summary = ""
        url = ""
        pub_raw = ""

        for child in node:
            cname = _local_tag(child.tag)
            text = (child.text or "").strip()
            if cname == "title" and not title:
                title = _strip_html(text)
            elif cname in ("description", "summary", "content") and not summary:
                summary = _strip_html(text)[:MAX_SUMMARY_CHARS]
            elif cname == "link" and not url:
                url = text or (child.attrib.get("href") or "").strip()
            elif cname in ("pubdate", "published", "updated") and not pub_raw:
                pub_raw = text

        if not title or not url:
            continue

        articles.append(
            RawArticle(
                source_name=source_name,
                title=title,
                summary=summary,
                url=url,
                published_at=_parse_pub_date(pub_raw, fallback=fallback_now),
            )
        )

    return articles


async def fetch_rss_sources(
    sources: tuple[IntelSource, ...] | list[IntelSource] = DEFAULT_INTEL_SOURCES,
    *,
    timeout_seconds: float = RSS_FETCH_TIMEOUT_SECONDS,
    transport: httpx.AsyncBaseTransport | None = None,
    now: datetime | None = None,
) -> tuple[list[RawArticle], list[str], list[str]]:
    """Concurrently fetch RSS feeds with per-source timeout & fault isolation."""
    headers = {"User-Agent": "OneMove-FPL-Agent/2.0 (+https://github.com/nikkuta/FPL)"}
    async with httpx.AsyncClient(
        timeout=timeout_seconds,
        follow_redirects=True,
        headers=headers,
        transport=transport,
    ) as client:
        async def _fetch_one(src: IntelSource) -> tuple[IntelSource, list[RawArticle] | str]:
            try:
                resp = await client.get(src.url)
                if resp.status_code >= 400:
                    return src, f"{src.name}: HTTP {resp.status_code}"
                ctype = resp.headers.get("content-type", "").lower()
                if "text/html" in ctype and "<rss" not in resp.text[:400].lower() and "<feed" not in resp.text[:400].lower():
                    return src, f"{src.name}: non-RSS HTML response"
                parsed = parse_rss_xml(resp.text, src.name, fallback_now=now)
                return src, parsed
            except (httpx.TimeoutException, httpx.RequestError) as exc:
                return src, f"{src.name}: network error ({type(exc).__name__})"
            except ValueError as exc:
                return src, f"{src.name}: parse error ({exc})"

        results = await asyncio.gather(*(_fetch_one(s) for s in sources))

    all_articles: list[RawArticle] = []
    sources_ok: list[str] = []
    sources_failed: list[str] = []

    for src, outcome in results:
        if isinstance(outcome, str):
            sources_failed.append(outcome)
        else:
            sources_ok.append(src.name)
            all_articles.extend(outcome)

    return all_articles, sources_ok, sources_failed


def _build_active_team_terms(universe: FPLUniverse) -> set[str]:
    terms: set[str] = set()
    for short_name in universe.teams.values():
        short_upper = short_name.upper()
        aliases = TEAM_ALIASES_BY_SHORT.get(short_upper, ())
        for alias in aliases:
            terms.add(alias.lower())
        if len(short_name) >= 4:
            terms.add(short_name.lower())
    return terms


def _contains_keyword(haystack: str, keyword: str) -> bool:
    if " " in keyword or "-" in keyword:
        return keyword in haystack
    return re.search(rf"\b{re.escape(keyword)}\b", haystack) is not None


def filter_raw_articles(
    articles: list[RawArticle],
    universe: FPLUniverse,
    *,
    retention_hours: int = INTEL_RETENTION_HOURS,
    max_articles: int = MAX_FILTERED_ARTICLES,
    now: datetime | None = None,
) -> list[RawArticle]:
    """Deterministic pre-filter: 72h window + EPL teams/FPL roundup + 4-category keywords + dedup."""
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cutoff = current - timedelta(hours=retention_hours)
    team_terms = _build_active_team_terms(universe)

    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    kept: list[RawArticle] = []

    for art in articles:
        pub_dt = _parse_iso_utc(art.published_at)
        if pub_dt is not None and pub_dt < cutoff:
            continue

        norm_url = art.url.strip().lower()
        norm_title = _fold_text(art.title)
        if norm_url in seen_urls or norm_title in seen_titles:
            continue

        haystack = _fold_text(f"{art.title} {art.summary}")
        has_keyword = any(_contains_keyword(haystack, kw) for kw in INTEL_KEYWORDS)
        if not has_keyword:
            continue

        has_team = any(_contains_keyword(haystack, t) for t in team_terms)
        is_roundup = any(_contains_keyword(haystack, rk) for rk in FPL_ROUNDUP_KEYWORDS)
        if not (has_team or is_roundup):
            continue

        seen_urls.add(norm_url)
        seen_titles.add(norm_title)
        kept.append(art)

    kept.sort(key=lambda a: a.published_at, reverse=True)
    return kept[:max_articles]


async def _extract_intel_with_status(
    articles: list[RawArticle],
    llm_client: LLMClient,
) -> tuple[list[dict[str, Any]], bool]:
    """One-shot LLM structured extraction from pre-filtered articles, returning (items, ok)."""
    if not articles:
        return [], True

    payload_lines = [
        json.dumps(
            {
                "source_name": a.source_name,
                "published_at": a.published_at,
                "title": a.title,
                "summary": a.summary[:MAX_SUMMARY_CHARS],
                "url": a.url,
            },
            ensure_ascii=False,
        )
        for a in articles
    ]
    user_content = "以下是近 72 小时筛选后的英超赛前新闻摘要（每行一条 JSON）：\n" + "\n".join(
        payload_lines
    )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": INTEL_EXTRACTOR_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

    try:
        resp = await llm_client.complete(messages, tools=[])
    except LLMClientError:
        return [], False

    raw_text = (resp.content or "").strip()
    if not raw_text:
        return [], False

    cleaned = _CODE_FENCE_RE.sub("", raw_text).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        return [], False

    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return [], False

    return [item for item in data["items"] if isinstance(item, dict)], True


async def extract_intel_with_llm(
    articles: list[RawArticle],
    llm_client: LLMClient,
) -> list[dict[str, Any]]:
    """One-shot LLM structured extraction from pre-filtered articles."""
    items, _ = await _extract_intel_with_status(articles, llm_client)
    return items


def _resolve_team_short(raw_team: str, universe: FPLUniverse) -> str | None:
    folded = _fold_text(raw_team)
    if not folded:
        return None
    for short_code in universe.teams.values():
        if folded == short_code.lower():
            return short_code
        aliases = TEAM_ALIASES_BY_SHORT.get(short_code.upper(), ())
        if any(folded == alias or alias in folded for alias in aliases):
            return short_code
    return None


def _evidence_mentions_player(evidence: str, web_name: str, full_name: str) -> bool:
    folded_ev = _fold_text(evidence)
    if not folded_ev:
        return False
    tokens: set[str] = set()
    for candidate in (web_name, full_name):
        folded = _fold_text(candidate)
        if len(folded) >= 3:
            tokens.add(folded)
        parts = [p for p in re.split(r"[\s\-'.]+", folded) if len(p) >= 3]
        if parts:
            tokens.add(parts[-1])  # surname
    return any(tok in folded_ev for tok in tokens)


def align_and_validate_intel_items(
    raw_items: list[dict[str, Any]],
    *,
    gw: int,
    universe: FPLUniverse,
    filtered_articles: list[RawArticle],
) -> list[IntelItem]:
    """Deterministic entity alignment & anti-hallucination validator.

    Drops any item that:
    - references a URL not in `filtered_articles`
    - cannot uniquely resolve to an active player_id in `universe` (with matching team)
    - has empty `evidence_snippet` or snippet does not mention the player
    - has invalid signal_type / risk_level
    """
    article_by_url = {a.url.strip(): a for a in filtered_articles}
    valid_signals = {"injury", "rotation", "return", "role"}
    valid_risks = {"high", "medium", "low"}
    valid_confidences = {"high", "medium"}

    validated: list[IntelItem] = []
    seen_player_ids: dict[int, IntelItem] = {}

    for raw in raw_items:
        url = str(raw.get("article_url") or "").strip()
        if not url or url not in article_by_url:
            continue
        source_art = article_by_url[url]

        signal_type = str(raw.get("signal_type") or "").strip().lower()
        risk_level = str(raw.get("risk_level") or "").strip().lower()
        confidence = str(raw.get("confidence") or "medium").strip().lower()
        if signal_type not in valid_signals or risk_level not in valid_risks:
            continue
        if confidence not in valid_confidences:
            confidence = "medium"

        summary_zh = str(raw.get("summary_zh") or "").strip()
        evidence = str(raw.get("evidence_snippet") or "").strip()
        raw_name = str(raw.get("player_name") or "").strip()
        raw_team = str(raw.get("team") or "").strip()
        if not summary_zh or not evidence or not raw_name:
            continue

        resolved_team = _resolve_team_short(raw_team, universe) if raw_team else None
        if raw_team and resolved_team is None:
            # Explicit team name provided by LLM does not match any active EPL team
            continue

        q_name = _fold_text(raw_name)
        pool = [
            p
            for p in universe.players.values()
            if resolved_team is None or p.team.upper() == resolved_team.upper()
        ]

        exact = [
            p
            for p in pool
            if _fold_text(p.name) == q_name or _fold_text(p.full_name) == q_name
        ]
        if len(exact) == 1:
            matched = exact[0]
        elif len(exact) > 1:
            continue
        else:
            # Fallback: surname/substring match only when unique within the team/pool
            partial = [
                p
                for p in pool
                if q_name in _fold_text(p.full_name) or _fold_text(p.name) in q_name
            ]
            if len(partial) != 1:
                continue
            matched = partial[0]

        if not _evidence_mentions_player(evidence, matched.name, matched.full_name):
            continue

        pub_at = str(raw.get("published_at") or "").strip()
        if _parse_iso_utc(pub_at) is None:
            pub_at = source_art.published_at

        item = IntelItem(
            gw=gw,
            player_id=matched.id,
            player_name=matched.name,
            team=matched.team,
            signal_type=signal_type,  # type: ignore[arg-type]
            risk_level=risk_level,  # type: ignore[arg-type]
            summary_zh=summary_zh,
            evidence_snippet=evidence,
            source_name=str(raw.get("source_name") or source_art.source_name).strip(),
            article_title=str(raw.get("article_title") or source_art.title).strip(),
            article_url=source_art.url,
            published_at=pub_at,
            confidence=confidence,  # type: ignore[arg-type]
        )

        prev = seen_player_ids.get(matched.id)
        if prev is None or item.published_at >= prev.published_at:
            seen_player_ids[matched.id] = item

    validated.extend(seen_player_ids.values())
    return validated


async def get_or_refresh_gw_intel(
    *,
    gw: int,
    universe: FPLUniverse,
    storage: SQLiteStorage,
    llm_client: LLMClient | None = None,
    force_refresh: bool = False,
    sources: tuple[IntelSource, ...] | list[IntelSource] = DEFAULT_INTEL_SOURCES,
    transport: httpx.AsyncBaseTransport | None = None,
    now: datetime | None = None,
) -> IntelRefreshResult:
    """Lazy-load or refresh pre-match intel for `gw` with TTL, cooldown, and graceful degradation."""
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    existing_run = storage.get_intel_run(gw)

    if force_refresh and is_in_manual_refresh_cooldown(existing_run, now=current):
        return IntelRefreshResult(
            items=storage.list_intel_items(gw, now=current),
            meta=existing_run,
            from_cache=True,
            cooldown_hit=True,
        )

    if not force_refresh and is_intel_run_fresh(
        existing_run, deadline_time=universe.deadline_time, now=current
    ):
        return IntelRefreshResult(
            items=storage.list_intel_items(gw, now=current),
            meta=existing_run,
            from_cache=True,
            cooldown_hit=False,
        )

    ttl_seconds = compute_intel_ttl_seconds(universe.deadline_time, now=current)
    raw_articles, sources_ok, sources_failed = await fetch_rss_sources(
        sources=sources,
        transport=transport,
        now=current,
    )

    if not sources_ok:
        failed_meta = IntelRunMeta(
            gw=gw,
            fetched_at=current.isoformat(),
            ttl_seconds=ttl_seconds,
            status="failed",
            sources_ok=[],
            sources_failed=sources_failed,
            raw_count=0,
            filtered_count=0,
            extracted_count=0,
        )
        storage.save_intel_run(failed_meta)
        return IntelRefreshResult(
            items=storage.list_intel_items(gw, now=current),
            meta=failed_meta,
            from_cache=False,
            cooldown_hit=False,
        )

    filtered = filter_raw_articles(raw_articles, universe, now=current)
    valid_items: list[IntelItem] = []
    extraction_ok = True

    if filtered:
        if llm_client is None:
            extraction_ok = False
            sources_failed.append("未配置情报提炼模型")
        else:
            extracted_raw, extraction_ok = await _extract_intel_with_status(
                filtered, llm_client
            )
            if not extraction_ok:
                sources_failed.append("赛前情报提炼失败或超时")
            else:
                valid_items = align_and_validate_intel_items(
                    extracted_raw,
                    gw=gw,
                    universe=universe,
                    filtered_articles=filtered,
                )
                if valid_items:
                    storage.upsert_intel_items(valid_items)

    status = "ok" if (not sources_failed and extraction_ok) else "partial"
    meta = IntelRunMeta(
        gw=gw,
        fetched_at=current.isoformat(),
        ttl_seconds=ttl_seconds,
        status=status,  # type: ignore[arg-type]
        sources_ok=sources_ok,
        sources_failed=sources_failed,
        raw_count=len(raw_articles),
        filtered_count=len(filtered),
        extracted_count=len(valid_items),
    )
    storage.save_intel_run(meta)

    return IntelRefreshResult(
        items=storage.list_intel_items(gw, now=current),
        meta=meta,
        from_cache=False,
        cooldown_hit=False,
    )
