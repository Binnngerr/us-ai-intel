from __future__ import annotations

import hashlib
import html
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Dict, List, Optional, Tuple

import feedparser
import httpx

from .config import BJT, DEFAULT_USER_AGENT, detect_proxy
from .sources import SEC_TICKERS, SOURCES, SourceDef
from .x_collector import collect_x_signals

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_META_AI_TECH_RE = re.compile(
    r"\b(ai|artificial intelligence|llama|meta ai|gpu|chip|datacenter|data center|compute|"
    r"open[- ]?source|model|research|ray-ban|smart glasses|quest|reality labs|vr|ar|"
    r"zuckerberg|earnings|revenue|capex|antitrust|ftc|eu|regulation|policy|superintelligence|avocado)\b",
    re.IGNORECASE,
)

_LAST_X_META: Dict[str, object] = {}


def get_last_x_meta() -> Dict[str, object]:
    return dict(_LAST_X_META)

_HN_KEYWORDS = re.compile(
    r"\b("
    r"ai|llm|gpt|claude|gemini|openai|anthropic|deepmind|deepseek|llama|mistral|qwen|xai|grok|"
    r"gpu|rtx|blackwell|rubin|cuda|nvidia|nvda|amd|radeon|instinct|intel|tsmc|tsm|asml|broadcom|avgo|"
    r"chip|chips|semiconductor|wafer|hbm|dram|npu|tpu|asic|cuda|rocm|arm|"
    r"stock|stocks|nasdaq|s&p|fed|fomc|tariff|export|sanction|antitrust|doj|sec|earnings|ipo|"
    r"microsoft|google|alphabet|meta|apple|amazon|tesla|oracle|palantir|supermicro|smci|"
    r"datacenter|data center|inference|training|transformer|agent|model|benchmark|spacex|starship"
    r")\b",
    re.IGNORECASE,
)


@dataclass
class RawItem:
    id: str
    source_id: str
    source_name: str
    title: str
    url: str
    summary: str
    published_bjt: datetime
    published_iso: str
    time_hhmm: str
    date_bjt: str
    default_category: str
    raw_tickers: List[str] = field(default_factory=list)
    source_weight: float = 1.0
    track: str = "news"  # "news" | "social"
    signal_type: str = ""  # "官方发布" | "高管表态" | "前瞻暗示" | ""
    author_handle: str = ""  # 如 "@sama", "@OpenAI"


@dataclass
class SourceStatus:
    source_id: str
    source_name: str
    kind: str
    ok: bool
    fetched_count: int
    in_window_count: int
    error: str = ""


def clean_html_text(text: str, max_len: int = 800) -> str:
    if not text:
        return ""
    unescaped = html.unescape(text)
    stripped = _TAG_RE.sub(" ", unescaped)
    normalized = _WS_RE.sub(" ", stripped).strip()
    return normalized[:max_len]


def make_item_id(source_id: str, url: str, title: str) -> str:
    digest = hashlib.sha1(f"{source_id}|{url}|{title}".encode("utf-8")).hexdigest()
    return digest[:16]


def _parse_entry_dt(entry) -> Optional[datetime]:
    for attr in ("published_parsed", "updated_parsed", "created_parsed"):
        tp = getattr(entry, attr, None)
        if tp:
            try:
                dt_utc = datetime(tp.tm_year, tp.tm_mon, tp.tm_mday, tp.tm_hour, tp.tm_min, tp.tm_sec, tzinfo=timezone.utc)
                return dt_utc.astimezone(BJT)
            except Exception:
                pass
    for key in ("published", "updated", "pubDate", "created"):
        val = entry.get(key) if isinstance(entry, dict) else getattr(entry, key, None)
        if val:
            try:
                dt = parsedate_to_datetime(str(val))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(BJT)
            except Exception:
                try:
                    dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    return dt.astimezone(BJT)
                except Exception:
                    pass
    return None


def _in_window(dt_bjt: datetime, start_bjt: datetime, end_bjt: datetime) -> bool:
    return start_bjt <= dt_bjt <= end_bjt


