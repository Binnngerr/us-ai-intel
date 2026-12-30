#!/usr/bin/env python3
"""
Google Antigravity Gemini Quota Reset Monitor (Feishu Webhook Edition)

Scrapes https://resetgemini.com/antigravity-quota/ using only the Python standard library,
tracks the latest full quota reset & historical intervals, deduplicates notifications via
local state.json, and sends either an immediate reset alert or a once-daily summary brief
to a Feishu (Lark) custom group bot.
"""

from __future__ import annotations

import argparse
import base64
import dataclasses
import datetime as dt
import hashlib
import hmac
import html as html_lib
import json
import logging
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TARGET_URL = "https://resetgemini.com/antigravity-quota/"
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_ENV_PATH = BASE_DIR / ".env"
DEFAULT_STATE_PATH = BASE_DIR / "state.json"
DEFAULT_LOG_PATH = BASE_DIR / "monitor.log"

UTC = dt.timezone.utc
BEIJING_TZ = dt.timezone(dt.timedelta(hours=8), name="CST")

DISCLAIMER_TEXT = (
    "官方不定期公告，无固定重置周期，以上间隔与概率区间仅基于历史统计粗略估算，仅供参考。"
)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/132.0.0.0 Safari/537.36"
)


class MonitorError(Exception):
    """Base error for quota monitor."""


class FetchError(MonitorError):
    """Raised when the target page cannot be fetched."""


class ParseError(MonitorError):
    """Raised when required fields cannot be reliably parsed from the page."""


class FeishuError(MonitorError):
    """Raised when sending a Feishu webhook message fails."""


@dataclasses.dataclass
class HistoryEntry:
    event_type: str
    scope: str
    timestamp_utc: dt.datetime
    author: str
    source_url: str
    summary: str
    details_url: str

    @property
    def is_full_reset(self) -> bool:
        return "full reset" in self.event_type.lower()


@dataclasses.dataclass
class QuotaTrackerData:
    latest_reset_utc: dt.datetime
    reset_label: str
    announcement_author: str
    announcement_text: str
    announcement_url: str
    sources_checked_utc: Optional[dt.datetime]
    resets_tracked: Optional[int]
    average_gap_days: float
    average_gap_source: str  # "page_stats" or "computed_history"
    longest_wait_days: Optional[float]
    pace: Optional[str]
    history: List[HistoryEntry]


@dataclasses.dataclass
class ProbabilityEstimate:
    days_since_reset: float
    average_gap_days: float
    ratio: float
    point_pct: int
    range_label: str
    window_label: str


def setup_logging(log_path: Path, verbose: bool = False) -> logging.Logger:
    logger = logging.getLogger("antigravity_quota_monitor")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.handlers.clear()

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_path, encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError as exc:
        print(f"[WARN] Unable to open log file {log_path}: {exc}", file=sys.stderr)

    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    return logger


def load_dotenv(env_path: Path) -> None:
    """Load key=value pairs from a .env file without overriding existing OS env vars."""
    if not env_path.is_file():
        return
    try:
        content = env_path.read_text(encoding="utf-8")
    except OSError:
        return

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].strip()
        os.environ.setdefault(key, value)


def parse_iso_utc(ts_str: str) -> dt.datetime:
    """Parse an ISO-8601 UTC timestamp string (e.g., 2026-12-28T21:11:06Z) into aware UTC datetime."""
    cleaned = ts_str.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(cleaned)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def format_iso_utc(dt_obj: dt.datetime) -> str:
    return dt_obj.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def format_utc_human(dt_obj: dt.datetime) -> str:
    return dt_obj.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def format_beijing_human(dt_obj: dt.datetime) -> str:
    return dt_obj.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S 北京时间 (UTC+8)")


def format_elapsed(delta_seconds: float) -> str:
    total_secs = max(0, int(delta_seconds))
    days = total_secs // 86400
    hours = (total_secs % 86400) // 3600
    minutes = (total_secs % 3600) // 60
    if days > 0:
        return f"{days} 天 {hours} 小时 {minutes} 分钟"
    if hours > 0:
        return f"{hours} 小时 {minutes} 分钟"
    return f"{minutes} 分钟"


