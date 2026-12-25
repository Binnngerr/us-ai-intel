from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Set, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .collector import RawItem

_STOPWORDS = {
    "the", "a", "an", "and", "or", "for", "of", "to", "in", "on", "at", "by", "with", "from",
    "is", "are", "was", "were", "be", "been", "as", "that", "this", "it", "its", "into", "over",
    "after", "before", "new", "more", "most", "up", "down", "out", "off", "about", "how", "why",
    "what", "says", "said", "will", "would", "could", "can", "just", "now", "here", "here's",
    "report", "reports", "update", "updates", "breaking", "news",
}

_DROP_PATTERNS = re.compile(
    r"\b("
    r"best buy|score a \$\d+|save \$\d+|saving on this|now \$\d+|gaming pc|coupon|promo code|discount code|"
    r"prime day|black friday|cyber monday|horoscope|recipe|wordle|crossword|strands|connections hint|"
    r"netflix|hbo|movie review|tv show|spotify wrapped|lego set|gaming chair|keyboard review|mouse review|"
    r"air fryer|smartwatch deal|vacuum deal|coffee maker|christmas gifts?|gifting your kids"
    r")\b",
    re.IGNORECASE,
)

# 股票代码 -> 匹配正则（严格词边界）
_TICKER_RULES: List[Tuple[str, re.Pattern]] = [
    ("NVDA", re.compile(r"\b(nvidia|nvda|geforce|rtx|blackwell|rubin|cuda|hopper|dgx|jensen huang)\b", re.I)),
    ("AMD", re.compile(r"\b(amd|radeon|ryzen|epyc|instinct|mi3\d\d|lisa su)\b", re.I)),
    ("TSM", re.compile(r"\b(tsmc|tsm|taiwan semiconductor)\b", re.I)),
    ("MSFT", re.compile(r"\b(microsoft|msft|azure|copilot|satya nadella)\b", re.I)),
    ("GOOGL", re.compile(r"\b(google|alphabet|googl|goog|deepmind|gemini|tpu|waymo)\b", re.I)),
    ("META", re.compile(r"\b(meta platforms|\bmeta\b|zuckerberg|llama\s*\d|threads)\b", re.I)),
    ("AAPL", re.compile(r"\b(apple|aapl|iphone|macbook|m4\s+chip|m5\s+chip|tim cook|apple intelligence)\b", re.I)),
    ("AMZN", re.compile(r"\b(amazon|amzn|\baws\b|trainium|inferentia|bedrock|andy jassy)\b", re.I)),
    ("AVGO", re.compile(r"\b(broadcom|avgo|vmware)\b", re.I)),
    ("INTC", re.compile(r"\b(intel|intc|gaudi|core ultra|panther lake|foundry)\b", re.I)),
    ("TSLA", re.compile(r"\b(tesla|tsla|elon musk|musk|fsd|optimus|robotaxi|xai|spacex|starship)\b", re.I)),
    ("MU", re.compile(r"\b(micron|\bmu\b|hbm3e|hbm4)\b", re.I)),
    ("ASML", re.compile(r"\b(asml|euv|lithography)\b", re.I)),
    ("ARM", re.compile(r"\b(arm holdings|\barm\b\s+chip|\barm\b\s+cpu)\b", re.I)),
    ("ORCL", re.compile(r"\b(oracle|orcl|stargate)\b", re.I)),
    ("QCOM", re.compile(r"\b(qualcomm|qcom|snapdragon)\b", re.I)),
    ("PLTR", re.compile(r"\b(palantir|pltr)\b", re.I)),
    ("SMCI", re.compile(r"\b(super micro|supermicro|smci)\b", re.I)),
]

