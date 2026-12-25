from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass(frozen=True)
class SourceDef:
    id: str
    name: str
    kind: str  # "rss" | "hackernews" | "sec_edgar" | "x_signals"
    url: str
    default_category: str
    priority_weight: float = 1.0
    track: str = "news"  # "news" | "social"
    extra: Dict[str, str] = field(default_factory=dict)


# 仅监控官方号与创始人/高管本人号，严禁第三方爆料号
X_TRACKED_ACCOUNTS: List[Dict[str, Any]] = [
    # OpenAI
    {"handle": "OpenAI", "org": "OpenAI", "role": "official", "name": "OpenAI", "tickers": ["MSFT", "NVDA"], "category": "AI圈"},
    {"handle": "sama", "org": "OpenAI", "role": "executive", "name": "Sam Altman", "tickers": ["MSFT", "NVDA"], "category": "AI圈"},
    {"handle": "gdb", "org": "OpenAI", "role": "executive", "name": "Greg Brockman", "tickers": ["MSFT", "NVDA"], "category": "AI圈"},
    # Anthropic (Claude)
    {"handle": "AnthropicAI", "org": "Anthropic", "role": "official", "name": "Anthropic", "tickers": ["AMZN", "GOOGL", "NVDA"], "category": "AI圈"},
    # Google / Gemini
    {"handle": "GoogleDeepMind", "org": "Google", "role": "official", "name": "Google DeepMind", "tickers": ["GOOGL", "NVDA"], "category": "AI圈"},
    {"handle": "GeminiApp", "org": "Google", "role": "official", "name": "Google Gemini", "tickers": ["GOOGL"], "category": "AI圈"},
    {"handle": "demishassabis", "org": "Google", "role": "executive", "name": "Demis Hassabis", "tickers": ["GOOGL"], "category": "AI圈"},
    {"handle": "sundarpichai", "org": "Google", "role": "executive", "name": "Sundar Pichai", "tickers": ["GOOGL"], "category": "AI圈"},
    {"handle": "OfficialLoganK", "org": "Google", "role": "executive", "name": "Logan Kilpatrick", "tickers": ["GOOGL"], "category": "AI圈"},
    # xAI / Grok
    {"handle": "xai", "org": "xAI", "role": "official", "name": "xAI", "tickers": ["TSLA", "NVDA"], "category": "AI圈"},
    {"handle": "grok", "org": "xAI", "role": "official", "name": "Grok", "tickers": ["TSLA", "NVDA"], "category": "AI圈"},
    {"handle": "elonmusk", "org": "xAI", "role": "executive", "name": "Elon Musk", "tickers": ["TSLA", "NVDA"], "category": "AI圈"},
    # Meta
    {"handle": "AIatMeta", "org": "Meta", "role": "official", "name": "AI at Meta", "tickers": ["META", "NVDA"], "category": "AI圈"},
    {"handle": "ylecun", "org": "Meta", "role": "executive", "name": "Yann LeCun", "tickers": ["META"], "category": "AI圈"},
]

X_ACCOUNT_MAP: Dict[str, Dict[str, Any]] = {
    acc["handle"].lower(): acc for acc in X_TRACKED_ACCOUNTS
}


SEC_TICKERS: List[Dict[str, str]] = [
    {"ticker": "NVDA", "name": "NVIDIA", "cik": "0001045810"},
    {"ticker": "AMD", "name": "AMD", "cik": "0000002488"},
    {"ticker": "MSFT", "name": "Microsoft", "cik": "0000789019"},
    {"ticker": "GOOGL", "name": "Alphabet", "cik": "0001652044"},
    {"ticker": "META", "name": "Meta", "cik": "0001326801"},
    {"ticker": "AAPL", "name": "Apple", "cik": "0000320193"},
    {"ticker": "AMZN", "name": "Amazon", "cik": "0001018724"},
    {"ticker": "AVGO", "name": "Broadcom", "cik": "0001730168"},
    {"ticker": "INTC", "name": "Intel", "cik": "0000050863"},
    {"ticker": "TSLA", "name": "Tesla", "cik": "0001318605"},
]