def strip_html_tags(fragment: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.IGNORECASE)
    text = re.sub(r"</(?:div|p|li|tr|h[1-6]|dt|dd)>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = html_lib.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def fetch_page(
    url: str = TARGET_URL,
    timeout: int = 20,
    retries: int = 2,
    proxy_url: Optional[str] = None,
) -> str:
    handlers: List[Any] = []
    if proxy_url:
        handlers.append(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    opener = urllib.request.build_opener(*handlers)

    last_err: Optional[Exception] = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
                "Cache-Control": "no-cache",
            },
        )
        try:
            with opener.open(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                if status != 200:
                    raise FetchError(f"HTTP 状态异常: {status}")
                raw = resp.read()
                if not raw:
                    raise FetchError("目标页面返回空内容")
                return raw.decode("utf-8", errors="replace")
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, FetchError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))

    raise FetchError(f"抓取 {url} 失败（已重试 {retries} 次）: {last_err}")


def _extract_first_float(text: str) -> Optional[float]:
    m = re.search(r"(\d+(?:\.\d+)?)", text)
    return float(m.group(1)) if m else None


def _extract_first_int(text: str) -> Optional[int]:
    m = re.search(r"(\d+)", text)
    return int(m.group(1)) if m else None


def _extract_section_by_marker(page_html: str, start_pattern: str) -> Optional[str]:
    m = re.search(start_pattern, page_html, flags=re.IGNORECASE | re.DOTALL)
    if not m:
        return None
    start = m.start()
    end = page_html.find("</section>", m.end())
    if end == -1:
        return None
    return page_html[start : end + len("</section>")]


