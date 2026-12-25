from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

from .config import LLMConfig, detect_proxy, estimate_cost, get_llm_config
from .processor import ProcessedEvent, canonicalize_url
from .storage import load_cached_events
from .translator import is_mostly_chinese, translate_events_to_chinese

_VALID_CATEGORIES = {"AI圈", "显卡芯片", "美股政策", "巨头财报", "科技前沿"}
_VALID_LEVELS = {"high", "medium", "low"}
_VALID_SENTIMENTS = {"利好", "利空", "中性", "关注"}
_VALID_SIGNAL_TYPES = {"官方发布", "高管表态", "前瞻暗示"}

_SYSTEM_PROMPT = """你是一位资深的华尔街科技与半导体首席研究员，擅长把美国 AI 圈、显卡/芯片供应链、科技巨头公告、影响美股的政策新闻，以及 AI 龙头官方与创始人（OpenAI/Anthropic/Google/xAI/Meta）的一手动态，提炼成极致凝练的中文时间轴快讯。

请对输入的每一条情报（保持原有 id 不变）输出严格的 JSON 对象，格式如下：
{
  "events": [
    {
      "id": "原事件id",
      "display_title": "14到28个字的爆点中文标题（去掉媒体名和多余修饰，像财联社/时间轴快讯一样精准有力；若是大佬推文，请保留核心主体如“奥尔特曼称…”、“OpenAI发布…”）",
      "summary_cn": "1到2句精炼中文摘要，包含关键数字、公司、模型名或政策细节",
      "category": "必须是 AI圈 | 显卡芯片 | 美股政策 | 巨头财报 | 科技前沿 之一",
      "impact_level": "high | medium | low（对美股科技/半导体板块影响越大越高）",
      "sentiment": "利好 | 利空 | 中性 | 关注",
      "signal_type": "仅当输入 track 为 social 时必填：必须是 官方发布 | 高管表态 | 前瞻暗示 之一；当 track 为 news 时留空字符串",
      "tickers": ["受影响美股代码如 NVDA, AMD, TSM, MSFT, GOOGL, META, TSLA, AMZN"],
      "impact_reason": "一句话说明为什么会影响相关美股或大盘",
      "excerpt_cn": "如果输入包含较长正文 content，请提炼为 2 到 4 句精炼中文要点；否则留空字符串",
      "duplicate_of": null
    }
  ]
}

规则：
1. 若某两条明显是同一件事的重复报道（仅在同一 track 内合并，不要把 social 与 news 互相合并），将较晚/信息较少那条的 duplicate_of 设为较早那条的 id；否则设为 null。
2. display_title 务必简洁、客观、信息密度高，例如：“美国众议院通过AI芯片出口限制法案”、“英伟达发布新一代Blackwell Ultra机柜”、“OpenAI发布新一代推理模型API降价50%”。
3. 对 track == "social" 的大佬信号，严控 impact_level == "high" 的门槛（破格升级机制）：只有**重磅新模型/产品正式发布、重大算力/芯片合作、重大资本开支/融资/定价变化或足以直接影响美股科技股走势的核心官方公告**才判为 "high"；常规日常评论、小功能更新、情绪互动或泛泛前瞻一律判为 "medium" 或 "low"。
4. 严禁编造输入中不存在的数字或事实；只输出合法 JSON，不要输出任何额外解释。
5. 每一条的 display_title、summary_cn、impact_reason 都必须使用简体中文，严禁直接照抄英文原标题。
"""


def _extract_json_block(text: str) -> Optional[Dict]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except Exception:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except Exception:
                return None
    return None


def _parse_usage(data: Dict[str, Any]) -> Dict[str, int]:
    u = data.get("usage") or {}
    prompt_t = int(u.get("prompt_tokens") or 0)
    completion_t = int(u.get("completion_tokens") or 0)
    total_t = int(u.get("total_tokens") or (prompt_t + completion_t))
    cache_hit = int(
        u.get("prompt_cache_hit_tokens")
        or (u.get("prompt_tokens_details") or {}).get("cached_tokens")
        or 0
    )
    return {
        "prompt_tokens": prompt_t,
        "completion_tokens": completion_t,
        "total_tokens": total_t,
        "cache_hit_tokens": cache_hit,
    }