def _make_raw_item(
    src: SourceDef,
    title: str,
    url: str,
    summary: str,
    dt_bjt: datetime,
    raw_tickers: Optional[List[str]] = None,
    source_name_override: Optional[str] = None,
    track_override: Optional[str] = None,
    signal_type: str = "",
    author_handle: str = "",
) -> RawItem:
    return RawItem(
        id=make_item_id(src.id, url, title),
        source_id=src.id,
        source_name=(source_name_override or src.name).strip(),
        title=title.strip(),
        url=url.strip(),
        summary=summary.strip(),
        published_bjt=dt_bjt,
        published_iso=dt_bjt.isoformat(),
        time_hhmm=dt_bjt.strftime("%H:%M"),
        date_bjt=dt_bjt.strftime("%Y-%m-%d"),
        default_category=src.default_category,
        raw_tickers=list(raw_tickers or []),
        source_weight=src.priority_weight,
        track=track_override or src.track,
        signal_type=signal_type or src.extra.get("signal_type", ""),
        author_handle=author_handle or src.extra.get("author_handle", ""),
    )


def _fetch_rss(
    client: httpx.Client,
    src: SourceDef,
    start_bjt: datetime,
    end_bjt: datetime,
) -> Tuple[List[RawItem], SourceStatus]:
    try:
        resp = client.get(src.url)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.text)
        entries = parsed.entries or []
        items: List[RawItem] = []
        default_tks = [
            t.strip().upper()
            for t in (src.extra.get("default_tickers") or "").split(",")
            if t.strip()
        ]
        filter_ai_tech = src.extra.get("filter_ai_tech") == "1"
        for entry in entries[:80]:
            title = clean_html_text(str(entry.get("title", "")), max_len=240)
            link = str(entry.get("link", "")).strip()
            if not title or not link:
                continue
            dt_bjt = _parse_entry_dt(entry)
            if dt_bjt is None:
                continue
            if not _in_window(dt_bjt, start_bjt, end_bjt):
                continue
            raw_sum = entry.get("summary") or entry.get("description") or ""
            if not raw_sum and entry.get("content"):
                content_list = entry.get("content")
                if isinstance(content_list, list) and content_list:
                    raw_sum = content_list[0].get("value", "")
            summary = clean_html_text(str(raw_sum), max_len=900)
            if filter_ai_tech and not _META_AI_TECH_RE.search(f"{title} {summary[:400]}"):
                continue
            items.append(
                _make_raw_item(
                    src,
                    title,
                    link,
                    summary,
                    dt_bjt,
                    raw_tickers=default_tks,
                )
            )
        return items, SourceStatus(
            source_id=src.id,
            source_name=src.name,
            kind=src.kind,
            ok=True,
            fetched_count=len(entries),
            in_window_count=len(items),
        )
    except Exception as exc:
        return [], SourceStatus(
            source_id=src.id,
            source_name=src.name,
            kind=src.kind,
            ok=False,
            fetched_count=0,
            in_window_count=0,
            error=str(exc)[:180],
        )


def _fetch_x_signals(
    src: SourceDef,
    start_bjt: datetime,
    end_bjt: datetime,
    proxy: Optional[str],
    force_x: bool = False,
) -> Tuple[List[RawItem], SourceStatus]:
    global _LAST_X_META
    try:
        records, meta = collect_x_signals(start_bjt, end_bjt, proxy=proxy, force=force_x)
        _LAST_X_META = meta
        items: List[RawItem] = []
        for rec in records:
            items.append(
                _make_raw_item(
                    src=src,
                    title=str(rec["title"]),
                    url=str(rec["url"]),
                    summary=str(rec["summary"]),
                    dt_bjt=rec["dt_bjt"],
                    raw_tickers=list(rec.get("tickers") or []),
                    source_name_override=str(rec.get("source_name") or src.name),
                    track_override="social",
                    signal_type=str(rec.get("signal_type") or "高管表态"),
                    author_handle=str(rec.get("handle") or ""),
                )
            )
        err_note = ""
        if meta.get("fallback_reason"):
            err_note = f"主通道回退：{meta['fallback_reason']}"
        elif not meta.get("ok"):
            err_note = str(meta.get("detail") or "公共镜像暂不可用，已由官方博客兜底")
        # 兜底机制保证不报错中断：即便公共镜像全部暂时限流，仍优雅降级
        return items, SourceStatus(
            source_id=src.id,
            source_name=src.name,
            kind=src.kind,
            ok=bool(meta.get("ok")),
            fetched_count=int(meta.get("raw_total") or 0),
            in_window_count=len(items),
            error=err_note[:180],
        )
    except Exception as exc:
        _LAST_X_META = {"ok": False, "channel": "error", "detail": str(exc)[:180]}
        return [], SourceStatus(
            source_id=src.id,
            source_name=src.name,
            kind=src.kind,
            ok=False,
            fetched_count=0,
            in_window_count=0,
            error=str(exc)[:180],
        )