def parse_tracker_page(page_html: str) -> QuotaTrackerData:
    """Parse resetgemini.com/antigravity-quota/ HTML into structured QuotaTrackerData."""
    if not page_html or "<html" not in page_html.lower():
        raise ParseError("页面内容不是有效的 HTML 文档")

    tracker_section = _extract_section_by_marker(
        page_html, r"<section\b[^>]*\bdata-reset-tracker\b[^>]*>"
    )
    if not tracker_section:
        raise ParseError("未找到核心追踪区块 (data-reset-tracker)，页面结构可能已变更")

    # 1. Latest reset timestamp
    latest_ts_match = re.search(
        r'\bdata-last-ts\s*=\s*["\']([^"\']+)["\']', tracker_section, flags=re.IGNORECASE
    )
    if not latest_ts_match:
        latest_ts_match = re.search(
            r'<time\b[^>]*\bdatetime\s*=\s*["\']([^"\']+)["\']',
            tracker_section,
            flags=re.IGNORECASE,
        )
    if not latest_ts_match:
        raise ParseError("未能在追踪区块中提取最新全量重置时间戳")

    try:
        latest_reset_utc = parse_iso_utc(latest_ts_match.group(1))
    except ValueError as exc:
        raise ParseError(f"最新重置时间戳格式无法解析: {latest_ts_match.group(1)!r}") from exc

    # 2. Reset type label (e.g. "Full reset · All plans"; may contain a nested pulse dot <span>)
    label_match = re.search(
        r'<span\b[^>]*class="[^"]*\bchip\b[^"]*"[^>]*>((?:<span\b[^>]*>.*?</span>|.)*?)</span>',
        tracker_section,
        flags=re.IGNORECASE | re.DOTALL,
    )
    reset_label = strip_html_tags(label_match.group(1)) if label_match else ""
    if not reset_label:
        reset_label = "Full reset"

    # 3. Official announcement quote (blockquote)
    announcement_author = ""
    announcement_text = ""
    announcement_url = ""
    bq_match = re.search(
        r"<blockquote\b([^>]*)>(.*?)</blockquote>",
        tracker_section,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if bq_match:
        bq_attrs, bq_body = bq_match.group(1), bq_match.group(2)
        cite_match = re.search(r'\bcite\s*=\s*["\']([^"\']+)["\']', bq_attrs, flags=re.IGNORECASE)
        if cite_match:
            announcement_url = html_lib.unescape(cite_match.group(1).strip())
        author_match = re.search(r"(@[A-Za-z0-9_]+)", strip_html_tags(bq_body))
        if author_match:
            announcement_author = author_match.group(1)
        p_match = re.search(r"<p\b[^>]*>(.*?)</p>", bq_body, flags=re.IGNORECASE | re.DOTALL)
        if p_match:
            announcement_text = strip_html_tags(p_match.group(1))

    # 4. Sources checked timestamp
    sources_checked_utc: Optional[dt.datetime] = None
    checked_match = re.search(
        r'<time\b[^>]*\bdatetime\s*=\s*["\']([^"\']+)["\'][^>]*data-sources-checked',
        tracker_section,
        flags=re.IGNORECASE,
    )
    if not checked_match:
        checked_match = re.search(
            r'<time\b[^>]*data-sources-checked[^>]*\bdatetime\s*=\s*["\']([^"\']+)["\']',
            tracker_section,
            flags=re.IGNORECASE,
        )
    if checked_match:
        try:
            sources_checked_utc = parse_iso_utc(checked_match.group(1))
        except ValueError:
            sources_checked_utc = None

    # 5. Summary stats (<dl> dt/dd pairs)
    stats: Dict[str, str] = {}
    for dt_dd in re.finditer(
        r"<dt\b[^>]*>(.*?)</dt>\s*<dd\b[^>]*>(.*?)</dd>",
        tracker_section,
        flags=re.IGNORECASE | re.DOTALL,
    ):
        key = strip_html_tags(dt_dd.group(1)).lower()
        val = strip_html_tags(dt_dd.group(2))
        stats[key] = val

    resets_tracked = _extract_first_int(stats["resets tracked"]) if "resets tracked" in stats else None
    average_gap_days = _extract_first_float(stats["average gap"]) if "average gap" in stats else None
    longest_wait_days = _extract_first_float(stats["longest wait"]) if "longest wait" in stats else None
    pace = stats.get("pace")

    # 6. History list (<section aria-labelledby="ag-changelog-heading"> -> <ol><li>)
    history: List[HistoryEntry] = []
    changelog_section = _extract_section_by_marker(
        page_html, r'<section\b[^>]*aria-labelledby\s*=\s*["\']ag-changelog-heading["\'][^>]*>'
    )
    if changelog_section:
        for li_match in re.finditer(
            r"<li\b[^>]*>(.*?)</li>", changelog_section, flags=re.IGNORECASE | re.DOTALL
        ):
            li_html = li_match.group(1)
            time_match = re.search(
                r'<time\b[^>]*\bdatetime\s*=\s*["\']([^"\']+)["\']',
                li_html,
                flags=re.IGNORECASE,
            )
            if not time_match:
                continue
            try:
                entry_ts = parse_iso_utc(time_match.group(1))
            except ValueError:
                continue

            chips = [
                strip_html_tags(c)
                for c in re.findall(
                    r'<span\b[^>]*class="[^"]*\bchip\b[^"]*"[^>]*>(.*?)</span>',
                    li_html,
                    flags=re.IGNORECASE | re.DOTALL,
                )
            ]
            event_type = chips[0] if len(chips) >= 1 else "Update"
            scope = chips[1] if len(chips) >= 2 else ""

            source_url = ""
            author = ""
            details_url = ""
            for a_match in re.finditer(
                r'<a\b[^>]*href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                li_html,
                flags=re.IGNORECASE | re.DOTALL,
            ):
                href = html_lib.unescape(a_match.group(1).strip())
                a_text = strip_html_tags(a_match.group(2))
                if href.startswith("/resets/"):
                    details_url = f"https://resetgemini.com{href}"
                elif href.startswith("http") and not source_url:
                    source_url = href
                    author = a_text.replace("↗", "").strip()

            p_match = re.search(r"<p\b[^>]*>(.*?)</p>", li_html, flags=re.IGNORECASE | re.DOTALL)
            summary = strip_html_tags(p_match.group(1)) if p_match else ""

            history.append(
                HistoryEntry(
                    event_type=event_type,
                    scope=scope,
                    timestamp_utc=entry_ts,
                    author=author,
                    source_url=source_url,
                    summary=summary,
                    details_url=details_url,
                )
            )

    history.sort(key=lambda item: item.timestamp_utc, reverse=True)

    # Fallback: if page stats omitted Average gap, compute from parsed Full reset history
    average_gap_source = "page_stats"
    if average_gap_days is None or average_gap_days <= 0:
        full_resets = [h for h in history if h.is_full_reset]
        if len(full_resets) >= 2:
            gaps = [
                (full_resets[i].timestamp_utc - full_resets[i + 1].timestamp_utc).total_seconds()
                / 86400.0
                for i in range(len(full_resets) - 1)
            ]
            valid_gaps = [g for g in gaps if g > 0]
            if valid_gaps:
                average_gap_days = round(sum(valid_gaps) / len(valid_gaps), 1)
                average_gap_source = "computed_history"

    if average_gap_days is None or average_gap_days <= 0:
        raise ParseError("未能解析历史平均间隔天数 (Average gap)，页面结构可能已变更")

    return QuotaTrackerData(
        latest_reset_utc=latest_reset_utc,
        reset_label=reset_label,
        announcement_author=announcement_author,
        announcement_text=announcement_text,
        announcement_url=announcement_url,
        sources_checked_utc=sources_checked_utc,
        resets_tracked=resets_tracked,
        average_gap_days=average_gap_days,
        average_gap_source=average_gap_source,
        longest_wait_days=longest_wait_days,
        pace=pace,
        history=history,
    )


def analyze_weekly_refresh_impact(announcement_text: str) -> str:
    """Infer whether the official reset announcement affects the user's weekly refresh timer."""
    text = (announcement_text or "").lower()
    if not text:
        return "未抓取到官方公告正文，请以页面公告及 `/usage` 面板为准。"

    no_change_patterns = [
        r"without\s+changing\s+(?:your\s+)?weekly\s+refresh",
        r"weekly\s+refresh\s+time\s+is\s+unchanged",
        r"weekly\s+refresh\s+(?:timer|schedule|time)\s+(?:remains|stays)\s+unchanged",
        r"does\s+not\s+(?:change|affect|shift|reset)\s+(?:your\s+)?weekly\s+refresh",
        r"won'?t\s+(?:change|affect|shift)\s+(?:your\s+)?weekly\s+refresh",
        r"keep(?:s|ing)?\s+(?:your\s+)?weekly\s+refresh",
    ]
    for pat in no_change_patterns:
        if re.search(pat, text):
            return "不影响原有周刷新时间（官方公告明确说明保持原周刷新时间不变，本次重置仅补充可用额度）。"

    change_patterns = [
        r"(?:shifts?|resets?|restarts?|changes?)\s+(?:your\s+)?weekly\s+refresh",
        r"new\s+7[- ]day\s+(?:cycle|window|timer)",
    ]
    for pat in change_patterns:
        if re.search(pat, text):
            return "可能顺延/变更周刷新时间（公告提及周刷新计时变动，请核对官方原文与 `/usage` 面板）。"

    return "官方公告未明确提及周刷新计时是否变动（参考近期机制通常不影响原周刷新时间，建议以 `/usage` 面板为准）。"


def estimate_reset_probability(
    days_since_reset: float,
    average_gap_days: float,
) -> ProbabilityEstimate:
    """
    Compute a rough, heuristic reference probability & window hint based on:
      ratio = days_since_reset / average_gap_days

    Note: Google announces resets irregularly (no fixed schedule). This heuristic is
    strictly an informal statistical hint, capped to [5%, 90%].
    """
    safe_days = max(0.0, days_since_reset)
    safe_avg = max(0.1, average_gap_days)
    ratio = safe_days / safe_avg

    # Smooth memoryless-style reference score capped to [5%, 90%]
    raw_pct = int(round((1.0 - math.exp(-0.95 * ratio)) * 100))
    point_pct = max(5, min(90, raw_pct))

    if ratio < 0.35:
        range_label = "5% ~ 15%"
        window_label = "刚重置不久（低概率冷却期）"
    elif ratio < 0.70:
        range_label = "15% ~ 35%"
        window_label = "常规间隔中段（低至中等参考概率）"
    elif ratio < 1.00:
        range_label = "35% ~ 55%"
        window_label = "临近历史平均间隔（常规关注窗口）"
    elif ratio < 1.35:
        range_label = "55% ~ 75%"
        window_label = "已达/超过历史平均间隔（重点关注窗口）"
    elif ratio < 1.80:
        range_label = "75% ~ 85%"
        window_label = "明显超出历史平均间隔（高关注窗口）"
    else:
        range_label = "85% ~ 90%"
        window_label = "远超历史平均间隔（长等待区间，仍取决于官方不定期公告）"

    return ProbabilityEstimate(
        days_since_reset=safe_days,
        average_gap_days=safe_avg,
        ratio=ratio,
        point_pct=point_pct,
        range_label=range_label,
        window_label=window_label,
    )


def load_state(state_path: Path) -> Dict[str, Any]:
    if not state_path.is_file():
        return {}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state_path: Path, state: Dict[str, Any]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = state_path.with_suffix(state_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, state_path)


def compute_previous_full_reset_gap(data: QuotaTrackerData) -> Optional[float]:
    """Return days elapsed between the latest full reset and the immediately preceding full reset."""
    full_resets = [h for h in data.history if h.is_full_reset]
    for entry in full_resets:
        if entry.timestamp_utc < data.latest_reset_utc:
            gap = (data.latest_reset_utc - entry.timestamp_utc).total_seconds() / 86400.0
            if gap > 0:
                return gap
    return None


def _truncate(text: str, max_len: int = 240) -> str:
    cleaned = text.strip()
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1].rstrip() + "…"