_CORE_TOPICS: Dict[str, List[Tuple[str, float]]] = {
    "AI圈": [
        ("openai", 2.2), ("chatgpt", 1.8), ("anthropic", 2.2), ("claude", 2.0), ("gemini", 1.9),
        ("deepseek", 2.2), ("llama", 1.7), ("grok", 1.7), ("xai", 1.9), ("mistral", 1.5),
        ("qwen", 1.6), ("llm", 1.5), ("artificial intelligence", 1.6), (" ai ", 1.3),
        ("model", 1.0), ("agent", 1.1), ("reasoning", 1.2), ("multimodal", 1.1), ("benchmark", 1.0),
        ("data center", 1.6), ("datacenter", 1.6), ("stargate", 2.0), ("inference", 1.4),
    ],
    "显卡芯片": [
        ("gpu", 2.4), ("graphics card", 2.1), ("rtx", 2.2), ("geforce", 1.9), ("blackwell", 2.5),
        ("rubin", 2.4), ("hopper", 1.8), ("cuda", 1.8), ("radeon", 1.9), ("instinct", 2.0),
        ("mi300", 2.0), ("mi325", 2.0), ("mi350", 2.0), ("hbm", 2.2), ("dram", 1.6), ("nand", 1.4),
        ("semiconductor", 2.2), ("chip", 1.5), ("chips", 1.6), ("wafer", 1.8), ("tsmc", 2.3),
        ("asml", 2.3), ("euv", 2.2), ("foundry", 1.9), ("npu", 1.5), ("tpu", 1.9), ("asic", 1.7),
        ("nvidia", 2.2), ("amd", 1.9), ("intel", 1.6), ("broadcom", 1.9), ("micron", 1.9),
    ],
    "美股政策": [
        ("export control", 3.0), ("export curb", 3.0), ("export ban", 3.0), ("chip ban", 3.0),
        ("tariff", 2.7), ("tariffs", 2.7), ("sanction", 2.5), ("commerce department", 2.4),
        ("house passes", 2.6), ("senate", 2.0), ("congress", 2.0), ("bill", 1.2), ("legislation", 1.9),
        ("federal reserve", 2.9), ("fed ", 2.3), ("fomc", 2.8), ("interest rate", 2.5),
        ("rate cut", 2.6), ("rate hike", 2.6), ("inflation", 2.2), ("cpi", 2.4), ("ppi", 2.0),
        ("treasury", 1.9), ("yield", 1.7), ("antitrust", 2.3), ("doj", 2.2), ("ftc", 2.1),
        ("nasdaq", 2.2), ("s&p 500", 2.2), ("dow jones", 1.9), ("wall street", 1.6),
    ],
    "巨头财报": [
        ("earnings", 2.8), ("quarterly results", 2.7), ("revenue", 2.0), ("guidance", 2.5),
        ("forecast", 1.9), ("outlook", 1.8), ("sec form", 3.0), ("8-k", 2.8), ("10-q", 2.7),
        ("10-k", 2.7), ("acquisition", 2.4), ("acquire", 2.2), ("merger", 2.3), ("ipo", 2.4),
        ("buyback", 2.0), ("dividend", 1.6), ("downgrade", 2.2), ("upgrade", 2.0),
        ("price target", 2.1), ("capex", 2.4), ("layoff", 2.0), ("ceo", 1.4), ("beats", 1.9),
        ("misses", 2.0), ("stock drops", 2.2), ("shares surge", 2.2), ("shares jump", 2.1),
    ],
}

_HIGH_IMPACT_WORDS = re.compile(
    r"\b("
    r"export|ban|curb|tariff|sanction|federal reserve|fomc|rate cut|rate hike|cpi|"
    r"earnings|guidance|8-k|10-q|10-k|acquisition|acquire|merger|ipo|antitrust|doj|ftc|"
    r"blackwell|rubin|stargate|house passes|senate passes|billion|trillion|launch|unveil|releases|breaks"
    r")\b",
    re.IGNORECASE,
)

