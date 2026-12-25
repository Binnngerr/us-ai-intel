from __future__ import annotations

import base64
import hashlib
import hmac
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx

from .config import BJT, detect_proxy, get_feishu_config, get_timeline_url
from .processor import canonicalize_url
from .storage import load_pushed_keys, mark_events_pushed

_OFFICIAL_SOURCES = {"SEC EDGAR", "Federal Reserve"}
_IMPACT_LABELS = {
    "high": "仅高影响 + SEC/美联储（推荐）",
    "medium": "中高影响以上",
    "all": "全部精选事件",
}


def gen_feishu_sign(secret: str, timestamp: Optional[str] = None) -> Tuple[str, str]:
    """按飞书自定义机器人规范生成 HMAC-SHA256 签名（对空字节计算摘要，key 为 timestamp + '\\n' + secret）。"""
    ts = str(timestamp) if timestamp is not None else str(int(time.time()))
    string_to_sign = f"{ts}\n{secret}"
    digest = hmac.new(string_to_sign.encode("utf-8"), b"", digestmod=hashlib.sha256).digest()
    sign = base64.b64encode(digest).decode("utf-8")
    return ts, sign


def _friendly_feishu_error(code: Any, msg: str) -> str:
    msg_str = str(msg or "").strip()
    if str(code) == "19021" or "sign match fail" in msg_str.lower():
        return f"飞书签名校验失败（code={code}）：请检查 Secret 是否填写正确，以及电脑系统时间是否准确。原始信息：{msg_str}"
    if "keyword" in msg_str.lower() or "关键词" in msg_str:
        return f"飞书关键词校验未通过（code={code}）：建议关闭自定义关键词限制，或在机器人设置中改用签名校验。原始信息：{msg_str}"
    if "token" in msg_str.lower() or "hook" in msg_str.lower():
        return f"飞书 Webhook 地址无效或已停用（code={code}）：请重新从群机器人面板复制。原始信息：{msg_str}"
    return f"飞书返回错误（code={code}）：{msg_str or '未知错误'}"


def _post_feishu(webhook_url: str, body: Dict[str, Any], secret: str = "") -> Dict[str, Any]:
    url = (webhook_url or "").strip()
    if not url.startswith(("http://", "https://")):
        return {"ok": False, "message": "Webhook 地址格式不正确，必须以 http:// 或 https:// 开头。"}

    req_body = dict(body)
    sec = (secret or "").strip()
    if sec:
        ts, sign = gen_feishu_sign(sec)
        req_body["timestamp"] = ts
        req_body["sign"] = sign

    def _do_post(proxy: Optional[str]) -> httpx.Response:
        kwargs: Dict[str, Any] = {"timeout": 15.0, "trust_env": False}
        if proxy:
            kwargs["proxy"] = proxy
        with httpx.Client(**kwargs) as client:
            return client.post(url, json=req_body, headers={"Content-Type": "application/json; charset=utf-8"})

    try:
        try:
            resp = _do_post(proxy=None)
        except httpx.RequestError:
            proxy = detect_proxy()
            if not proxy:
                raise
            resp = _do_post(proxy=proxy)
    except Exception as exc:
        return {"ok": False, "message": f"连接飞书接口失败：{str(exc)[:180]}"}

    try:
        data = resp.json()
    except Exception:
        data = {}

    if resp.status_code != 200:
        err_msg = data.get("msg") or data.get("StatusMessage") or resp.text[:160]
        return {"ok": False, "message": f"飞书接口 HTTP {resp.status_code}：{err_msg}"}

    code = data.get("code")
    status_code = data.get("StatusCode")
    if code == 0 or status_code == 0:
        return {"ok": True, "message": "发送成功", "data": data}

    err_code = code if code is not None else status_code
    err_msg = data.get("msg") or data.get("StatusMessage") or str(data)[:160]
    return {"ok": False, "message": _friendly_feishu_error(err_code, err_msg)}


