from __future__ import annotations

import copy
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .analyzer import analyze_events
from .collector import collect_all, get_last_x_meta
from .config import BJT, get_llm_config
from .enricher import enrich_top_events
from .processor import ProcessedEvent, canonicalize_url, process_items
from .renderer import render_html_files
from .storage import (
    build_payload,
    get_usage_totals,
    load_cached_events,
    load_latest_payload,
    save_cached_events,
    save_compare_result,
    save_run,
)


def _hydrate_from_cache(events: List[ProcessedEvent], provider_key: str) -> int:
    keys = [canonicalize_url(ev.primary_url) for ev in events if ev.primary_url]
    cached_map = load_cached_events(keys, provider_key)
    hits = 0
    for ev in events:
        ck = canonicalize_url(ev.primary_url)
        hit = cached_map.get(ck)
        if not hit:
            continue
        ev.display_title = hit.get("display_title") or ev.display_title
        ev.summary_cn = hit.get("summary_cn") or ev.summary_cn
        ev.category = hit.get("category") or ev.category
        ev.impact_level = hit.get("impact_level") or ev.impact_level
        ev.sentiment = hit.get("sentiment") or ev.sentiment
        ev.tickers = hit.get("tickers") or ev.tickers
        ev.impact_reason = hit.get("impact_reason") or ev.impact_reason
        if ev.track == "social" and hit.get("signal_type"):
            ev.signal_type = hit["signal_type"]
        if hit.get("scraped_excerpt"):
            ev.scraped_excerpt = hit["scraped_excerpt"]
            ev.enriched_by_scrapling = bool(hit.get("enriched_by_scrapling"))
        ev.llm_processed = bool(hit.get("llm_processed"))
        ev.from_cache = True
        hits += 1
    return hits


def run_pipeline(
    hours: int = 24,
    target_date: Optional[str] = None,
    enrich: bool = True,
    disable_llm: bool = False,
    max_events: int = 45,
    provider_override: Optional[str] = None,
    force_refresh: bool = False,
    notify: bool = True,
) -> Tuple[Dict[str, Any], Dict[str, Path]]:
    print(f"[1/5] 并发采集中（回溯 {hours} 小时{f' / 日期 {target_date}' if target_date else ''}，北京时间 UTC+8）...")
    raw_items, statuses, (start_bjt, end_bjt, label_date) = collect_all(
        hours=hours,
        target_date=target_date,
        force_x=force_refresh,
    )
    x_meta = get_last_x_meta()
    ok_cnt = sum(1 for s in statuses if s.ok)
    print(f"      信源完成：{ok_cnt}/{len(statuses)} 正常，窗口内原始条目 {len(raw_items)} 条")
    if x_meta:
        print(
            f"      𝕏 信号通道：{x_meta.get('channel_label', '-')} ｜ 原始 {x_meta.get('raw_total', 0)} 条，"
            f"窗口内本地 0-Token 过滤 {x_meta.get('filtered_out', 0)} 条，保留 {x_meta.get('kept_count', 0)} 条"
        )

    print("[2/5] 双轨相关性筛选、美股代码映射与多源去重...")
    events = process_items(raw_items, max_events=max_events)
    news_cnt = sum(1 for e in events if e.track == "news")
    social_cnt = sum(1 for e in events if e.track == "social")

    cfg = None if disable_llm else get_llm_config(provider_override=provider_override)
    provider_key = f"{cfg.provider}:{cfg.model}" if cfg else "rule_engine"

    cache_hits = 0
    if not force_refresh and events:
        cache_hits = _hydrate_from_cache(events, provider_key)
    print(
        f"      去重精选：共 {len(events)} 条（正式新闻 {news_cnt} + 大佬信号 {social_cnt}，"
        f"增量缓存命中 {cache_hits} 条，待新处理 {len(events) - cache_hits} 条）"
    )

    enriched_count = sum(1 for ev in events if ev.enriched_by_scrapling)
    if enrich and events:
        print("[3/5] 使用 Scrapling 深度补抓未缓存高优事件正文...")
        new_enriched = enrich_top_events(events)
        enriched_count = sum(1 for ev in events if ev.enriched_by_scrapling)
        print(f"      Scrapling 本次新抓：{new_enriched} 篇（含缓存共 {enriched_count} 篇）")
    else:
        print("[3/5] 已跳过 Scrapling 正文深抓")

    print("[4/5] 情报提炼分析与全中文翻译...")
    events, analysis_mode, model_label, warnings, usage = analyze_events(
        events,
        disable_llm=disable_llm,
        provider_override=provider_override,
        skip_cached=not force_refresh,
    )
    # 仅在当前通道真正完成时写入对应缓存；回退规则模式则独立存到 rule_engine 缓存，不污染模型缓存
    if analysis_mode == (cfg.provider if cfg else "rule_engine"):
        save_cached_events(events, provider_key)
    elif analysis_mode == "rule_engine":
        save_cached_events(events, "rule_engine")
    print(
        f"      分析引擎：{model_label} ｜ 新分析 {usage['newly_analyzed']} / 缓存 {usage['cached_hits']} ｜ "
        f"Tokens {usage['total_tokens']} ｜ 预估 ¥{usage['est_cost_cny']:.4f}"
    )

    print("[5/5] 保存 SQLite / JSON / Markdown 与暗黑时间轴 HTML...")
    payload = build_payload(
        label_date=label_date,
        window_start_iso=start_bjt.isoformat(),
        window_end_iso=end_bjt.isoformat(),
        analysis_mode=analysis_mode,
        model_label=model_label,
        raw_count=len(raw_items),
        enriched_count=enriched_count,
        sources_status=[asdict(s) for s in statuses],
        events=events,
        warnings=warnings,
        usage=usage,
        usage_totals=get_usage_totals(),
        x_meta=x_meta,
    )
    paths = save_run(payload)
    html_paths = render_html_files(payload)
    paths.update(html_paths)

    if notify and target_date is None:
        try:
            from .notifier import push_events_to_feishu

            notify_res = push_events_to_feishu(payload, force_digest=False)
        except Exception as exc:
            notify_res = {
                "enabled": True,
                "attempted": True,
                "ok": False,
                "pushed_count": 0,
                "skipped_count": 0,
                "mode": "error",
                "message": f"飞书推送异常：{str(exc)[:160]}",
            }
        payload["notify"] = notify_res
        if notify_res.get("attempted"):
            print(f"      飞书推送：{notify_res.get('message')}")
        elif notify_res.get("enabled"):
            print(f"      飞书推送：{notify_res.get('message')}")
        if not notify_res.get("ok"):
            warn_msg = f"飞书推送失败：{notify_res.get('message')}"
            payload.setdefault("warnings", []).append(warn_msg)
            print(f"      [警告] {warn_msg}")
    else:
        payload["notify"] = {
            "enabled": False,
            "attempted": False,
            "ok": True,
            "pushed_count": 0,
            "skipped_count": 0,
            "mode": "skipped",
            "message": "已跳过推送",
        }
    return payload, paths