_POS_WORDS = re.compile(
    r"\b(surge|surges|soar|soars|jump|jumps|rally|rallies|beat|beats|record|launch|unveil|breakthrough|approve|approves|upgrade|boost|expands|deal|partnership|invest|investment)\b",
    re.I,
)
_NEG_WORDS = re.compile(
    r"\b(plunge|plunges|drop|drops|fall|falls|slump|slumps|ban|curb|restrict|restriction|tariff|sanction|lawsuit|sue|probe|investigation|antitrust|delay|delays|miss|misses|cut|cuts|layoff|downgrade|warning|recall)\b",
    re.I,
)


@dataclass
class ProcessedEvent:
    id: str
    date_bjt: str
    time_hhmm: str
    published_iso: str
    title_original: str
    display_title: str
    summary_original: str
    summary_cn: str
    category: str
    tickers: List[str]
    impact_level: str  # "high" | "medium" | "low"
    sentiment: str  # "利好" | "利空" | "中性" | "关注"
    impact_reason: str
    score: float
    primary_source: str
    primary_url: str
    related_sources: List[Dict[str, str]] = field(default_factory=list)
    scraped_excerpt: str = ""
    enriched_by_scrapling: bool = False
    llm_processed: bool = False
    from_cache: bool = False
    track: str = "news"  # "news" | "social"
    signal_type: str = ""  # "官方发布" | "高管表态" | "前瞻暗示" | ""
    author_handle: str = ""  # 如 "@sama", "@OpenAI"


def canonicalize_url(url: str) -> str:
    try:
        parts = urlsplit(url.strip())
        keep_q = [
            (k, v)
            for k, v in parse_qsl(parts.query)
            if not k.lower().startswith(("utm_", "guccounter", "guce_", "ref", "ncid", "ocid", "rss"))
        ]
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), urlencode(keep_q), ""))
    except Exception:
        return url.strip()


def _tokenize_title(title: str) -> Set[str]:
    words = re.findall(r"[a-z0-9]+", title.lower())
    return {w for w in words if len(w) > 2 and w not in _STOPWORDS}


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    return inter / len(a | b)


def extract_tickers(text: str, raw_tickers: List[str]) -> List[str]:
    found: List[str] = list(dict.fromkeys(raw_tickers))
    for ticker, pattern in _TICKER_RULES:
        if ticker not in found and pattern.search(text):
            found.append(ticker)
    return found[:6]


def score_and_categorize(item: RawItem) -> Tuple[float, str, List[str]]:
    combined = f" {item.title} {item.summary[:400]} "
    if _DROP_PATTERNS.search(item.title):
        return -1.0, item.default_category, []

    low = combined.lower()
    tickers = extract_tickers(f"{item.title} {item.summary[:300]}", item.raw_tickers)

    cat_scores: Dict[str, float] = {k: 0.0 for k in _CORE_TOPICS}
    for cat, pairs in _CORE_TOPICS.items():
        for kw, weight in pairs:
            if kw in low:
                cat_scores[cat] += weight

    best_cat = max(cat_scores, key=lambda c: cat_scores[c])
    best_cat_score = cat_scores[best_cat]
    if best_cat_score < 1.3:
        best_cat = item.default_category

    # 综合相关度与权威度得分
    total_score = best_cat_score + len(tickers) * 1.1
    if item.source_id in ("openai_news", "nvidia_blog", "fed_press", "sec_edgar"):
        total_score += 2.6
    if _HIGH_IMPACT_WORDS.search(item.title):
        total_score += 2.4

    # 对泛科技/泛财经源提高门槛，确保相关性
    if item.source_id in ("tomshardware", "arstechnica", "marketwatch", "cnbc_markets", "cnbc_tech"):
        if best_cat_score < 1.5 and not tickers and not _HIGH_IMPACT_WORDS.search(item.title):
            return 0.0, best_cat, tickers

    weighted_score = total_score * item.source_weight
    return round(weighted_score, 2), best_cat, tickers