def _event_key(ev: Dict[str, Any]) -> str:
    url = str(ev.get("primary_url") or "").strip()
    ck = canonicalize_url(url) if url else ""
    return ck or str(ev.get("id") or "").strip()


def _event_qualifies(ev: Dict[str, Any], min_impact: str) -> bool:
    # 社媒大佬信号仅允许破格升级的 high 级重磅动态触发手机推送，防刷屏
    if str(ev.get("track") or "news") == "social":
        return str(ev.get("impact_level") or "").strip().lower() == "high"
    if str(ev.get("primary_source") or "").strip() in _OFFICIAL_SOURCES:
        return True
    lvl = str(ev.get("impact_level") or "").strip().lower()
    if min_impact == "all":
        return True
    if min_impact == "medium":
        return lvl in ("high", "medium")
    return lvl == "high"


def _event_style(ev: Dict[str, Any]) -> Tuple[str, str]:
    src = str(ev.get("primary_source") or "").strip()
    sentiment = str(ev.get("sentiment") or "").strip()
    if src in _OFFICIAL_SOURCES:
        return "🏛️", "orange"
    if sentiment == "利好":
        return "🟢", "green"
    if sentiment == "利空":
        return "🔴", "red"
    if sentiment == "关注":
        return "⚡", "orange"
    return "🔵", "blue"


def build_test_card(
    model_label: str,
    poll_interval: int,
    min_impact: str,
    timeline_url: str = "",
) -> Dict[str, Any]:
    now_str = datetime.now(BJT).strftime("%Y-%m-%d %H:%M:%S")
    impact_text = _IMPACT_LABELS.get(min_impact, min_impact)
    poll_text = f"每 {poll_interval} 分钟增量扫描" if poll_interval > 0 else "已关闭自动轮询（仅手动刷新）"
    engine_text = model_label or "规则引擎 / 尚未运行采集"
    tl_line = f"**完整时间轴地址：**{timeline_url}\n" if timeline_url.startswith(("http://", "https://")) else ""
    elements: List[Dict[str, Any]] = [
        {
            "tag": "div",
            "text": {
                "tag": "lark_md",
                "content": (
                    f"**测试时间（北京时间）：**{now_str}\n"
                    f"**当前分析引擎：**{engine_text}\n"
                    f"**后台轮询频率：**{poll_text}\n"
                    f"**推送重要度门槛：**{impact_text}\n"
                    f"{tl_line}\n"
                    "后续只要有新增达标情报（或 SEC / 美联储官方公告），就会直接弹到你的手机飞书里；同一条新闻会自动去重，超过 3 条会自动合并成速览卡片防刷屏。"
                ),
            },
        }
    ]
    if timeline_url.startswith(("http://", "https://")):
        elements.append(
            {
                "tag": "action",
                "actions": [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": "🌐 打开完整时间轴 ↗"},
                        "type": "primary",
                        "url": timeline_url,
                    }
                ],
            }
        )
    return {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": "🔔 美股 AI 情报站 · 飞书推送测试成功"},
                "template": "green",
            },
            "elements": elements,
        },
    }