def build_new_reset_message(
    data: QuotaTrackerData,
    now_utc: dt.datetime,
    is_first_run: bool = False,
) -> Tuple[str, str, str]:
    """Return (title, markdown_body, card_color) for a newly discovered full reset."""
    elapsed_sec = max(0.0, (now_utc - data.latest_reset_utc).total_seconds())
    weekly_impact = analyze_weekly_refresh_impact(data.announcement_text)
    prev_gap = compute_previous_full_reset_gap(data)

    title = (
        "🎉 Antigravity 发现新的 Gemini 额度全量重置！"
        if not is_first_run
        else "🚀 Antigravity 额度监控已启动 · 最新全量重置记录"
    )

    lines = [
        f"**重置类型**：{data.reset_label}",
        f"**UTC 时间**：`{format_utc_human(data.latest_reset_utc)}`",
        f"**北京时间**：`{format_beijing_human(data.latest_reset_utc)}`",
        f"**距今已过**：{format_elapsed(elapsed_sec)}（约 {elapsed_sec / 86400.0:.2f} 天）",
        f"**周刷新影响说明**：{weekly_impact}",
    ]

    if prev_gap is not None:
        lines.append(f"**距上次全量重置实际间隔**：约 {prev_gap:.1f} 天")

    stats_parts = [f"历史平均间隔 **{data.average_gap_days:.1f} 天**"]
    if data.resets_tracked is not None:
        stats_parts.insert(0, f"累计追踪 **{data.resets_tracked} 次**")
    if data.longest_wait_days is not None:
        stats_parts.append(f"最长等待 **{data.longest_wait_days:g} 天**")
    if data.pace:
        stats_parts.append(f"节奏 **{data.pace}**")
    lines.append("**历史统计**：" + " · ".join(stats_parts))

    if data.announcement_text:
        author_suffix = f"（{data.announcement_author}）" if data.announcement_author else ""
        lines.append("")
        lines.append(f"**官方公告摘要**{author_suffix}：")
        quote_lines = [f"> {ln}" for ln in _truncate(data.announcement_text, 320).splitlines()]
        lines.extend(quote_lines)

    if data.announcement_url:
        lines.append(f"\n🔗 官方原帖：{data.announcement_url}")
    lines.append(f"🌐 监控源页：{TARGET_URL}")
    lines.append(f"\n⚠️ *{DISCLAIMER_TEXT}*")

    return title, "\n".join(lines), "green"