def _infer_sentiment(title: str) -> str:
    pos = len(_POS_WORDS.findall(title))
    neg = len(_NEG_WORDS.findall(title))
    if neg > pos:
        return "利空"
    if pos > neg:
        return "利好"
    if _HIGH_IMPACT_WORDS.search(title):
        return "关注"
    return "中性"


def _infer_impact_level(score: float, title: str, source_id: str) -> str:
    if source_id in ("fed_press", "sec_edgar", "openai_news") or score >= 11.5:
        return "high"
    if _HIGH_IMPACT_WORDS.search(title) and score >= 7.5:
        return "high"
    if score >= 6.0:
        return "medium"
    return "low"


def _build_rule_reason(
    cat: str,
    tickers: List[str],
    sentiment: str,
    source_name: str,
    track: str = "news",
    signal_type: str = "",
    author_handle: str = "",
) -> str:
    ticker_str = " / ".join(tickers[:4]) if tickers else "美股科技板块"
    if track == "social":
        who = author_handle or source_name
        sig = signal_type or "高管表态"
        return f"AI 圈核心账号 {who} 发布「{sig}」动态，建议结合关联标的 {ticker_str} 留意市场情绪与产业信号（{sentiment}）。"
    if cat == "美股政策":
        return f"涉及宏观/监管政策动向，建议关注对 {ticker_str} 估值与风险偏好的影响（{sentiment}）。"
    if cat == "显卡芯片":
        return f"半导体/算力硬件链关键动态，直接关联 {ticker_str} 供需预期（{sentiment}）。"
    if cat == "巨头财报":
        return f"公司层重大公告或业绩预期变化，可能引发 {ticker_str} 股价波动（{sentiment}）。"
    return f"AI 与科技核心动态（来源：{source_name}），关联标的：{ticker_str}。"


def _score_social_item(item: RawItem) -> Tuple[float, str, List[str]]:
    combined = f" {item.title} {item.summary[:500]} "
    low = combined.lower()
    tickers = extract_tickers(combined, item.raw_tickers)

    cat_scores: Dict[str, float] = {k: 0.0 for k in _CORE_TOPICS}
    for cat, pairs in _CORE_TOPICS.items():
        for kw, weight in pairs:
            if kw in low:
                cat_scores[cat] += weight
    best_cat = max(cat_scores, key=lambda c: cat_scores[c])
    best_cat_score = cat_scores[best_cat]
    if best_cat_score < 1.5:
        best_cat = item.default_category or "AI圈"

    base = 3.5 + best_cat_score + len(tickers) * 0.9
    if item.signal_type == "官方发布":
        base += 2.2
    elif item.signal_type == "前瞻暗示":
        base += 1.0
    if _HIGH_IMPACT_WORDS.search(combined):
        base += 2.2
    return round(base * item.source_weight, 2), best_cat, tickers