def build_single_event_card(ev: Dict[str, Any], timeline_url: str = "") -> Dict[str, Any]:
    emoji, template = _event_style(ev)
    sentiment = str(ev.get("sentiment") or "中性")
    category = str(ev.get("category") or "科技前沿")
    title = str(ev.get("display_title") or ev.get("title_original") or "未命名情报").strip()
    short_title = title if len(title) <= 68 else title[:67] + "…"
    is_social = str(ev.get("track") or "news") == "social"
    prefix_tag = f"大佬直发·{ev.get('signal_type') or '官方发布'}" if is_social else f"{sentiment} · {category}"
    header_text = f"{emoji} [{prefix_tag}] {short_title}"

    time_str = f"{ev.get('date_bjt') or ''} {ev.get('time_hhmm') or ''}".strip()
    source = str(ev.get("primary_source") or "公开信源")
    tickers = [str(t).strip() for t in (ev.get("tickers") or []) if str(t).strip()]
    tickers_md = " ".join(f"`{t}`" for t in tickers) if tickers else "无特定标的"
    summary = str(ev.get("summary_cn") or "").strip()[:360]
    impact_reason = str(ev.get("impact_reason") or "").strip()[:260]
    primary_url = str(ev.get("primary_url") or "").strip()

    lines = [
        f"**时间：**{time_str}（北京时间） ｜ **来源：**{source}",
        f"**关联美股：**{tickers_md}",
    ]
    if summary:
        lines.append(f"**核心摘要：**{summary}")
    if impact_reason:
        lines.append(f"**美股影响：**{impact_reason}")

    elements: List[Dict[str, Any]] = [
        {"tag": "div", "text": {"tag": "lark_md", "content": "\n".join(lines)}}
    ]
    actions: List[Dict[str, Any]] = []
    if primary_url.startswith(("http://", "https://")):
        actions.append(
            {
                "tag": "button",
                "text": {"tag": "plain_text", "content": "查看原文 ↗"},
                "type": "primary",
                "url": primary_url,
            }
        )
    if timeline_url.startswith(("http://", "https://")):
        actions.append(
            {
                "tag": "button",
                "text": {"tag": "plain_text", "content": "🌐 完整时间轴"},
                "type": "default",
                "url": timeline_url,
            }
        )
    if actions:
        elements.append({"tag": "action", "actions": actions})

    return {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": header_text},
                "template": template,
            },
            "elements": elements,
        },
    }


def build_digest_card(
    events: List[Dict[str, Any]],
    label_date: str,
    total_matching: int,
    title_prefix: str = "美股 AI 重点情报速览",
    timeline_url: str = "",
) -> Dict[str, Any]:
    lines: List[str] = []
    for ev in events:
        emoji, _ = _event_style(ev)
        hhmm = str(ev.get("time_hhmm") or "--:--")
        category = str(ev.get("category") or "科技前沿")
        sentiment = str(ev.get("sentiment") or "中性")
        title = str(ev.get("display_title") or ev.get("title_original") or "未命名情报").strip()
        url = str(ev.get("primary_url") or "").strip()
        title_md = f"[{title}]({url})" if url.startswith(("http://", "https://")) else title

        tickers = [str(t).strip() for t in (ev.get("tickers") or []) if str(t).strip()][:5]
        tk_suffix = f"  " + " ".join(f"`{t}`" for t in tickers) if tickers else ""
        note = str(ev.get("impact_reason") or ev.get("summary_cn") or "").replace("\n", " ").strip()
        if len(note) > 90:
            note = note[:89] + "…"
        promo = "【大佬直发】" if str(ev.get("track") or "news") == "social" else ""
        entry = f"{emoji} **{hhmm}** [{category}·{sentiment}] {promo}{title_md}{tk_suffix}"
        if note:
            entry += f"\n> {note}"
        lines.append(entry)

    note_text = f"本批共命中 {total_matching} 条重点情报"
    if total_matching > len(events):
        note_text += f"，卡片展示精选前 {len(events)} 条（完整时间轴可在网页查看）"
    note_text += " · 北京时间 (UTC+8)"

    elements: List[Dict[str, Any]] = [
        {"tag": "div", "text": {"tag": "lark_md", "content": "\n\n".join(lines)}},
    ]
    if timeline_url.startswith(("http://", "https://")):
        elements.append(
            {
                "tag": "action",
                "actions": [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": "🌐 打开完整暗黑时间轴 ↗"},
                        "type": "primary",
                        "url": timeline_url,
                    }
                ],
            }
        )
    elements.extend(
        [
            {"tag": "hr"},
            {"tag": "note", "elements": [{"tag": "plain_text", "content": note_text}]},
        ]
    )

    return {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {
                    "tag": "plain_text",
                    "content": f"📊 {title_prefix}（{label_date} · {len(events)} 条）",
                },
                "template": "blue",
            },
            "elements": elements,
        },
    }