def _fetch_hackernews(
    client: httpx.Client,
    src: SourceDef,
    start_bjt: datetime,
    end_bjt: datetime,
) -> Tuple[List[RawItem], SourceStatus]:
    try:
        resp = client.get(src.url)
        resp.raise_for_status()
        ids = resp.json()[:40]
        items: List[RawItem] = []
        fetched = 0

        def _get_item(item_id: int):
            r = client.get(f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json")
            if r.status_code != 200:
                return None
            return r.json()

        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = [pool.submit(_get_item, iid) for iid in ids]
            for fut in as_completed(futs):
                data = fut.result()
                if not data or data.get("type") != "story":
                    continue
                fetched += 1
                title = clean_html_text(str(data.get("title", "")), max_len=240)
                if not title or not _HN_KEYWORDS.search(title):
                    continue
                ts = data.get("time")
                if not ts:
                    continue
                dt_bjt = datetime.fromtimestamp(int(ts), tz=timezone.utc).astimezone(BJT)
                if not _in_window(dt_bjt, start_bjt, end_bjt):
                    continue
                score = int(data.get("score") or 0)
                comments = int(data.get("descendants") or 0)
                url = str(data.get("url") or f"https://news.ycombinator.com/item?id={data.get('id')}").strip()
                summary = f"Hacker News 热门讨论（热度 {score} / 评论 {comments}）。"
                items.append(_make_raw_item(src, title, url, summary, dt_bjt))
        return items, SourceStatus(
            source_id=src.id,
            source_name=src.name,
            kind=src.kind,
            ok=True,
            fetched_count=fetched,
            in_window_count=len(items),
        )
    except Exception as exc:
        return [], SourceStatus(
            source_id=src.id,
            source_name=src.name,
            kind=src.kind,
            ok=False,
            fetched_count=0,
            in_window_count=0,
            error=str(exc)[:180],
        )


def _fetch_sec_edgar(
    client: httpx.Client,
    src: SourceDef,
    start_bjt: datetime,
    end_bjt: datetime,
) -> Tuple[List[RawItem], SourceStatus]:
    target_forms = {"8-K", "10-Q", "10-K", "8-K/A"}
    items: List[RawItem] = []
    fetched = 0
    errors: List[str] = []
    for entry in SEC_TICKERS:
        ticker = entry["ticker"]
        company = entry["name"]
        cik = entry["cik"]
        try:
            resp = client.get(src.url.format(cik=cik))
            resp.raise_for_status()
            payload = resp.json()
            recent = (payload.get("filings") or {}).get("recent") or {}
            forms = recent.get("form") or []
            acceptance_times = recent.get("acceptanceDateTime") or []
            filing_dates = recent.get("filingDate") or []
            accessions = recent.get("accessionNumber") or []
            primary_docs = recent.get("primaryDocument") or []
            descs = recent.get("primaryDocDescription") or []
            limit = min(len(forms), 15)
            fetched += limit
            for i in range(limit):
                form = str(forms[i] or "").strip()
                if form not in target_forms:
                    continue
                acc_ts = str(acceptance_times[i] if i < len(acceptance_times) else "").strip()
                dt_bjt: Optional[datetime] = None
                if acc_ts:
                    try:
                        dt_utc = datetime.fromisoformat(acc_ts.replace("Z", "+00:00"))
                        if dt_utc.tzinfo is None:
                            dt_utc = dt_utc.replace(tzinfo=timezone.utc)
                        dt_bjt = dt_utc.astimezone(BJT)
                    except Exception:
                        dt_bjt = None
                if dt_bjt is None and i < len(filing_dates) and filing_dates[i]:
                    try:
                        dt_bjt = datetime.strptime(filing_dates[i], "%Y-%m-%d").replace(hour=22, minute=0, tzinfo=BJT)
                    except Exception:
                        dt_bjt = None
                if dt_bjt is None or not _in_window(dt_bjt, start_bjt, end_bjt):
                    continue
                acc_raw = str(accessions[i] if i < len(accessions) else "").replace("-", "")
                doc = str(primary_docs[i] if i < len(primary_docs) else "").strip()
                cik_int = str(int(cik))
                url = (
                    f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_raw}/{doc}"
                    if acc_raw and doc
                    else f"https://www.sec.gov/edgar/browse/?CIK={cik}"
                )
                doc_desc = str(descs[i] if i < len(descs) else "").strip()
                title = f"{company} ({ticker}) filed SEC Form {form}" + (f": {doc_desc}" if doc_desc else "")
                summary = f"SEC 官方公告：美股巨头 {company} ({ticker}) 提交 {form} 重大披露文件（接受时间 {dt_bjt.strftime('%Y-%m-%d %H:%M')} 北京时间）。"
                items.append(_make_raw_item(src, title, url, summary, dt_bjt, raw_tickers=[ticker]))
        except Exception as exc:
            errors.append(f"{ticker}: {str(exc)[:80]}")
    ok = len(errors) < len(SEC_TICKERS)
    return items, SourceStatus(
        source_id=src.id,
        source_name=src.name,
        kind=src.kind,
        ok=ok,
        fetched_count=fetched,
        in_window_count=len(items),
        error="; ".join(errors[:2]),
    )