def _cluster_and_build(
    scored: List[Tuple[RawItem, float, str, List[str]]],
    limit: int,
    track: str,
) -> List[ProcessedEvent]:
    clusters: List[Dict] = []
    url_to_cluster: Dict[str, int] = {}

    for item, sc, cat, tickers in sorted(scored, key=lambda x: x[0].published_bjt):
        canon = canonicalize_url(item.url)
        tokens = _tokenize_title(item.title)

        matched_idx = url_to_cluster.get(canon)
        if matched_idx is None:
            for idx, cl in enumerate(clusters):
                if _jaccard(tokens, cl["tokens"]) >= 0.55:
                    matched_idx = idx
                    break

        src_ref = {"source": item.source_name, "url": item.url, "time_hhmm": item.time_hhmm}
        if matched_idx is not None:
            cl = clusters[matched_idx]
            if src_ref["url"] not in {s["url"] for s in cl["sources"]}:
                cl["sources"].append(src_ref)
            if sc > cl["score"]:
                cl["score"] = sc
                cl["primary_item"] = item if cl["earliest"].source_id != "sec_edgar" else cl["earliest"]
                cl["category"] = cat
            for t in tickers:
                if t not in cl["tickers"] and len(cl["tickers"]) < 6:
                    cl["tickers"].append(t)
            cl["tokens"] |= tokens
        else:
            idx = len(clusters)
            url_to_cluster[canon] = idx
            clusters.append(
                {
                    "earliest": item,
                    "primary_item": item,
                    "score": sc,
                    "category": cat,
                    "tickers": list(tickers),
                    "tokens": set(tokens),
                    "sources": [src_ref],
                }
            )

    clusters.sort(key=lambda c: (c["score"], len(c["sources"])), reverse=True)
    selected = clusters[:limit]
    selected.sort(key=lambda c: c["earliest"].published_bjt)

    events: List[ProcessedEvent] = []
    for cl in selected:
        earliest: RawItem = cl["earliest"]
        primary: RawItem = cl["primary_item"]
        sentiment = _infer_sentiment(primary.title)
        if track == "social":
            # 规则模式下对社媒信号保持克制，仅当官方重磅发布且高分才初判 high，主要交由大模型审定
            is_official_major = (
                primary.signal_type == "官方发布"
                and cl["score"] >= 14.0
                and bool(_HIGH_IMPACT_WORDS.search(f"{primary.title} {primary.summary[:300]}"))
            )
            impact_level = "high" if is_official_major else ("medium" if cl["score"] >= 8.0 else "low")
        else:
            impact_level = _infer_impact_level(cl["score"], primary.title, earliest.source_id)

        summary_text = primary.summary or earliest.summary or primary.title
        summary_cn = summary_text if _contains_cjk(summary_text) else summary_text[:280]
        sig_type = primary.signal_type if track == "social" else ""
        handle = primary.author_handle if track == "social" else ""
        events.append(
            ProcessedEvent(
                id=earliest.id,
                date_bjt=earliest.date_bjt,
                time_hhmm=earliest.time_hhmm,
                published_iso=earliest.published_iso,
                title_original=primary.title,
                display_title=primary.title,
                summary_original=summary_text,
                summary_cn=summary_cn,
                category=cl["category"],
                tickers=cl["tickers"],
                impact_level=impact_level,
                sentiment=sentiment,
                impact_reason=_build_rule_reason(
                    cl["category"],
                    cl["tickers"],
                    sentiment,
                    primary.source_name,
                    track=track,
                    signal_type=sig_type,
                    author_handle=handle,
                ),
                score=round(cl["score"] + (len(cl["sources"]) - 1) * 1.2, 2),
                primary_source=primary.source_name,
                primary_url=primary.url,
                related_sources=cl["sources"],
                track=track,
                signal_type=sig_type,
                author_handle=handle,
            )
        )
    return events


def process_items(
    raw_items: List[RawItem],
    max_events: int = 45,
    max_social_events: int = 30,
) -> List[ProcessedEvent]:
    """双轨分治去重：正式新闻线（最多 max_events）与大佬信号线（最多 max_social_events）独立配额，互不挤占。"""
    news_scored: List[Tuple[RawItem, float, str, List[str]]] = []
    social_scored: List[Tuple[RawItem, float, str, List[str]]] = []

    for item in raw_items:
        if item.track == "social":
            sc, cat, tickers = _score_social_item(item)
            if sc > 0.5:
                social_scored.append((item, sc, cat, tickers))
        else:
            sc, cat, tickers = score_and_categorize(item)
            if sc > 0.5:
                news_scored.append((item, sc, cat, tickers))

    news_events = _cluster_and_build(news_scored, limit=max_events, track="news")
    social_events = _cluster_and_build(social_scored, limit=max_social_events, track="social")
    combined = news_events + social_events
    combined.sort(key=lambda e: e.published_iso)
    return combined


def _contains_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)