def build_daily_brief_message(
    data: QuotaTrackerData,
    now_utc: dt.datetime,
) -> Tuple[str, str, str]:
    """Return (title, markdown_body, card_color) for the daily no-new-reset brief."""
    elapsed_sec = max(0.0, (now_utc - data.latest_reset_utc).total_seconds())
    days_since = elapsed_sec / 86400.0
    prob = estimate_reset_probability(days_since, data.average_gap_days)
    beijing_today = now_utc.astimezone(BEIJING_TZ).strftime("%Y-%m-%d")

    title = f"📊 Antigravity Gemini 额度每日简报（{beijing_today}）"

    meta_parts: List[str] = []
    if data.resets_tracked is not None:
        meta_parts.append(f"累计追踪 {data.resets_tracked} 次")
    if data.longest_wait_days is not None:
        meta_parts.append(f"最长等待 {data.longest_wait_days:g} 天")
    meta_suffix = f"（{'，'.join(meta_parts)}）" if meta_parts else ""

    lines = [
        "**当前状态**：暂未发现新的全量重置公告",
        f"**最近一次全量重置（UTC）**：`{format_utc_human(data.latest_reset_utc)}`",
        f"**最近一次全量重置（北京）**：`{format_beijing_human(data.latest_reset_utc)}`",
        f"**当前已间隔**：**{days_since:.1f} 天**（{format_elapsed(elapsed_sec)}）",
        f"**历史平均间隔**：**{data.average_gap_days:.1f} 天**{meta_suffix}",
        f"**间隔进度比**：`{days_since:.2f} / {data.average_gap_days:.1f}` ≈ **{prob.ratio * 100:.0f}%**",
        f"**粗略参考概率区间**：**{prob.range_label}**（参考值约 {prob.point_pct}%）",
        f"**窗口提示**：{prob.window_label}",
    ]

    full_resets = [h for h in data.history if h.is_full_reset][:4]
    if full_resets:
        lines.append("")
        lines.append("**近期全量重置历史**：")
        for idx, item in enumerate(full_resets):
            bj_str = item.timestamp_utc.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M")
            gap_note = ""
            if idx + 1 < len(full_resets):
                gap_d = (item.timestamp_utc - full_resets[idx + 1].timestamp_utc).total_seconds() / 86400.0
                gap_note = f"（距前次 {gap_d:.1f} 天）"
            lines.append(f"- `{bj_str}` (北京) · {item.event_type}{gap_note}")

    lines.append(f"\n🌐 监控源页：{TARGET_URL}")
    lines.append(f"\n⚠️ *{DISCLAIMER_TEXT}*")

    return title, "\n".join(lines), "blue"


