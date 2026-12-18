"""Unit & fault-injection tests for V2.0 Step 3 (backend.intel)."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

from backend.agent import LLMResponse
from backend.fpl_client import load_demo_snapshot
from backend.intel import (
    IntelSource,
    RawArticle,
    align_and_validate_intel_items,
    filter_raw_articles,
    get_or_refresh_gw_intel,
    parse_rss_xml,
)
from backend.models import UniversePlayer
from backend.storage import SQLiteStorage

SAMPLE_RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Sky Sports | Football</title>
    <item>
      <title>Arsenal team news: Saka a doubt after knock in training</title>
      <description><![CDATA[<p>Mikel Arteta says Bukayo Saka suffered a slight knock in training and will be assessed late.</p>]]></description>
      <link>https://www.skysports.com/football/news/saka-knock</link>
      <pubDate>Thu, 04 Dec 2026 14:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Transfer gossip: Real Madrid eye summer move for striker</title>
      <description>La Liga club considering future options.</description>
      <link>https://www.skysports.com/football/news/gossip-1</link>
      <pubDate>Thu, 04 Dec 2026 13:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Old Arsenal injury update from last month</title>
      <description>Saka was injured three weeks ago.</description>
      <link>https://www.skysports.com/football/news/old-1</link>
      <pubDate>Tue, 10 Nov 2026 10:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""


class FakeIntelLLM:
    def __init__(self, reply_text: str) -> None:
        self.reply_text = reply_text
        self.call_count = 0

    async def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> LLMResponse:
        self.call_count += 1
        return LLMResponse(content=self.reply_text, tool_calls=[])


def test_parse_rss_xml_and_reject_html_challenge() -> None:
    articles = parse_rss_xml(SAMPLE_RSS_XML, "Sky Sports")
    assert len(articles) == 3
    assert articles[0].title.startswith("Arsenal team news")
    assert "<p>" not in articles[0].summary
    assert "Bukayo Saka" in articles[0].summary

    with pytest.raises(ValueError):
        parse_rss_xml("<html><body>Please verify you are human</body></html>", "Guardian")


def test_filter_raw_articles_72h_epl_and_keywords() -> None:
    bundle = load_demo_snapshot()
    now = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)
    articles = parse_rss_xml(SAMPLE_RSS_XML, "Sky Sports")
    # Add an FPL roundup article without a single club name
    articles.append(
        RawArticle(
            source_name="Fantasy Football Scout",
            title="FPL Gameweek 12 press conferences: Friday team news",
            summary="All the latest injury updates ahead of the deadline.",
            url="https://www.fantasyfootballscout.co.uk/2026/12/04/gw12-press",
            published_at="2026-12-04T14:30:00+00:00",
        )
    )

    filtered = filter_raw_articles(articles, bundle.universe, now=now)
    urls = [a.url for a in filtered]
    assert "https://www.skysports.com/football/news/saka-knock" in urls
    assert "https://www.fantasyfootballscout.co.uk/2026/12/04/gw12-press" in urls
    # Gossip without EPL team/injury and old 3-week article must be filtered out
    assert "https://www.skysports.com/football/news/gossip-1" not in urls
    assert "https://www.skysports.com/football/news/old-1" not in urls


def test_align_and_validate_drops_hallucinations_and_mismatches() -> None:
    bundle = load_demo_snapshot()
    # Add a second "Gordon" on LIV to test ambiguity without team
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
    filtered = [
        RawArticle(
            source_name="Sky Sports",
            title="Arsenal team news: Saka a doubt",
            summary="Bukayo Saka suffered a slight knock in training.",
            url="https://www.skysports.com/football/news/saka-knock",
            published_at="2026-12-04T14:00:00+00:00",
        )
    ]

    raw_llm_items = [
        # 1. Valid item -> should PASS
        {
            "player_name": "Saka",
            "team": "Arsenal",
            "signal_type": "injury",
            "risk_level": "medium",
            "summary_zh": "训练轻微磕碰，赛前再评估",
            "evidence_snippet": "Bukayo Saka suffered a slight knock in training.",
            "source_name": "Sky Sports",
            "article_title": "Arsenal team news: Saka a doubt",
            "article_url": "https://www.skysports.com/football/news/saka-knock",
            "published_at": "2026-12-04T14:00:00+00:00",
            "confidence": "high",
        },
        # 2. Fabricated URL -> DROP
        {
            "player_name": "Salah",
            "team": "Liverpool",
            "signal_type": "injury",
            "risk_level": "high",
            "summary_zh": "瞎编的伤病",
            "evidence_snippet": "Salah ruled out.",
            "article_url": "https://fake-site.example.com/salah",
        },
        # 3. Wrong team for Saka -> DROP
        {
            "player_name": "Saka",
            "team": "Chelsea",
            "signal_type": "injury",
            "risk_level": "high",
            "summary_zh": "错配球队",
            "evidence_snippet": "Saka suffered a knock.",
            "article_url": "https://www.skysports.com/football/news/saka-knock",
        },
        # 4. Evidence does not mention player (Palmer not in Saka snippet) -> DROP
        {
            "player_name": "Palmer",
            "team": "Chelsea",
            "signal_type": "rotation",
            "risk_level": "medium",
            "summary_zh": "原文根本没提 Palmer",
            "evidence_snippet": "Bukayo Saka suffered a slight knock in training.",
            "article_url": "https://www.skysports.com/football/news/saka-knock",
        },
        # 5. Ambiguous player name without team (2 Gordons) -> DROP
        {
            "player_name": "Gordon",
            "team": "",
            "signal_type": "injury",
            "risk_level": "medium",
            "summary_zh": "同名歧义",
            "evidence_snippet": "Gordon missed training.",
            "article_url": "https://www.skysports.com/football/news/saka-knock",
        },
    ]

    valid = align_and_validate_intel_items(
        raw_llm_items, gw=12, universe=bundle.universe, filtered_articles=filtered
    )
    assert len(valid) == 1
    assert valid[0].player_id == 8
    assert valid[0].player_name == "Saka"
    assert valid[0].team == "ARS"


def test_get_or_refresh_gw_intel_lazy_cache_partial_source_and_cooldown(tmp_path: Path) -> None:
    bundle = load_demo_snapshot()
    db = SQLiteStorage(tmp_path / "intel_e2e.db")
    now = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)
    http_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal http_calls
        http_calls += 1
        if "skysports" in str(request.url):
            return httpx.Response(
                200,
                text=SAMPLE_RSS_XML,
                headers={"content-type": "application/xml"},
            )
        raise httpx.ReadTimeout("source timed out", request=request)

    llm_payload = json.dumps(
        {
            "items": [
                {
                    "player_name": "Saka",
                    "team": "Arsenal",
                    "signal_type": "injury",
                    "risk_level": "medium",
                    "summary_zh": "训练轻微磕碰，赛前再评估",
                    "evidence_snippet": "Bukayo Saka suffered a slight knock in training.",
                    "source_name": "Sky Sports",
                    "article_title": "Arsenal team news: Saka a doubt after knock in training",
                    "article_url": "https://www.skysports.com/football/news/saka-knock",
                    "published_at": "2026-12-04T14:00:00+00:00",
                    "confidence": "high",
                }
            ]
        },
        ensure_ascii=False,
    )
    fake_llm = FakeIntelLLM(llm_payload)
    sources = [
        IntelSource("Sky Sports", "https://www.skysports.com/rss/12040"),
        IntelSource("BBC Sport", "https://feeds.bbci.co.uk/sport/football/rss.xml"),
    ]

    # 1. Cold start -> fetches RSS (1 ok, 1 timeout -> partial), calls LLM once
    res1 = asyncio.run(
        get_or_refresh_gw_intel(
            gw=12,
            universe=bundle.universe,
            storage=db,
            llm_client=fake_llm,
            sources=sources,
            transport=httpx.MockTransport(handler),
            now=now,
        )
    )
    assert res1.from_cache is False
    assert res1.meta is not None
    assert res1.meta.status == "partial"
    assert res1.meta.sources_ok == ["Sky Sports"]
    assert len(res1.meta.sources_failed) == 1
    assert len(res1.items) == 1
    assert res1.items[0].player_id == 8
    assert fake_llm.call_count == 1
    assert http_calls == 2

    # 2. Second call 10 min later -> cache hit, 0 HTTP calls, 0 LLM calls
    now_10m = datetime(2026, 12, 4, 15, 10, tzinfo=timezone.utc)
    res2 = asyncio.run(
        get_or_refresh_gw_intel(
            gw=12,
            universe=bundle.universe,
            storage=db,
            llm_client=fake_llm,
            sources=sources,
            transport=httpx.MockTransport(handler),
            now=now_10m,
        )
    )
    assert res2.from_cache is True
    assert res2.cooldown_hit is False
    assert fake_llm.call_count == 1
    assert http_calls == 2

    # 3. Manual force_refresh 2 min later -> blocked by 5-min cooldown
    now_2m = datetime(2026, 12, 4, 15, 2, tzinfo=timezone.utc)
    res3 = asyncio.run(
        get_or_refresh_gw_intel(
            gw=12,
            universe=bundle.universe,
            storage=db,
            llm_client=fake_llm,
            force_refresh=True,
            sources=sources,
            transport=httpx.MockTransport(handler),
            now=now_2m,
        )
    )
    assert res3.from_cache is True
    assert res3.cooldown_hit is True
    assert fake_llm.call_count == 1
    assert http_calls == 2


def test_get_or_refresh_all_sources_fail_graceful_degradation(tmp_path: Path) -> None:
    bundle = load_demo_snapshot()
    db = SQLiteStorage(tmp_path / "intel_fail.db")
    now = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)

    def fail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    fake_llm = FakeIntelLLM('{"items": []}')
    res = asyncio.run(
        get_or_refresh_gw_intel(
            gw=12,
            universe=bundle.universe,
            storage=db,
            llm_client=fake_llm,
            sources=[IntelSource("Sky Sports", "https://www.skysports.com/rss/12040")],
            transport=httpx.MockTransport(fail_handler),
            now=now,
        )
    )
    assert res.from_cache is False
    assert res.meta is not None
    assert res.meta.status == "failed"
    assert res.items == []
    assert fake_llm.call_count == 0


def test_openai_client_omits_empty_tools_and_forwards_response_format() -> None:
    from types import SimpleNamespace
    from backend.agent import OpenAICompatibleClient

    client = OpenAICompatibleClient(
        api_key="test-key",
        base_url="https://example.invalid",
        model="deepseek-chat",
        timeout_seconds=15.0,
        max_retries=1,
        response_format={"type": "json_object"},
    )
    assert client.model == "deepseek-chat"
    assert client.max_retries == 1
    assert client.response_format == {"type": "json_object"}

    captured: dict[str, Any] = {}

    async def fake_create(**kwargs: Any) -> Any:
        captured.update(kwargs)
        msg = SimpleNamespace(content='{"items": []}', tool_calls=[])
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    client._client.chat.completions.create = fake_create  # type: ignore[method-assign]
    resp = asyncio.run(client.complete([{"role": "user", "content": "hi"}], tools=[]))
    assert resp.content == '{"items": []}'
    assert "tools" not in captured
    assert captured["model"] == "deepseek-chat"
    assert captured["response_format"] == {"type": "json_object"}


def test_intel_extraction_failure_not_cached_as_ok_and_preserves_existing(
    tmp_path: Path,
) -> None:
    from backend.agent import LLMClientError
    from backend.models import IntelItem
    from backend.storage import is_intel_run_fresh

    bundle = load_demo_snapshot()
    db = SQLiteStorage(tmp_path / "intel_extract_fail.db")
    now = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)

    # Seed an existing valid intel item from earlier in the GW
    seed_item = IntelItem(
        gw=12,
        player_id=8,
        player_name="Saka",
        team="ARS",
        signal_type="injury",
        risk_level="medium",
        summary_zh="历史有效情报",
        evidence_snippet="Saka slight knock.",
        source_name="Sky Sports",
        article_title="Arsenal news",
        article_url="https://www.skysports.com/football/news/saka-seed",
        published_at="2026-12-04T12:00:00+00:00",
        confidence="high",
    )
    db.upsert_intel_items([seed_item])

    def ok_rss_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=SAMPLE_RSS_XML,
            headers={"content-type": "application/xml"},
        )

    class FailingLLM:
        async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> LLMResponse:
            raise LLMClientError("timeout")

    sources = [IntelSource("Sky Sports", "https://www.skysports.com/rss/12040")]

    # 1. Extraction fails -> status must be "partial" (NOT "ok"), existing items preserved, and NOT treated as fresh cache
    res1 = asyncio.run(
        get_or_refresh_gw_intel(
            gw=12,
            universe=bundle.universe,
            storage=db,
            llm_client=FailingLLM(),
            sources=sources,
            transport=httpx.MockTransport(ok_rss_handler),
            now=now,
        )
    )
    assert res1.meta is not None
    assert res1.meta.status == "partial"
    assert res1.meta.extracted_count == 0
    assert any("提炼" in s for s in res1.meta.sources_failed)
    assert len(res1.items) == 1
    assert res1.items[0].player_id == 8
    assert is_intel_run_fresh(res1.meta, deadline_time=None, now=now) is False

    # 2. Next request 10 min later -> bypasses 6h cache and retries extraction cleanly
    good_payload = json.dumps(
        {
            "items": [
                {
                    "player_name": "Saka",
                    "team": "Arsenal",
                    "signal_type": "return",
                    "risk_level": "low",
                    "summary_zh": "已恢复合练",
                    "evidence_snippet": "Bukayo Saka suffered a slight knock in training.",
                    "source_name": "Sky Sports",
                    "article_title": "Arsenal team news: Saka a doubt after knock in training",
                    "article_url": "https://www.skysports.com/football/news/saka-knock",
                    "published_at": "2026-12-04T14:00:00+00:00",
                    "confidence": "high",
                }
            ]
        },
        ensure_ascii=False,
    )
    now_10m = datetime(2026, 12, 4, 15, 10, tzinfo=timezone.utc)
    res2 = asyncio.run(
        get_or_refresh_gw_intel(
            gw=12,
            universe=bundle.universe,
            storage=db,
            llm_client=FakeIntelLLM(good_payload),
            sources=sources,
            transport=httpx.MockTransport(ok_rss_handler),
            now=now_10m,
        )
    )
    assert res2.from_cache is False
    assert res2.meta is not None
    assert res2.meta.status == "ok"
    assert res2.meta.extracted_count == 1
    assert is_intel_run_fresh(res2.meta, deadline_time=None, now=now_10m) is True