SOURCES: List[SourceDef] = [
    # --- AI圈 ---
    SourceDef(
        id="techcrunch_ai",
        name="TechCrunch AI",
        kind="rss",
        url="https://techcrunch.com/category/artificial-intelligence/feed/",
        default_category="AI圈",
        priority_weight=1.35,
    ),
    SourceDef(
        id="theverge_ai",
        name="The Verge AI",
        kind="rss",
        url="https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
        default_category="AI圈",
        priority_weight=1.2,
    ),
    SourceDef(
        id="openai_news",
        name="OpenAI News",
        kind="rss",
        url="https://openai.com/news/rss.xml",
        default_category="AI圈",
        priority_weight=1.8,
    ),
    SourceDef(
        id="hackernews",
        name="Hacker News",
        kind="hackernews",
        url="https://hacker-news.firebaseio.com/v0/topstories.json",
        default_category="AI圈",
        priority_weight=1.0,
    ),
    # --- 显卡芯片 / 半导体 ---
    SourceDef(
        id="nvidia_blog",
        name="NVIDIA Blog",
        kind="rss",
        url="https://blogs.nvidia.com/feed/",
        default_category="显卡芯片",
        priority_weight=1.7,
    ),
    SourceDef(
        id="videocardz",
        name="VideoCardz",
        kind="rss",
        url="https://videocardz.com/rss-feed",
        default_category="显卡芯片",
        priority_weight=1.35,
    ),
    SourceDef(
        id="tomshardware",
        name="Tom's Hardware",
        kind="rss",
        url="https://www.tomshardware.com/feeds/all",
        default_category="显卡芯片",
        priority_weight=1.25,
    ),
    SourceDef(
        id="semiengineering",
        name="SemiEngineering",
        kind="rss",
        url="https://semiengineering.com/feed/",
        default_category="显卡芯片",
        priority_weight=1.3,
    ),
    SourceDef(
        id="arstechnica",
        name="Ars Technica",
        kind="rss",
        url="https://feeds.arstechnica.com/arstechnica/technology-lab",
        default_category="科技前沿",
        priority_weight=1.15,
    ),
    # --- 美股政策 & 市场 ---
    SourceDef(
        id="cnbc_tech",
        name="CNBC Tech",
        kind="rss",
        url="https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=19854910",
        default_category="美股政策",
        priority_weight=1.55,
    ),
    SourceDef(
        id="cnbc_markets",
        name="CNBC Markets",
        kind="rss",
        url="https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114",
        default_category="美股政策",
        priority_weight=1.5,
    ),
    SourceDef(
        id="yahoo_finance",
        name="Yahoo Finance",
        kind="rss",
        url="https://feeds.finance.yahoo.com/rss/2.0/headline?s=NVDA,AMD,TSM,MSFT,GOOGL,META,AAPL,AMZN,AVGO,INTC,TSLA&region=US&lang=en-US",
        default_category="巨头财报",
        priority_weight=1.45,
    ),
    SourceDef(
        id="marketwatch",
        name="MarketWatch",
        kind="rss",
        url="https://feeds.content.dowjones.io/public/rss/mw_topstories",
        default_category="美股政策",
        priority_weight=1.35,
    ),
    SourceDef(
        id="fed_press",
        name="Federal Reserve",
        kind="rss",
        url="https://www.federalreserve.gov/feeds/press_all.xml",
        default_category="美股政策",
        priority_weight=1.85,
    ),
    # --- 巨头财报 / 重大公告 (SEC EDGAR) ---
    SourceDef(
        id="sec_edgar",
        name="SEC EDGAR",
        kind="sec_edgar",
        url="https://data.sec.gov/submissions/CIK{cik}.json",
        default_category="巨头财报",
        priority_weight=1.95,
    ),
    # --- 𝕏 大佬信号线（双通道：小号 X List 主通道 + 多镜像 Nitter/RSSHub 免登录兜底 + 官方博客源兜底） ---
    SourceDef(
        id="x_signals",
        name="𝕏 AI大佬信号",
        kind="x_signals",
        url="x://list-or-fallback",
        default_category="AI圈",
        priority_weight=1.65,
        track="social",
    ),
    SourceDef(
        id="anthropic_blog",
        name="Anthropic 官方博客",
        kind="rss",
        url="https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_anthropic_news.xml",
        default_category="AI圈",
        priority_weight=1.8,
        track="social",
        extra={
            "author_handle": "@AnthropicAI",
            "org": "Anthropic",
            "signal_type": "官方发布",
            "default_tickers": "AMZN,GOOGL,NVDA",
            "fallback_html": "https://www.anthropic.com/news",
        },
    ),
    SourceDef(
        id="meta_newsroom",
        name="Meta 官方新闻室",
        kind="rss",
        url="https://about.fb.com/news/feed/",
        default_category="AI圈",
        priority_weight=1.55,
        track="social",
        extra={
            "author_handle": "@AIatMeta",
            "org": "Meta",
            "signal_type": "官方发布",
            "default_tickers": "META",
            "filter_ai_tech": "1",
        },
    ),
    SourceDef(
        id="meta_ai_eng",
        name="Meta AI Engineering",
        kind="rss",
        url="https://engineering.fb.com/category/ai-research/feed/",
        default_category="AI圈",
        priority_weight=1.6,
        track="social",
        extra={
            "author_handle": "@AIatMeta",
            "org": "Meta",
            "signal_type": "官方发布",
            "default_tickers": "META,NVDA",
        },
    ),
    SourceDef(
        id="deepmind_blog",
        name="Google DeepMind 博客",
        kind="rss",
        url="https://deepmind.google/blog/rss.xml",
        default_category="AI圈",
        priority_weight=1.7,
        track="social",
        extra={
            "author_handle": "@GoogleDeepMind",
            "org": "Google",
            "signal_type": "官方发布",
            "default_tickers": "GOOGL,NVDA",
        },
    ),
]