def build_error_message(error_text: str, now_utc: dt.datetime) -> Tuple[str, str, str]:
    title = "⚠️ Antigravity 额度监控抓取/解析异常"
    lines = [
        f"**发生时间（北京）**：`{format_beijing_human(now_utc)}`",
        f"**错误详情**：`{_truncate(error_text, 400)}`",
        "**处理策略**：本次已跳过重置判定，不会误报；请检查网络连接或确认目标页面结构是否更新。",
        f"🌐 目标页面：{TARGET_URL}",
    ]
    return title, "\n".join(lines), "red"


def _feishu_sign(timestamp_sec: int, secret: str) -> str:
    string_to_sign = f"{timestamp_sec}\n{secret}".encode("utf-8")
    hmac_code = hmac.new(string_to_sign, digestmod=hashlib.sha256).digest()
    return base64.b64encode(hmac_code).decode("utf-8")


def build_feishu_payload(
    title: str,
    markdown_body: str,
    card_color: str = "blue",
    msg_type: str = "interactive",
    secret: Optional[str] = None,
    action_url: str = TARGET_URL,
) -> Dict[str, Any]:
    """Build Feishu webhook JSON payload (interactive card or plain text)."""
    payload: Dict[str, Any]
    if msg_type == "text":
        plain = re.sub(r"\*\*(.*?)\*\*", r"\1", markdown_body)
        plain = re.sub(r"\*(.*?)\*", r"\1", plain)
        plain = plain.replace("`", "")
        payload = {
            "msg_type": "text",
            "content": {"text": f"{title}\n\n{plain}"},
        }
    else:
        payload = {
            "msg_type": "interactive",
            "card": {
                "config": {"wide_screen_mode": True},
                "header": {
                    "title": {"tag": "plain_text", "content": title},
                    "template": card_color,
                },
                "elements": [
                    {"tag": "markdown", "content": markdown_body},
                    {"tag": "hr"},
                    {
                        "tag": "action",
                        "actions": [
                            {
                                "tag": "button",
                                "text": {"tag": "plain_text", "content": "查看 ResetGemini 实时页面"},
                                "type": "primary",
                                "url": action_url,
                            }
                        ],
                    },
                ],
            },
        }

    if secret:
        ts = int(time.time())
        payload["timestamp"] = str(ts)
        payload["sign"] = _feishu_sign(ts, secret)

    return payload