def compute_window(hours: int = 24, target_date: Optional[str] = None) -> Tuple[datetime, datetime, str]:
    now_bjt = datetime.now(BJT)
    if target_date:
        day = datetime.strptime(target_date, "%Y-%m-%d").replace(tzinfo=BJT)
        start_bjt = day.replace(hour=0, minute=0, second=0, microsecond=0)
        end_bjt = day.replace(hour=23, minute=59, second=59, microsecond=999999)
        return start_bjt, end_bjt, target_date
    end_bjt = now_bjt + timedelta(minutes=5)
    start_bjt = now_bjt - timedelta(hours=max(1, hours))
    return start_bjt, end_bjt, now_bjt.strftime("%Y-%m-%d")


def collect_all(
    hours: int = 24,
    target_date: Optional[str] = None,
    force_x: bool = False,
) -> Tuple[List[RawItem], List[SourceStatus], Tuple[datetime, datetime, str]]:
    start_bjt, end_bjt, label_date = compute_window(hours=hours, target_date=target_date)
    proxy = detect_proxy()
    headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "application/rss+xml, application/atom+xml, application/xml, application/json, text/xml;q=0.9, */*;q=0.8",
    }

    all_items: List[RawItem] = []
    statuses: List[SourceStatus] = []

    def _run_source(src: SourceDef) -> Tuple[List[RawItem], SourceStatus]:
        if src.kind == "x_signals":
            return _fetch_x_signals(src, start_bjt, end_bjt, proxy=proxy, force_x=force_x)
        with httpx.Client(
            proxy=proxy,
            timeout=14.0,
            follow_redirects=True,
            headers=headers,
        ) as client:
            if src.kind == "rss":
                return _fetch_rss(client, src, start_bjt, end_bjt)
            if src.kind == "hackernews":
                return _fetch_hackernews(client, src, start_bjt, end_bjt)
            if src.kind == "sec_edgar":
                return _fetch_sec_edgar(client, src, start_bjt, end_bjt)
            return [], SourceStatus(src.id, src.name, src.kind, False, 0, 0, f"未知类型: {src.kind}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        future_map = {pool.submit(_run_source, src): src for src in SOURCES}
        for fut in as_completed(future_map):
            src_items, src_status = fut.result()
            all_items.extend(src_items)
            statuses.append(src_status)

    order = {src.id: idx for idx, src in enumerate(SOURCES)}
    statuses.sort(key=lambda s: order.get(s.source_id, 999))
    all_items.sort(key=lambda it: it.published_bjt)
    return all_items, statuses, (start_bjt, end_bjt, label_date)