def _call_batch(
    cfg: LLMConfig,
    batch: List[ProcessedEvent],
    proxy: Optional[str],
) -> Tuple[Optional[List[Dict]], str, Dict[str, int]]:
    empty_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "cache_hit_tokens": 0}
    payload_items = []
    for ev in batch:
        excerpt = ev.scraped_excerpt[:900] if ev.scraped_excerpt else ev.summary_original[:500]
        item_obj: Dict[str, Any] = {
            "id": ev.id,
            "track": ev.track,
            "time_bjt": ev.time_hhmm,
            "source": ev.primary_source,
            "title": ev.title_original,
            "content": excerpt,
            "hint_tickers": ev.tickers,
            "hint_category": ev.category,
        }
        if ev.track == "social":
            item_obj["author_handle"] = ev.author_handle
            item_obj["hint_signal_type"] = ev.signal_type
        payload_items.append(item_obj)

    body: Dict[str, Any] = {
        "model": cfg.model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": "请处理以下美股 AI / 显卡 / 科技情报并仅返回 JSON：\n"
                + json.dumps(payload_items, ensure_ascii=False),
            },
        ],
    }

    if cfg.provider in ("deepseek", "openai"):
        body["response_format"] = {"type": "json_object"}

    headers = {
        "Authorization": f"Bearer {cfg.api_key}",
        "Content-Type": "application/json",
    }

    def _do_post(use_proxy: Optional[str]) -> Tuple[Optional[List[Dict]], str, Dict[str, int]]:
        with httpx.Client(proxy=use_proxy, timeout=75.0) as client:
            resp = client.post(f"{cfg.base_url}/chat/completions", headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
        usage = _parse_usage(data)
        content = data["choices"][0]["message"]["content"]
        parsed = _extract_json_block(content)
        if not parsed or not isinstance(parsed.get("events"), list):
            return None, "模型返回内容无法解析为合法 JSON", usage
        return parsed["events"], "", usage

    try:
        # DeepSeek 国内直连通常更快，优先直连；失败再走代理；Gemini 等海外接口走系统代理
        primary_proxy = None if cfg.provider == "deepseek" else proxy
        return _do_post(primary_proxy)
    except Exception as exc:
        if cfg.provider == "deepseek" and proxy:
            try:
                return _do_post(proxy)
            except Exception as exc2:
                return None, str(exc2)[:200], empty_usage
        return None, str(exc)[:200], empty_usage


def _empty_usage_dict(cached_hits: int, newly_analyzed: int, duration_sec: float, note: str = "") -> Dict[str, Any]:
    return {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "cache_hit_tokens": 0,
        "est_cost_cny": 0.0,
        "est_cost_usd": 0.0,
        "off_peak": False,
        "pricing_note": note,
        "cached_hits": cached_hits,
        "newly_analyzed": newly_analyzed,
        "duration_sec": round(duration_sec, 2),
    }


def analyze_events(
    events: List[ProcessedEvent],
    disable_llm: bool = False,
    batch_size: int = 15,
    provider_override: Optional[str] = None,
    skip_cached: bool = True,
) -> Tuple[List[ProcessedEvent], str, str, List[str], Dict[str, Any]]:
    """
    返回: (处理后事件列表, analysis_mode, model_label, warnings, usage_dict)
    analysis_mode: "deepseek" | "gemini" | "openai" | "rule_engine"
    """
    t0 = time.perf_counter()
    if not events:
        return events, "rule_engine", "无事件", [], _empty_usage_dict(0, 0, 0.0, "无新增事件")

    cached_events = [ev for ev in events if ev.from_cache] if skip_cached else []
    to_analyze = [ev for ev in events if not ev.from_cache] if skip_cached else list(events)

    if disable_llm:
        tr_cnt = translate_events_to_chinese(to_analyze) if to_analyze else 0
        dur = time.perf_counter() - t0
        return (
            events,
            "rule_engine",
            f"规则引擎 + 自动中文翻译（新译 {tr_cnt} / 缓存 {len(cached_events)}）",
            [],
            _empty_usage_dict(len(cached_events), len(to_analyze), dur, "未启用大模型，费用为 0"),
        )

    cfg = get_llm_config(provider_override=provider_override)
    if cfg is None:
        tr_cnt = translate_events_to_chinese(to_analyze) if to_analyze else 0
        dur = time.perf_counter() - t0
        label = (
            f"规则引擎 + 自动中文翻译（未配置 {provider_override} Key）"
            if provider_override
            else f"规则引擎 + 自动中文翻译（新译 {tr_cnt} / 缓存 {len(cached_events)}）"
        )
        return (
            events,
            "rule_engine",
            label,
            [],
            _empty_usage_dict(len(cached_events), len(to_analyze), dur, "未配置 API Key，费用为 0"),
        )

    # 全部命中增量缓存：直接跳过 LLM 调用，零费用！
    if not to_analyze:
        dur = time.perf_counter() - t0
        return (
            events,
            cfg.provider,
            f"{cfg.provider} / {cfg.model}",
            [],
            _empty_usage_dict(
                len(cached_events),
                0,
                dur,
                "全部命中增量缓存，本次 0 Token 消耗",
            ),
        )

    proxy = detect_proxy()
    ev_map = {ev.id: ev for ev in events}
    duplicate_ids = set()
    warnings: List[str] = []
    success_batches = 0

    total_prompt = 0
    total_completion = 0
    total_tokens = 0
    total_cache_hit = 0

    for i in range(0, len(to_analyze), batch_size):
        batch = to_analyze[i : i + batch_size]
        res, err, bu = _call_batch(cfg, batch, proxy)
        total_prompt += bu["prompt_tokens"]
        total_completion += bu["completion_tokens"]
        total_tokens += bu["total_tokens"]
        total_cache_hit += bu["cache_hit_tokens"]

        if res is None:
            warnings.append(f"批次 {i // batch_size + 1} 调用 {cfg.provider} 失败，已回退规则模式：{err}")
            # 遇 401/402/403 计费或鉴权致命错误时立即中止该通道后续批次
            if any(code in err for code in ("402", "401", "403", "Payment Required", "Unauthorized")):
                break
            continue
        success_batches += 1
        for item in res:
            if not isinstance(item, dict):
                continue
            eid = str(item.get("id", "")).strip()
            target = ev_map.get(eid)
            if target is None:
                continue
            dup_of = item.get("duplicate_of")
            if dup_of and dup_of in ev_map and dup_of != eid and ev_map[dup_of].track == target.track:
                parent = ev_map[dup_of]
                existing_urls = {s["url"] for s in parent.related_sources}
                for src_ref in target.related_sources:
                    if src_ref["url"] not in existing_urls:
                        parent.related_sources.append(src_ref)
                duplicate_ids.add(eid)
                continue

            if item.get("display_title"):
                target.display_title = str(item["display_title"]).strip()
            if item.get("summary_cn"):
                target.summary_cn = str(item["summary_cn"]).strip()
            # 兜底：若模型偶发漏翻 display_title 但给出了中文摘要，提取首句避免界面混入英文长标题
            if not is_mostly_chinese(target.display_title) and is_mostly_chinese(target.summary_cn):
                first_cn = re.split(r"[。！？!?；;]", target.summary_cn, maxsplit=1)[0].strip()
                if first_cn and is_mostly_chinese(first_cn):
                    target.display_title = first_cn[:36]
            cat = str(item.get("category", "")).strip()
            if cat in _VALID_CATEGORIES:
                target.category = cat
            lvl = str(item.get("impact_level", "")).strip().lower()
            if lvl in _VALID_LEVELS:
                target.impact_level = lvl
            senti = str(item.get("sentiment", "")).strip()
            if senti in _VALID_SENTIMENTS:
                target.sentiment = senti
            if target.track == "social":
                sig = str(item.get("signal_type", "")).strip()
                if sig in _VALID_SIGNAL_TYPES:
                    target.signal_type = sig
                elif not target.signal_type:
                    target.signal_type = "高管表态"
            else:
                target.signal_type = ""
            tks = item.get("tickers")
            if isinstance(tks, list):
                cleaned_tks = [str(t).strip().upper() for t in tks if str(t).strip()]
                if cleaned_tks:
                    target.tickers = list(dict.fromkeys(cleaned_tks))[:6]
            if item.get("impact_reason"):
                target.impact_reason = str(item["impact_reason"]).strip()
            if item.get("excerpt_cn") and target.scraped_excerpt:
                target.scraped_excerpt = str(item["excerpt_cn"]).strip()
            target.llm_processed = is_mostly_chinese(target.display_title)

    final_events = [ev for ev in events if ev.id not in duplicate_ids]

    # 主通道完全失败且非显式 A/B 对比时，自动故障切换至另一已配置的大模型通道
    if success_batches == 0 and provider_override is None:
        alt_provider = "deepseek" if cfg.provider == "gemini" else ("gemini" if cfg.provider == "deepseek" else None)
        if alt_provider and get_llm_config(provider_override=alt_provider) is not None:
            alt_events, alt_mode, alt_label, alt_warnings, alt_usage = analyze_events(
                events,
                disable_llm=False,
                batch_size=batch_size,
                provider_override=alt_provider,
                skip_cached=skip_cached,
            )
            if alt_mode == alt_provider:
                note = f"{cfg.provider} 调用失败，已自动切换至备用引擎 {alt_provider}"
                return alt_events, alt_mode, f"{alt_label}（备用切换）", [note, *alt_warnings], alt_usage

    # 若全部回退到规则模式：先复用 rule_engine 翻译缓存，避免重复消耗免费翻译额度
    untranslated = [ev for ev in final_events if not ev.from_cache and not ev.llm_processed]
    if untranslated:
        if success_batches == 0:
            r_keys = [canonicalize_url(ev.primary_url) for ev in untranslated if ev.primary_url]
            r_cache = load_cached_events(r_keys, "rule_engine")
            still_need = []
            for ev in untranslated:
                hit = r_cache.get(canonicalize_url(ev.primary_url))
                if hit and hit.get("display_title"):
                    ev.display_title = hit["display_title"]
                    ev.summary_cn = hit.get("summary_cn") or ev.summary_cn
                    if hit.get("scraped_excerpt"):
                        ev.scraped_excerpt = hit["scraped_excerpt"]
                        ev.enriched_by_scrapling = bool(hit.get("enriched_by_scrapling"))
                else:
                    still_need.append(ev)
            untranslated = still_need
        if untranslated:
            translate_events_to_chinese(untranslated)

    cost = estimate_cost(cfg.provider, cfg.model, total_prompt, total_completion, total_cache_hit)
    dur = time.perf_counter() - t0
    usage_dict = {
        "prompt_tokens": total_prompt,
        "completion_tokens": total_completion,
        "total_tokens": total_tokens,
        "cache_hit_tokens": total_cache_hit,
        "est_cost_cny": cost["est_cost_cny"],
        "est_cost_usd": cost["est_cost_usd"],
        "off_peak": cost["off_peak"],
        "pricing_note": cost["pricing_note"],
        "cached_hits": len(cached_events),
        "newly_analyzed": len(to_analyze),
        "duration_sec": round(dur, 2),
    }

    if success_batches == 0:
        return (
            final_events,
            "rule_engine",
            f"规则引擎 + 自动中文翻译（{cfg.provider} 调用失败已回退）",
            warnings,
            usage_dict,
        )
    return final_events, cfg.provider, f"{cfg.provider} / {cfg.model}", warnings, usage_dict