def send_feishu_webhook(
    webhook_url: str,
    payload: Dict[str, Any],
    timeout: int = 15,
    proxy_url: Optional[str] = None,
) -> Dict[str, Any]:
    if not webhook_url:
        raise FeishuError("未配置环境变量 FEISHU_WEBHOOK_URL")

    handlers: List[Any] = []
    if proxy_url:
        handlers.append(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    opener = urllib.request.build_opener(*handlers)

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            resp_text = resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as exc:
        raise FeishuError(f"请求飞书 Webhook 失败: {exc}") from exc

    try:
        resp_json = json.loads(resp_text)
    except json.JSONDecodeError as exc:
        raise FeishuError(f"飞书返回非 JSON 响应: {resp_text[:200]}") from exc

    code = resp_json.get("code", resp_json.get("StatusCode", -1))
    if code != 0:
        raise FeishuError(f"飞书接口返回错误: {resp_json}")
    return resp_json


def decide_action(
    data: QuotaTrackerData,
    state: Dict[str, Any],
    now_utc: dt.datetime,
    force_brief: bool = False,
    simulate_new_reset: bool = False,
    daily_brief_hour: int = 0,
) -> Tuple[str, bool]:
    """
    Decide what notification action to take.
    Returns (action, is_first_run), where action is one of:
      - "new_reset": send immediate full reset alert
      - "daily_brief": send daily summary brief
      - "skip": already sent today's brief and no newer reset
    """
    stored_ts_raw = state.get("last_notified_reset_ts")
    is_first_run = not bool(stored_ts_raw)

    if simulate_new_reset:
        return "new_reset", False

    if force_brief:
        return "daily_brief", False

    if is_first_run:
        return "new_reset", True

    try:
        stored_ts = parse_iso_utc(str(stored_ts_raw))
    except ValueError:
        return "new_reset", True

    if data.latest_reset_utc > stored_ts:
        return "new_reset", False

    beijing_now = now_utc.astimezone(BEIJING_TZ)
    today_bj = beijing_now.strftime("%Y-%m-%d")
    last_brief_date = state.get("last_daily_brief_date")

    if last_brief_date != today_bj and beijing_now.hour >= daily_brief_hour:
        return "daily_brief", False

    return "skip", False


def _should_send_error_alert(state: Dict[str, Any], now_utc: dt.datetime, cooldown_hours: int) -> bool:
    last_alert_raw = state.get("last_error_alert_at")
    if not last_alert_raw:
        return True
    try:
        last_alert = parse_iso_utc(str(last_alert_raw))
    except ValueError:
        return True
    return (now_utc - last_alert).total_seconds() >= cooldown_hours * 3600


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Google Antigravity Gemini 额度重置监控脚本（飞书机器人推送）"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="本地试跑：抓取并解析页面、打印推送内容，但不实际请求飞书也不写入 state.json",
    )
    parser.add_argument(
        "--force-brief",
        action="store_true",
        help="忽略今日已发送标记，强制生成/推送每日简报（常与 --dry-run 搭配预览简报）",
    )
    parser.add_argument(
        "--simulate-new-reset",
        action="store_true",
        help="仅配合 --dry-run 使用：强制预览“发现新的全量重置”通知模板",
    )
    parser.add_argument(
        "--init-state",
        action="store_true",
        help="仅抓取当前最新重置时间戳并写入 state.json，静默初始化而不推送飞书消息",
    )
    parser.add_argument(
        "--format",
        choices=["interactive", "text"],
        default=None,
        help="飞书消息格式：interactive（卡片，默认）或 text（纯文本），覆盖环境变量 FEISHU_MSG_TYPE",
    )
    parser.add_argument(
        "--show-payload",
        action="store_true",
        help="在 --dry-run 时额外打印完整飞书 JSON 请求体",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=DEFAULT_ENV_PATH,
        help=f".env 配置文件路径（默认：{DEFAULT_ENV_PATH}）",
    )
    parser.add_argument(
        "--state-file",
        type=Path,
        default=DEFAULT_STATE_PATH,
        help=f"状态去重文件路径（默认：{DEFAULT_STATE_PATH}）",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=DEFAULT_LOG_PATH,
        help=f"日志文件路径（默认：{DEFAULT_LOG_PATH}）",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="输出更详细的调试日志",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if args.simulate_new_reset and not args.dry_run:
        print("错误：--simulate-new-reset 只能与 --dry-run 同时使用，避免误发通知。", file=sys.stderr)
        return 2

    load_dotenv(args.env_file)
    logger = setup_logging(args.log_file, verbose=args.verbose)

    webhook_url = os.environ.get("FEISHU_WEBHOOK_URL", "").strip()
    feishu_secret = os.environ.get("FEISHU_SECRET", "").strip() or None
    msg_type = args.format or os.environ.get("FEISHU_MSG_TYPE", "interactive").strip().lower()
    if msg_type not in ("interactive", "text"):
        msg_type = "interactive"

    proxy_url = os.environ.get("PROXY_URL", "").strip() or None
    alert_on_error = os.environ.get("ALERT_ON_ERROR", "0").strip().lower() in ("1", "true", "yes")
    try:
        error_cooldown_hours = max(1, int(os.environ.get("ERROR_ALERT_COOLDOWN_HOURS", "6")))
    except ValueError:
        error_cooldown_hours = 6
    try:
        daily_brief_hour = max(0, min(23, int(os.environ.get("DAILY_BRIEF_HOUR", "0"))))
    except ValueError:
        daily_brief_hour = 0

    now_utc = dt.datetime.now(UTC)
    state = load_state(args.state_file)

    try:
        logger.info("开始抓取页面: %s", TARGET_URL)
        page_html = fetch_page(TARGET_URL, proxy_url=proxy_url)
        data = parse_tracker_page(page_html)
        logger.info(
            "解析成功 | 最新重置: %s | 平均间隔: %.1f 天 (%s) | 历史条目: %d",
            format_iso_utc(data.latest_reset_utc),
            data.average_gap_days,
            data.average_gap_source,
            len(data.history),
        )
    except MonitorError as exc:
        logger.error("抓取或解析失败（已避免误报）: %s", exc)
        if not args.dry_run:
            state["last_checked_at"] = format_iso_utc(now_utc)
            state["last_status"] = "error"
            state["last_error"] = str(exc)
            if alert_on_error and webhook_url and _should_send_error_alert(
                state, now_utc, error_cooldown_hours
            ):
                err_title, err_body, err_color = build_error_message(str(exc), now_utc)
                err_payload = build_feishu_payload(
                    err_title, err_body, err_color, msg_type=msg_type, secret=feishu_secret
                )
                try:
                    send_feishu_webhook(webhook_url, err_payload, proxy_url=proxy_url)
                    state["last_error_alert_at"] = format_iso_utc(now_utc)
                    logger.info("已发送解析/抓取异常告警到飞书")
                except FeishuError as feishu_exc:
                    logger.error("发送异常告警到飞书失败: %s", feishu_exc)
            save_state(args.state_file, state)
        else:
            print(f"[DRY-RUN ERROR] {exc}", file=sys.stderr)
        return 1

    if args.init_state:
        new_state = dict(state)
        new_state["last_notified_reset_ts"] = format_iso_utc(data.latest_reset_utc)
        new_state["last_checked_at"] = format_iso_utc(now_utc)
        new_state["last_status"] = "initialized"
        new_state["last_error"] = None
        if not args.dry_run:
            save_state(args.state_file, new_state)
            logger.info(
                "已静默初始化状态文件 %s（最新重置时间：%s）",
                args.state_file,
                new_state["last_notified_reset_ts"],
            )
        else:
            print("[DRY-RUN] --init-state 将记录最新重置时间:", new_state["last_notified_reset_ts"])
        return 0

    action, is_first_run = decide_action(
        data=data,
        state=state,
        now_utc=now_utc,
        force_brief=args.force_brief,
        simulate_new_reset=args.simulate_new_reset,
        daily_brief_hour=daily_brief_hour,
    )

    if action == "skip":
        logger.info(
            "未发现新全量重置且今日简报已发送（或未到简报时间 %02d:00），静默退出。",
            daily_brief_hour,
        )
        if args.dry_run:
            print(
                f"[DRY-RUN] 判定结果: skip（无新重置，今日简报已发或未到 {daily_brief_hour:02d}:00）。\n"
                "提示：可加 --force-brief 预览每日简报，或加 --simulate-new-reset 预览新重置通知。"
            )
        else:
            state["last_checked_at"] = format_iso_utc(now_utc)
            state["last_status"] = "ok_skipped"
            state["last_error"] = None
            save_state(args.state_file, state)
        return 0

    if action == "new_reset":
        title, body, color = build_new_reset_message(data, now_utc, is_first_run=is_first_run)
    else:
        title, body, color = build_daily_brief_message(data, now_utc)

    payload = build_feishu_payload(
        title=title,
        markdown_body=body,
        card_color=color,
        msg_type=msg_type,
        secret=feishu_secret,
        action_url=data.announcement_url or TARGET_URL,
    )

    if args.dry_run:
        sep = "=" * 68
        print(sep)
        print(f"[DRY-RUN] 触发动作: {action} | 消息格式: {msg_type} | 卡片颜色: {color}")
        print(sep)
        print(title)
        print("-" * 68)
        print(body)
        print(sep)
        if args.show_payload:
            print("[DRY-RUN] 飞书 JSON Payload:")
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            print(sep)
        return 0

    if not webhook_url:
        logger.error("未设置 FEISHU_WEBHOOK_URL，无法推送。请先配置 .env 或系统环境变量，或使用 --dry-run 本地试跑。")
        return 2

    try:
        send_feishu_webhook(webhook_url, payload, proxy_url=proxy_url)
        logger.info("飞书推送成功 | 动作: %s | 标题: %s", action, title)
    except FeishuError as exc:
        logger.error("飞书推送失败: %s", exc)
        return 1

    today_bj = now_utc.astimezone(BEIJING_TZ).strftime("%Y-%m-%d")
    state["last_checked_at"] = format_iso_utc(now_utc)
    state["last_status"] = f"sent_{action}"
    state["last_error"] = None
    if action == "new_reset":
        state["last_notified_reset_ts"] = format_iso_utc(data.latest_reset_utc)
        state["last_daily_brief_date"] = today_bj
    elif action == "daily_brief":
        state.setdefault("last_notified_reset_ts", format_iso_utc(data.latest_reset_utc))
        state["last_daily_brief_date"] = today_bj

    save_state(args.state_file, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