def send_feishu_test(
    webhook_url: Optional[str] = None,
    secret: Optional[str] = None,
    model_label: str = "",
    poll_interval: int = 15,
    min_impact: Optional[str] = None,
    timeline_url: Optional[str] = None,
) -> Dict[str, Any]:
    cfg = get_feishu_config()
    target_url = (webhook_url or "").strip() or cfg.webhook_url
    target_secret = (secret or "").strip() if secret is not None else cfg.secret
    # 如果前端只传了空字符串且与已保存配置相同场景，回退使用已保存 secret
    if not target_secret and not (webhook_url or "").strip():
        target_secret = cfg.secret
    elif not target_secret and (webhook_url or "").strip() == cfg.webhook_url:
        target_secret = cfg.secret

    if not target_url:
        return {"ok": False, "message": "请先填入飞书自定义机器人的 Webhook 地址"}

    impact = (min_impact or cfg.min_impact or "high").strip().lower()
    if impact not in ("high", "medium", "all"):
        impact = "high"

    tl_url = (timeline_url or "").strip() or get_timeline_url()
    card = build_test_card(
        model_label=model_label,
        poll_interval=poll_interval,
        min_impact=impact,
        timeline_url=tl_url,
    )
    res = _post_feishu(target_url, card, secret=target_secret)
    if res["ok"]:
        return {"ok": True, "message": "测试卡片已发送到飞书群！快看看手机有没有弹通知。"}
    return {"ok": False, "message": res["message"]}


