from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import BJT, DB_PATH, OUTPUT_DIR, ensure_dirs
from .processor import ProcessedEvent, canonicalize_url


def _connect() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            label_date TEXT NOT NULL,
            created_at TEXT NOT NULL,
            window_start TEXT NOT NULL,
            window_end TEXT NOT NULL,
            analysis_mode TEXT NOT NULL,
            model_label TEXT NOT NULL,
            raw_count INTEGER NOT NULL,
            event_count INTEGER NOT NULL,
            enriched_count INTEGER NOT NULL,
            sources_ok INTEGER NOT NULL,
            sources_total INTEGER NOT NULL,
            meta_json TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS events (
            run_id INTEGER NOT NULL,
            event_id TEXT NOT NULL,
            date_bjt TEXT NOT NULL,
            time_hhmm TEXT NOT NULL,
            published_iso TEXT NOT NULL,
            category TEXT NOT NULL,
            impact_level TEXT NOT NULL,
            sentiment TEXT NOT NULL,
            display_title TEXT NOT NULL,
            title_original TEXT NOT NULL,
            summary_cn TEXT NOT NULL,
            impact_reason TEXT NOT NULL,
            tickers_json TEXT NOT NULL,
            primary_source TEXT NOT NULL,
            primary_url TEXT NOT NULL,
            related_sources_json TEXT NOT NULL,
            scraped_excerpt TEXT NOT NULL,
            enriched_by_scrapling INTEGER NOT NULL,
            llm_processed INTEGER NOT NULL,
            score REAL NOT NULL,
            PRIMARY KEY (run_id, event_id),
            FOREIGN KEY (run_id) REFERENCES runs (id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS event_cache (
            cache_key TEXT NOT NULL,
            provider_key TEXT NOT NULL,
            display_title TEXT NOT NULL,
            summary_cn TEXT NOT NULL,
            category TEXT NOT NULL,
            impact_level TEXT NOT NULL,
            sentiment TEXT NOT NULL,
            tickers_json TEXT NOT NULL,
            impact_reason TEXT NOT NULL,
            scraped_excerpt TEXT NOT NULL,
            enriched_by_scrapling INTEGER NOT NULL,
            llm_processed INTEGER NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (cache_key, provider_key)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pushed_events (
            channel TEXT NOT NULL,
            cache_key TEXT NOT NULL,
            title TEXT NOT NULL,
            pushed_at TEXT NOT NULL,
            PRIMARY KEY (channel, cache_key)
        )
        """
    )
    # 兼容老数据库：幂等迁移补充双轨时间轴所需字段
    _ensure_columns(
        conn,
        "events",
        {
            "track": "TEXT NOT NULL DEFAULT 'news'",
            "signal_type": "TEXT NOT NULL DEFAULT ''",
            "author_handle": "TEXT NOT NULL DEFAULT ''",
        },
    )
    _ensure_columns(
        conn,
        "event_cache",
        {
            "track": "TEXT NOT NULL DEFAULT 'news'",
            "signal_type": "TEXT NOT NULL DEFAULT ''",
            "author_handle": "TEXT NOT NULL DEFAULT ''",
        },
    )
    conn.commit()
    return conn


def _ensure_columns(conn: sqlite3.Connection, table: str, cols: Dict[str, str]) -> None:
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for col_name, col_def in cols.items():
        if col_name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")


def load_pushed_keys(cache_keys: List[str], channel: str = "feishu") -> set[str]:
    if not cache_keys:
        return set()
    conn = _connect()
    try:
        uniq = list(dict.fromkeys(k for k in cache_keys if k))
        if not uniq:
            return set()
        placeholders = ",".join("?" for _ in uniq)
        rows = conn.execute(
            f"SELECT cache_key FROM pushed_events WHERE channel = ? AND cache_key IN ({placeholders})",
            [channel, *uniq],
        ).fetchall()
        return {str(row["cache_key"]) for row in rows}
    finally:
        conn.close()


def mark_events_pushed(items: List[tuple[str, str]], channel: str = "feishu") -> None:
    if not items:
        return
    now_str = datetime.now(BJT).strftime("%Y-%m-%d %H:%M:%S")
    rows = [(channel, str(k), str(title)[:200], now_str) for k, title in items if k]
    if not rows:
        return
    conn = _connect()
    try:
        conn.executemany(
            """
            INSERT OR IGNORE INTO pushed_events (channel, cache_key, title, pushed_at)
            VALUES (?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
    finally:
        conn.close()


def get_pushed_count(channel: str = "feishu") -> int:
    if not DB_PATH.exists():
        return 0
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM pushed_events WHERE channel = ?",
            (channel,),
        ).fetchone()
        return int(row["c"]) if row else 0
    finally:
        conn.close()


def load_cached_events(cache_keys: List[str], provider_key: str) -> Dict[str, Dict[str, Any]]:
    if not cache_keys or not provider_key:
        return {}
    conn = _connect()
    try:
        uniq = list(dict.fromkeys(cache_keys))
        placeholders = ",".join("?" for _ in uniq)
        rows = conn.execute(
            f"SELECT * FROM event_cache WHERE provider_key = ? AND cache_key IN ({placeholders})",
            [provider_key, *uniq],
        ).fetchall()
        out: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            d = dict(row)
            try:
                d["tickers"] = json.loads(d.get("tickers_json") or "[]")
            except Exception:
                d["tickers"] = []
            out[d["cache_key"]] = d
        return out
    finally:
        conn.close()


def save_cached_events(events: List[ProcessedEvent], provider_key: str) -> None:
    if not events or not provider_key:
        return
    from .translator import is_mostly_chinese

    now_str = datetime.now(BJT).strftime("%Y-%m-%d %H:%M:%S")
    rows = []
    for ev in events:
        if ev.from_cache:
            continue
        # 避免把未翻译成中文的英文兜底结果固化进缓存
        if not is_mostly_chinese(ev.display_title):
            continue
        cache_key = canonicalize_url(ev.primary_url)
        if not cache_key:
            continue
        rows.append(
            (
                cache_key,
                provider_key,
                ev.display_title,
                ev.summary_cn,
                ev.category,
                ev.impact_level,
                ev.sentiment,
                json.dumps(ev.tickers, ensure_ascii=False),
                ev.impact_reason,
                ev.scraped_excerpt,
                1 if ev.enriched_by_scrapling else 0,
                1 if ev.llm_processed else 0,
                ev.track or "news",
                ev.signal_type or "",
                ev.author_handle or "",
                now_str,
            )
        )
    if not rows:
        return
    conn = _connect()
    try:
        conn.executemany(
            """
            INSERT OR REPLACE INTO event_cache (
                cache_key, provider_key, display_title, summary_cn, category,
                impact_level, sentiment, tickers_json, impact_reason,
                scraped_excerpt, enriched_by_scrapling, llm_processed,
                track, signal_type, author_handle, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
    finally:
        conn.close()


def get_usage_totals() -> Dict[str, Any]:
    """统计今日与本月累计 Token 消耗、预估费用及按通道拆分。"""
    now_bjt = datetime.now(BJT)
    today_prefix = now_bjt.strftime("%Y-%m-%d")
    month_prefix = now_bjt.strftime("%Y-%m")

    def _empty_bucket() -> Dict[str, Any]:
        return {
            "runs": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "cache_hit_tokens": 0,
            "est_cost_cny": 0.0,
            "est_cost_usd": 0.0,
            "cached_hits": 0,
            "newly_analyzed": 0,
        }

    today_b = _empty_bucket()
    month_b = _empty_bucket()
    by_provider: Dict[str, Dict[str, Any]] = {}

    if not DB_PATH.exists():
        return {"today": today_b, "month": month_b, "by_provider": by_provider}

    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT created_at, analysis_mode, meta_json FROM runs WHERE created_at LIKE ? ORDER BY id DESC",
            (f"{month_prefix}%",),
        ).fetchall()
    finally:
        conn.close()

    def _add(bucket: Dict[str, Any], u: Dict[str, Any]) -> None:
        bucket["runs"] += 1
        bucket["prompt_tokens"] += int(u.get("prompt_tokens") or 0)
        bucket["completion_tokens"] += int(u.get("completion_tokens") or 0)
        bucket["total_tokens"] += int(u.get("total_tokens") or 0)
        bucket["cache_hit_tokens"] += int(u.get("cache_hit_tokens") or 0)
        bucket["est_cost_cny"] = round(bucket["est_cost_cny"] + float(u.get("est_cost_cny") or 0.0), 6)
        bucket["est_cost_usd"] = round(bucket["est_cost_usd"] + float(u.get("est_cost_usd") or 0.0), 6)
        bucket["cached_hits"] += int(u.get("cached_hits") or 0)
        bucket["newly_analyzed"] += int(u.get("newly_analyzed") or 0)

    for row in rows:
        created_at = str(row["created_at"] or "")
        mode = str(row["analysis_mode"] or "rule_engine")
        try:
            meta = json.loads(row["meta_json"] or "{}")
        except Exception:
            meta = {}
        usage = meta.get("usage") or {}
        _add(month_b, usage)
        if created_at.startswith(today_prefix):
            _add(today_b, usage)
        if mode not in by_provider:
            by_provider[mode] = _empty_bucket()
        _add(by_provider[mode], usage)

    return {"today": today_b, "month": month_b, "by_provider": by_provider}


def build_payload(
    label_date: str,
    window_start_iso: str,
    window_end_iso: str,
    analysis_mode: str,
    model_label: str,
    raw_count: int,
    enriched_count: int,
    sources_status: List[Dict[str, Any]],
    events: List[ProcessedEvent],
    warnings: Optional[List[str]] = None,
    usage: Optional[Dict[str, Any]] = None,
    usage_totals: Optional[Dict[str, Any]] = None,
    x_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    sources_ok = sum(1 for s in sources_status if s.get("ok"))
    news_count = sum(1 for ev in events if (ev.track or "news") == "news")
    social_count = sum(1 for ev in events if ev.track == "social")
    promoted_social_count = sum(1 for ev in events if ev.track == "social" and ev.impact_level == "high")
    return {
        "label_date": label_date,
        "generated_at": datetime.now(BJT).strftime("%Y-%m-%d %H:%M:%S"),
        "timezone": "Asia/Shanghai (UTC+8 北京时间)",
        "window_start": window_start_iso,
        "window_end": window_end_iso,
        "analysis_mode": analysis_mode,
        "model_label": model_label,
        "raw_count": raw_count,
        "event_count": len(events),
        "news_count": news_count,
        "social_count": social_count,
        "promoted_social_count": promoted_social_count,
        "enriched_count": enriched_count,
        "sources_ok": sources_ok,
        "sources_total": len(sources_status),
        "sources_status": sources_status,
        "x_meta": x_meta or {},
        "warnings": warnings or [],
        "usage": usage or {},
        "usage_totals": usage_totals or {},
        "events": [asdict(ev) for ev in events],
    }


def save_run(payload: Dict[str, Any]) -> Dict[str, Path]:
    ensure_dirs()
    label_date = payload["label_date"]
    conn = _connect()
    try:
        cur = conn.execute(
            """
            INSERT INTO runs (
                label_date, created_at, window_start, window_end,
                analysis_mode, model_label, raw_count, event_count,
                enriched_count, sources_ok, sources_total, meta_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                label_date,
                payload["generated_at"],
                payload["window_start"],
                payload["window_end"],
                payload["analysis_mode"],
                payload["model_label"],
                payload["raw_count"],
                payload["event_count"],
                payload["enriched_count"],
                payload["sources_ok"],
                payload["sources_total"],
                json.dumps(
                    {
                        "sources_status": payload["sources_status"],
                        "warnings": payload["warnings"],
                        "usage": payload.get("usage") or {},
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        run_id = cur.lastrowid
        rows = [
            (
                run_id,
                ev["id"],
                ev["date_bjt"],
                ev["time_hhmm"],
                ev["published_iso"],
                ev["category"],
                ev["impact_level"],
                ev["sentiment"],
                ev["display_title"],
                ev["title_original"],
                ev["summary_cn"],
                ev["impact_reason"],
                json.dumps(ev["tickers"], ensure_ascii=False),
                ev["primary_source"],
                ev["primary_url"],
                json.dumps(ev["related_sources"], ensure_ascii=False),
                ev["scraped_excerpt"],
                1 if ev["enriched_by_scrapling"] else 0,
                1 if ev["llm_processed"] else 0,
                ev["score"],
                ev.get("track") or "news",
                ev.get("signal_type") or "",
                ev.get("author_handle") or "",
            )
            for ev in payload["events"]
        ]
        conn.executemany(
            """
            INSERT INTO events (
                run_id, event_id, date_bjt, time_hhmm, published_iso,
                category, impact_level, sentiment, display_title, title_original,
                summary_cn, impact_reason, tickers_json, primary_source, primary_url,
                related_sources_json, scraped_excerpt, enriched_by_scrapling,
                llm_processed, score, track, signal_type, author_handle
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
    finally:
        conn.close()

    # 写入本次运行后回填最新累计统计
    payload["usage_totals"] = get_usage_totals()

    json_path = OUTPUT_DIR / f"data_{label_date}.json"
    latest_json_path = OUTPUT_DIR / "latest.json"
    md_path = OUTPUT_DIR / f"briefing_{label_date}.md"
    latest_md_path = OUTPUT_DIR / "latest.md"

    json_text = json.dumps(payload, ensure_ascii=False, indent=2)
    json_path.write_text(json_text, encoding="utf-8")
    latest_json_path.write_text(json_text, encoding="utf-8")

    md_text = render_markdown(payload)
    md_path.write_text(md_text, encoding="utf-8")
    latest_md_path.write_text(md_text, encoding="utf-8")

    return {
        "json": json_path,
        "latest_json": latest_json_path,
        "md": md_path,
        "latest_md": latest_md_path,
    }


def render_markdown(payload: Dict[str, Any]) -> str:
    u = payload.get("usage") or {}
    cost_line = (
        f"- Token 与费用：新分析 `{u.get('newly_analyzed', 0)}` 条 / 缓存复用 `{u.get('cached_hits', 0)}` 条 ｜ "
        f"Tokens `{u.get('total_tokens', 0)}` (输入 `{u.get('prompt_tokens', 0)}` / 输出 `{u.get('completion_tokens', 0)}`) ｜ "
        f"预估 `¥{float(u.get('est_cost_cny', 0)):.4f}` (`${float(u.get('est_cost_usd', 0)):.5f}`)"
    )
    lines: List[str] = [
        f"# 美股 AI / 显卡 / 科技每日情报时间轴（{payload['label_date']}）",
        "",
        f"- 生成时间：`{payload['generated_at']}` 北京时间 (UTC+8)",
        f"- 数据覆盖：原始 `{payload['raw_count']}` 条 -> 去重提炼 `{payload['event_count']}` 条（Scrapling 深抓 `{payload['enriched_count']}` 篇）",
        f"- 信源健康：`{payload['sources_ok']} / {payload['sources_total']}` 正常",
        f"- 分析模式：`{payload['model_label']}`",
        cost_line,
        "",
        "## 📰 正式新闻线（含重磅大佬直发）",
        "",
    ]
    news_track_events = [
        ev
        for ev in payload["events"]
        if (ev.get("track") or "news") == "news" or (ev.get("track") == "social" and ev.get("impact_level") == "high")
    ]
    social_track_events = [ev for ev in payload["events"] if ev.get("track") == "social"]

    for ev in news_track_events:
        tag = "★" if ev["impact_level"] == "high" else "·"
        tks = f" [{' '.join(ev['tickers'])}]" if ev["tickers"] else ""
        promo = f"【大佬直发 {ev.get('author_handle', '')}】" if ev.get("track") == "social" else ""
        lines.append(f"- `{ev['time_hhmm']}` {tag} **[{ev['category']}]** {promo}{ev['display_title']}{tks}")

    if social_track_events:
        lines.extend(["", "## 𝕏 大佬信号线（AI 龙头官方与高管一手动态）", ""])
        for ev in social_track_events:
            tag = "★" if ev["impact_level"] == "high" else "·"
            tks = f" [{' '.join(ev['tickers'])}]" if ev["tickers"] else ""
            sig = ev.get("signal_type") or "高管表态"
            who = ev.get("author_handle") or ev["primary_source"]
            lines.append(f"- `{ev['time_hhmm']}` {tag} **[{sig}]** `{who}` {ev['display_title']}{tks}")

    lines.extend(["", "## 重点事件详情", ""])
    for ev in payload["events"]:
        if ev["impact_level"] not in ("high", "medium"):
            continue
        tks = ", ".join(ev["tickers"]) if ev["tickers"] else "无特定标的"
        lines.append(f"### `{ev['time_hhmm']}` {ev['display_title']}")
        lines.append(f"- 分类：`{ev['category']}` ｜ 方向：`{ev['sentiment']}` ｜ 影响标的：`{tks}`")
        lines.append(f"- 摘要：{ev['summary_cn']}")
        lines.append(f"- 美股影响：{ev['impact_reason']}")
        lines.append(f"- 来源：[{ev['primary_source']}]({ev['primary_url']})")
        lines.append("")
    return "\n".join(lines)


def load_latest_payload() -> Optional[Dict[str, Any]]:
    latest = OUTPUT_DIR / "latest.json"
    if latest.exists():
        return json.loads(latest.read_text(encoding="utf-8"))
    return None


def list_available_dates() -> List[str]:
    if not OUTPUT_DIR.exists():
        return []
    dates = []
    for p in sorted(OUTPUT_DIR.glob("data_*.json"), reverse=True):
        name = p.stem.replace("data_", "")
        dates.append(name)
    return dates


def load_payload_by_date(date_str: str) -> Optional[Dict[str, Any]]:
    path = OUTPUT_DIR / f"data_{date_str}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


def save_compare_result(data: Dict[str, Any]) -> Path:
    ensure_dirs()
    path = OUTPUT_DIR / "compare_latest.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_compare_result() -> Optional[Dict[str, Any]]:
    path = OUTPUT_DIR / "compare_latest.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


def get_db_summary() -> Dict[str, Any]:
    if not DB_PATH.exists():
        return {"exists": False, "runs": 0, "cached_entries": 0, "feishu_pushed": 0, "latest_run": None}
    conn = _connect()
    try:
        cnt = conn.execute("SELECT COUNT(*) AS c FROM runs").fetchone()["c"]
        cache_cnt = conn.execute("SELECT COUNT(*) AS c FROM event_cache").fetchone()["c"]
        pushed_cnt = conn.execute(
            "SELECT COUNT(*) AS c FROM pushed_events WHERE channel = ?",
            ("feishu",),
        ).fetchone()["c"]
        latest = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return {
            "exists": True,
            "runs": cnt,
            "cached_entries": cache_cnt,
            "feishu_pushed": pushed_cnt,
            "latest_run": dict(latest) if latest else None,
        }
    finally:
        conn.close()