def _dict_to_event(d: Dict[str, Any]) -> ProcessedEvent:
    return ProcessedEvent(
        id=str(d.get("id", "")),
        date_bjt=str(d.get("date_bjt", "")),
        time_hhmm=str(d.get("time_hhmm", "")),
        published_iso=str(d.get("published_iso", "")),
        title_original=str(d.get("title_original", "")),
        display_title=str(d.get("title_original", "")),
        summary_original=str(d.get("summary_original", "")),
        summary_cn=str(d.get("summary_original", "")),
        category=str(d.get("category", "科技前沿")),
        tickers=list(d.get("tickers") or []),
        impact_level=str(d.get("impact_level", "medium")),
        sentiment=str(d.get("sentiment", "中性")),
        impact_reason=str(d.get("impact_reason", "")),
        score=float(d.get("score") or 0.0),
        primary_source=str(d.get("primary_source", "")),
        primary_url=str(d.get("primary_url", "")),
        related_sources=list(d.get("related_sources") or []),
        scraped_excerpt=str(d.get("scraped_excerpt", "")),
        enriched_by_scrapling=bool(d.get("enriched_by_scrapling")),
        llm_processed=False,
        from_cache=False,
        track=str(d.get("track") or "news"),
        signal_type=str(d.get("signal_type") or ""),
        author_handle=str(d.get("author_handle") or ""),
    )


def run_ab_compare(sample_size: int = 12) -> Dict[str, Any]:
    """用同一批高优新闻分别测试 Gemini 与 DeepSeek，对比效果、耗时与真实费用。"""
    sample_size = max(1, min(30, int(sample_size or 12)))
    latest = load_latest_payload()
    if not latest or not latest.get("events"):
        latest, _ = run_pipeline(hours=24, disable_llm=False)

    raw_evs = list(latest.get("events") or [])
    # 优先挑高影响、带 Scrapling 正文的代表性样本
    ranked = sorted(
        raw_evs,
        key=lambda e: (
            1 if e.get("impact_level") == "high" else 0,
            1 if e.get("enriched_by_scrapling") else 0,
            float(e.get("score") or 0.0),
        ),
        reverse=True,
    )[:sample_size]
    ranked.sort(key=lambda e: str(e.get("published_iso", "")))
    base_events = [_dict_to_event(d) for d in ranked]

    results: Dict[str, Any] = {}
    for provider in ("gemini", "deepseek"):
        cfg = get_llm_config(provider_override=provider)
        if cfg is None:
            results[provider] = {
                "ok": False,
                "configured": False,
                "error": f"尚未配置 {provider.upper()} API Key，请在右上角「模型与定时设置」中填入。",
                "model_label": f"{provider}（未配置）",
                "usage": {},
                "events": {},
            }
            continue
        cloned = copy.deepcopy(base_events)
        processed, mode, label, warns, usage = analyze_events(
            cloned,
            disable_llm=False,
            batch_size=15,
            provider_override=provider,
            skip_cached=False,
        )
        ok = mode == provider
        ev_map = {
            ev.id: {
                "display_title": ev.display_title,
                "summary_cn": ev.summary_cn,
                "impact_reason": ev.impact_reason,
                "sentiment": ev.sentiment,
                "category": ev.category,
                "impact_level": ev.impact_level,
                "tickers": ev.tickers,
            }
            for ev in processed
        }
        results[provider] = {
            "ok": ok,
            "configured": True,
            "error": "；".join(warns) if (not ok and warns) else "",
            "model_label": label,
            "usage": usage,
            "events": ev_map,
        }

    # 构建对齐行，方便前端并排展示
    aligned_rows = []
    for ev in base_events:
        aligned_rows.append(
            {
                "id": ev.id,
                "time_hhmm": ev.time_hhmm,
                "title_original": ev.title_original,
                "primary_source": ev.primary_source,
                "primary_url": ev.primary_url,
                "gemini": results["gemini"]["events"].get(ev.id),
                "deepseek": results["deepseek"]["events"].get(ev.id),
            }
        )

    payload = {
        "generated_at": datetime.now(BJT).strftime("%Y-%m-%d %H:%M:%S"),
        "sample_size": len(base_events),
        "providers": {
            "gemini": {k: v for k, v in results["gemini"].items() if k != "events"},
            "deepseek": {k: v for k, v in results["deepseek"].items() if k != "events"},
        },
        "rows": aligned_rows,
    }
    save_compare_result(payload)
    return payload