def push_events_to_feishu(
    payload: Dict[str, Any],
    force_digest: bool = False,
    max_items: Optional[int] = None,
) -> Dict[str, Any]:
    cfg = get_feishu_config()
    if not cfg.webhook_url or (not force_digest and not cfg.enabled):
        return {
            "enabled": False,
            "attempted": False,
            "ok": True,
            "pushed_count": 0,
            "skipped_count": 0,
            "mode": "disabled",
            "message": "飞书推送未开启",
        }

    all_events = list(payload.get("events") or [])
    if not all_events:
        return {
            "enabled": cfg.enabled,
            "attempted": False,
            "ok": True,
            "pushed_count": 0,
            "skipped_count": 0,
            "mode": "empty",
            "message": "当前没有可推送的情报事件",
        }

    label_date = str(payload.get("label_date") or datetime.now(BJT).strftime("%Y-%m-%d"))
    tl_url = get_timeline_url()
    qualifying = [ev for ev in all_events if _event_qualifies(ev, cfg.min_impact)]

    if force_digest:
        pool = qualifying
        if not pool:
            pool = sorted(all_events, key=lambda e: float(e.get("score") or 0.0), reverse=True)[:5]
        pool_sorted = sorted(
            pool,
            key=lambda e: (
                1 if str(e.get("impact_level") or "") == "high" else 0,
                1 if str(e.get("primary_source") or "") in _OFFICIAL_SOURCES else 0,
                str(e.get("published_iso") or ""),
            ),
            reverse=True,
        )
        limit = max_items if max_items is not None else min(cfg.max_per_run, 8)
        selected = pool_sorted[: max(1, limit)]
        card = build_digest_card(
            selected,
            label_date=label_date,
            total_matching=len(pool),
            title_prefix="美股 AI 今日重点快讯",
            timeline_url=tl_url,
        )
        res = _post_feishu(cfg.webhook_url, card, secret=cfg.secret)
        if not res["ok"]:
            return {
                "enabled": cfg.enabled,
                "attempted": True,
                "ok": False,
                "pushed_count": 0,
                "skipped_count": 0,
                "mode": "digest",
                "message": res["message"],
            }
        mark_events_pushed(
            [(_event_key(ev), str(ev.get("display_title") or ev.get("title_original") or "")) for ev in selected],
            channel="feishu",
        )
        return {
            "enabled": cfg.enabled,
            "attempted": True,
            "ok": True,
            "pushed_count": len(selected),
            "skipped_count": 0,
            "mode": "digest",
            "message": f"已发送今日重点速览卡（含 {len(selected)} 条）到飞书！",
        }

    # 自动增量推送模式
    keys = [_event_key(ev) for ev in qualifying]
    pushed_keys = load_pushed_keys(keys, channel="feishu")
    new_events = [ev for ev in qualifying if _event_key(ev) and _event_key(ev) not in pushed_keys]
    skipped_count = len(qualifying) - len(new_events)

    if not new_events:
        return {
            "enabled": True,
            "attempted": False,
            "ok": True,
            "pushed_count": 0,
            "skipped_count": skipped_count,
            "mode": "none",
            "message": f"无新增达标消息（已去重跳过 {skipped_count} 条）",
        }

    # 1~3 条：逐条发送彩色卡片；超过 3 条：自动合并为 1 张速览卡片防刷屏
    if len(new_events) <= 3:
        ordered = sorted(new_events, key=lambda e: str(e.get("published_iso") or ""))
        sent = 0
        errors: List[str] = []
        for idx, ev in enumerate(ordered):
            card = build_single_event_card(ev, timeline_url=tl_url)
            res = _post_feishu(cfg.webhook_url, card, secret=cfg.secret)
            if res["ok"]:
                mark_events_pushed(
                    [(_event_key(ev), str(ev.get("display_title") or ev.get("title_original") or ""))],
                    channel="feishu",
                )
                sent += 1
            else:
                errors.append(res["message"])
            if idx < len(ordered) - 1:
                time.sleep(0.3)

        if errors and sent == 0:
            return {
                "enabled": True,
                "attempted": True,
                "ok": False,
                "pushed_count": 0,
                "skipped_count": skipped_count,
                "mode": "single",
                "message": errors[0],
            }
        msg = f"已推送 {sent} 条新重点情报到飞书"
        if errors:
            msg += f"（{len(errors)} 条失败：{errors[0]}）"
        return {
            "enabled": True,
            "attempted": True,
            "ok": len(errors) == 0,
            "pushed_count": sent,
            "skipped_count": skipped_count,
            "mode": "single",
            "message": msg,
        }

    ranked = sorted(
        new_events,
        key=lambda e: (
            1 if str(e.get("impact_level") or "") == "high" else 0,
            1 if str(e.get("primary_source") or "") in _OFFICIAL_SOURCES else 0,
            str(e.get("published_iso") or ""),
        ),
        reverse=True,
    )
    selected = ranked[: cfg.max_per_run]
    card = build_digest_card(
        selected,
        label_date=label_date,
        total_matching=len(new_events),
        timeline_url=tl_url,
    )
    res = _post_feishu(cfg.webhook_url, card, secret=cfg.secret)
    if not res["ok"]:
        return {
            "enabled": True,
            "attempted": True,
            "ok": False,
            "pushed_count": 0,
            "skipped_count": skipped_count,
            "mode": "digest",
            "message": res["message"],
        }

    # 成功后将本轮所有新增达标条目都标记为已推送，防止剩余积压条目下一轮再次涌出
    mark_events_pushed(
        [(_event_key(ev), str(ev.get("display_title") or ev.get("title_original") or "")) for ev in new_events],
        channel="feishu",
    )
    return {
        "enabled": True,
        "attempted": True,
        "ok": True,
        "pushed_count": len(selected),
        "skipped_count": skipped_count,
        "mode": "digest",
        "message": f"已合并推送 {len(selected)} 条新重点情报（本轮共 {len(new_events)} 条达标已去重）",
    }
