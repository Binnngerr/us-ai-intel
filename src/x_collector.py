from __future__ import annotations

import hashlib
import html
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import feedparser
import httpx

from .config import BJT, DATA_DIR, detect_proxy, ensure_dirs, get_x_config
from .sources import X_ACCOUNT_MAP, X_TRACKED_ACCOUNTS

_X_WEB_BEARER = (
    "AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs%3D"
    "1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"
)
_CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_LIST_CACHE_PATH = DATA_DIR / "x_list_cache.json"
_FALLBACK_CACHE_PATH = DATA_DIR / "x_fallback_cache.json"
_MIRRORS_CACHE_PATH = DATA_DIR / "x_mirrors_cache.json"

# 预置可用公共镜像 + 动态从 status.d420.de 发现补充
_DEFAULT_NITTER_MIRRORS = [
    "https://nitter.mizuki.st",
    "https://xcopy.uk",
    "https://nitter.tiekoetter.com",
    "https://nitter.net",
]
_DEFAULT_RSSHUB_MIRRORS = [
    "https://rsshub.ktachibana.party",
    "https://rsshub.rssforever.com",
]
_KNOWN_LIST_QUERY_IDS = [
    "2TemHOWnunUikJBhfnlXBQ",
    "v2c0G9W_K7sD1k7uG7oT0A",
    "HjsWc-nwwHKYwHenbjd-IQ",
]

_TAG_RE = re.compile(r"<[^>]+>")
_BLOCKQUOTE_RE = re.compile(r"<blockquote\b[^>]*>.*?</blockquote>", re.IGNORECASE | re.DOTALL)
_WS_RE = re.compile(r"\s+")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_TWEET_ID_RE = re.compile(r"/status(?:es)?/(\d+)")

# 本地 0-Token 防刷屏与防造谣过滤规则
_RT_PREFIX_RE = re.compile(r"^(?:rt\s+@|rt\s+by\s+@)", re.IGNORECASE)
_REPLY_PREFIX_RE = re.compile(r"^(?:r\s+to\s+@|re\s+@|@)", re.IGNORECASE)
_ELON_TECH_WHITELIST = re.compile(
    r"\b(ai|grok|xai|gpu|gpus|nvidia|nvda|chip|chips|colossus|tesla|tsla|fsd|optimus|datacenter|data\s+center)\b",
    re.IGNORECASE,
)

# 启发式信号类型初判（后续大模型会做更精准归类）
_LAUNCH_WORDS_RE = re.compile(
    r"\b(introducing|announcing|launching|releasing|released|now available|rolling out|shipping|"
    r"open[- ]?source|open[- ]?weights|we(?:'re| are) launching|available today|new model|api)\b",
    re.IGNORECASE,
)
_TEASER_WORDS_RE = re.compile(
    r"\b(soon|coming soon|stay tuned|tomorrow|next week|this week|preview|sneak peek|cooking|"
    r"working on|can'?t wait|teaser|something big|early look|roadmap)\b",
    re.IGNORECASE,
)


def _clean_text(text: str, max_len: int = 900) -> str:
    if not text:
        return ""
    unescaped = html.unescape(text)
    stripped = _TAG_RE.sub(" ", unescaped)
    return _WS_RE.sub(" ", stripped).strip()[:max_len]


def _canonical_x_url(raw_url: str, handle: str, tweet_id: str = "") -> str:
    tid = tweet_id.strip()
    if not tid and raw_url:
        m = _TWEET_ID_RE.search(raw_url)
        if m:
            tid = m.group(1)
    if tid:
        return f"https://x.com/{handle}/status/{tid}"
    return (raw_url or f"https://x.com/{handle}").strip()


def filter_x_post(
    handle: str,
    text: str,
    is_retweet: bool = False,
    is_reply: bool = False,
) -> Tuple[bool, str]:
    """
    本地防刷屏与防造谣过滤（送 DeepSeek 之前执行，0 Token 消耗）：
    1. 严格白名单：仅允许 14 个官方号与创始人/高管本人号，禁第三方爆料号；
    2. 丢弃 RT @ 纯转发、@ 普通对话回复（含 Nitter 的 RT by / R to）；
    3. 丢弃去除链接与 @提及后不足 25 字符的短感叹句（如 Wow / True / Congrats）；
    4. 对 @elonmusk 单独启用科技白名单，过滤政治/梗图/无关闲聊。
    """
    norm_handle = (handle or "").lstrip("@").strip()
    if norm_handle.lower() not in X_ACCOUNT_MAP:
        return False, "non_whitelisted_account"

    cleaned = _clean_text(text, max_len=1200)
    if not cleaned:
        return False, "empty"

    if is_retweet or _RT_PREFIX_RE.match(cleaned):
        return False, "retweet"

    if is_reply or _REPLY_PREFIX_RE.match(cleaned):
        return False, "reply"

    # 剥离 URL 和 @mention 之后检查实质正文长度
    core_text = _URL_RE.sub(" ", cleaned)
    core_text = re.sub(r"@\w+", " ", core_text)
    core_text = _WS_RE.sub(" ", core_text).strip()
    if len(core_text) < 25:
        return False, "too_short"

    if norm_handle.lower() == "elonmusk":
        if not _ELON_TECH_WHITELIST.search(core_text):
            return False, "elon_off_topic"

    return True, ""


def infer_signal_type(handle: str, text: str) -> str:
    acc = X_ACCOUNT_MAP.get(handle.lstrip("@").lower()) or {}
    role = acc.get("role", "executive")
    if _TEASER_WORDS_RE.search(text) and not _LAUNCH_WORDS_RE.search(text):
        return "前瞻暗示"
    if role == "official":
        return "官方发布"
    if _LAUNCH_WORDS_RE.search(text):
        return "官方发布"
    return "高管表态"


def _parse_x_time(val: Any) -> Optional[datetime]:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        try:
            ts = float(val) / 1000.0 if float(val) > 10_000_000_000 else float(val)
            return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(BJT)
        except Exception:
            return None
    s = str(val).strip()
    if not s:
        return None
    # Twitter/X created_at 格式: "Wed Dec 24 18:10:05 +0000 2026"
    for fmt in ("%a %b %d %H:%M:%S %z %Y",):
        try:
            return datetime.strptime(s, fmt).astimezone(BJT)
        except Exception:
            pass
    try:
        dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(BJT)
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(BJT)
    except Exception:
        return None


def _read_json_cache(path: Path) -> Optional[Dict[str, Any]]:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return None


def _write_json_cache(path: Path, data: Dict[str, Any]) -> None:
    try:
        ensure_dirs()
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


# ==============================================================================
# 通道 1：主通道 —— 小号 Cookie + X List 时间线（默认每 30 分钟仅请求 1 次）
# ==============================================================================

def _extract_graphql_tweets(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """递归解析 X GraphQL ListLatestTweetsTimeline 返回的推文对象。"""
    tweets: List[Dict[str, Any]] = []
    seen_ids = set()

    def _walk(node: Any) -> None:
        if isinstance(node, list):
            for x in node:
                _walk(x)
            return
        if not isinstance(node, dict):
            return

        # 识别 tweet result 节点
        if "legacy" in node and "core" in node and isinstance(node.get("legacy"), dict):
            legacy = node["legacy"]
            tid = str(legacy.get("id_str") or node.get("rest_id") or "").strip()
            if tid and tid not in seen_ids:
                user_res = (
                    ((node.get("core") or {}).get("user_results") or {}).get("result") or {}
                )
                u_legacy = user_res.get("legacy") or {}
                u_core = user_res.get("core") or {}
                handle = str(u_legacy.get("screen_name") or u_core.get("screen_name") or "").strip()
                note_text = (
                    (((node.get("note_tweet") or {}).get("note_tweet_results") or {}).get("result") or {}).get("text")
                )
                text = str(note_text or legacy.get("full_text") or legacy.get("text") or "").strip()
                created_at = str(legacy.get("created_at") or "").strip()
                is_rt = bool(legacy.get("retweeted_status_result")) or _RT_PREFIX_RE.match(text) is not None
                reply_to = str(legacy.get("in_reply_to_screen_name") or "").strip()
                # 允许作者自连推（回复自己），过滤对他人的普通对话回复
                is_reply = bool(reply_to) and reply_to.lower() != handle.lower()
                if handle and text and created_at:
                    seen_ids.add(tid)
                    tweets.append(
                        {
                            "id": tid,
                            "handle": handle,
                            "text": text,
                            "created_at": created_at,
                            "url": _canonical_x_url("", handle, tid),
                            "is_retweet": is_rt,
                            "is_reply": is_reply,
                        }
                    )
            return

        for v in node.values():
            if isinstance(v, (dict, list)):
                _walk(v)

    _walk(payload)
    return tweets


def _extract_rest_v2_tweets(payload: Any) -> List[Dict[str, Any]]:
    """解析 X v2 timeline/list.json 或 v1.1 lists/statuses.json。"""
    tweets: List[Dict[str, Any]] = []
    if isinstance(payload, list):
        for row in payload:
            if not isinstance(row, dict):
                continue
            tid = str(row.get("id_str") or row.get("id") or "").strip()
            user = row.get("user") or {}
            handle = str(user.get("screen_name") or "").strip()
            text = str(row.get("full_text") or row.get("text") or "").strip()
            created_at = str(row.get("created_at") or "").strip()
            is_rt = bool(row.get("retweeted_status")) or _RT_PREFIX_RE.match(text) is not None
            reply_to = str(row.get("in_reply_to_screen_name") or "").strip()
            is_reply = bool(reply_to) and reply_to.lower() != handle.lower()
            if tid and handle and text and created_at:
                tweets.append(
                    {
                        "id": tid,
                        "handle": handle,
                        "text": text,
                        "created_at": created_at,
                        "url": _canonical_x_url("", handle, tid),
                        "is_retweet": is_rt,
                        "is_reply": is_reply,
                    }
                )
        return tweets

    if isinstance(payload, dict) and isinstance(payload.get("globalObjects"), dict):
        g = payload["globalObjects"]
        users = g.get("users") or {}
        raw_tweets = g.get("tweets") or {}
        for tid, row in raw_tweets.items():
            if not isinstance(row, dict):
                continue
            uid = str(row.get("user_id_str") or row.get("user_id") or "")
            u = users.get(uid) or {}
            handle = str(u.get("screen_name") or "").strip()
            text = str(row.get("full_text") or row.get("text") or "").strip()
            created_at = str(row.get("created_at") or "").strip()
            is_rt = bool(row.get("retweeted_status_id_str")) or _RT_PREFIX_RE.match(text) is not None
            reply_to = str(row.get("in_reply_to_screen_name") or "").strip()
            is_reply = bool(reply_to) and reply_to.lower() != handle.lower()
            if handle and text and created_at:
                tweets.append(
                    {
                        "id": str(tid),
                        "handle": handle,
                        "text": text,
                        "created_at": created_at,
                        "url": _canonical_x_url("", handle, str(tid)),
                        "is_retweet": is_rt,
                        "is_reply": is_reply,
                    }
                )
    return tweets


def _fetch_x_list_primary(
    auth_token: str,
    ct0: str,
    list_id: str,
    poll_interval_minutes: int,
    proxy: Optional[str],
    force: bool = False,
) -> Tuple[Optional[List[Dict[str, Any]]], bool, str]:
    """
    返回: (tweets_or_None, used_cache, detail_or_error)
    主通道自带 30 分钟节流缓存，降低小号风控。
    """
    now_ts = time.time()
    if not force:
        cached = _read_json_cache(_LIST_CACHE_PATH)
        if (
            cached
            and str(cached.get("list_id") or "") == list_id
            and (now_ts - float(cached.get("fetched_ts") or 0)) < poll_interval_minutes * 60
        ):
            return list(cached.get("tweets") or []), True, f"命中 {poll_interval_minutes} 分钟节流缓存"

    headers = {
        "User-Agent": _CHROME_UA,
        "Authorization": f"Bearer {_X_WEB_BEARER}",
        "x-csrf-token": ct0,
        "x-twitter-auth-type": "OAuth2Session",
        "x-twitter-active-user": "yes",
        "x-twitter-client-language": "en",
        "Cookie": f"auth_token={auth_token}; ct0={ct0}",
        "Referer": f"https://x.com/i/lists/{list_id}",
        "Accept": "*/*",
    }

    features = json.dumps(
        {
            "rweb_tipjar_consumption_enabled": True,
            "responsive_web_graphql_exclude_directive_enabled": True,
            "verified_phone_label_enabled": False,
            "creator_subscriptions_tweet_preview_api_enabled": True,
            "responsive_web_graphql_timeline_navigation_enabled": True,
            "responsive_web_graphql_skip_user_profile_image_extensions_enabled": False,
            "communities_web_enable_tweet_community_results_fetch": True,
            "c9s_tweet_anatomy_moderator_badge_enabled": True,
            "articles_preview_enabled": True,
            "responsive_web_edit_tweet_api_enabled": True,
            "graphql_is_translatable_rweb_tweet_is_translatable_enabled": True,
            "view_counts_everywhere_api_enabled": True,
            "longform_notetweets_consumption_enabled": True,
            "responsive_web_twitter_article_tweet_consumption_enabled": True,
            "tweet_awards_web_tipping_enabled": False,
            "freedom_of_speech_not_reach_fetch_enabled": True,
            "standardized_nudges_misinfo": True,
            "tweet_with_visibility_results_prefer_gql_limited_actions_policy_enabled": True,
            "longform_notetweets_rich_text_read_enabled": True,
            "longform_notetweets_inline_media_enabled": True,
            "responsive_web_enhance_cards_enabled": False,
        },
        separators=(",", ":"),
    )
    variables = json.dumps({"listId": str(list_id), "count": 60}, separators=(",", ":"))

    last_err = ""
    with httpx.Client(proxy=proxy, timeout=14.0, follow_redirects=True, headers=headers) as client:
        # 1) 优先尝试 X 内部 v2 timeline/list.json（不依赖 GraphQL queryId 轮换，单次请求返回完整列表）
        rest_urls = [
            f"https://x.com/i/api/2/timeline/list.json?list_id={list_id}&count=80&tweet_mode=extended&include_rts=false&include_ext_alt_text=true",
            f"https://api.x.com/1.1/lists/statuses.json?list_id={list_id}&count=80&include_rts=false&tweet_mode=extended",
        ]
        for url in rest_urls:
            try:
                resp = client.get(url)
                if resp.status_code in (401, 403):
                    return None, False, f"Cookie 鉴权失败（HTTP {resp.status_code}，请检查 X_AUTH_TOKEN / X_CT0 是否过期）"
                if resp.status_code == 429:
                    return None, False, "X 接口触发频率限制（HTTP 429）"
                if resp.status_code == 200:
                    data = resp.json()
                    tweets = _extract_rest_v2_tweets(data)
                    if tweets:
                        _write_json_cache(
                            _LIST_CACHE_PATH,
                            {"list_id": list_id, "fetched_ts": now_ts, "tweets": tweets},
                        )
                        return tweets, False, "X List REST 主通道直连成功"
            except Exception as exc:
                last_err = str(exc)[:140]

        # 2) 尝试 GraphQL ListLatestTweetsTimeline
        for qid in _KNOWN_LIST_QUERY_IDS:
            try:
                gql_url = f"https://x.com/i/api/graphql/{qid}/ListLatestTweetsTimeline"
                resp = client.get(gql_url, params={"variables": variables, "features": features})
                if resp.status_code in (401, 403):
                    return None, False, f"Cookie 鉴权失败（HTTP {resp.status_code}，请检查 X_AUTH_TOKEN / X_CT0）"
                if resp.status_code == 429:
                    return None, False, "X GraphQL 接口触发频率限制（HTTP 429）"
                if resp.status_code == 200:
                    data = resp.json()
                    tweets = _extract_graphql_tweets(data)
                    if tweets:
                        _write_json_cache(
                            _LIST_CACHE_PATH,
                            {"list_id": list_id, "fetched_ts": now_ts, "tweets": tweets},
                        )
                        return tweets, False, "X List GraphQL 主通道直连成功"
            except Exception as exc:
                last_err = str(exc)[:140]

    return None, False, last_err or "X List 接口未返回有效推文（请确认 X_LIST_ID 与 Cookie 有效）"


# ==============================================================================
# 通道 2：免登录兜底通道 —— 多镜像 Nitter / RSSHub 轮询（自动健康探测与故障切换）
# ==============================================================================

def _discover_nitter_mirrors(proxy: Optional[str]) -> List[str]:
    """动态从 status.d420.de 发现当前健康且开启 RSS 的 Nitter 实例（缓存 6 小时），合并预置镜像。"""
    now_ts = time.time()
    cached = _read_json_cache(_MIRRORS_CACHE_PATH)
    discovered: List[str] = []
    if cached and (now_ts - float(cached.get("fetched_ts") or 0)) < 6 * 3600:
        discovered = list(cached.get("mirrors") or [])
    else:
        try:
            with httpx.Client(proxy=proxy, timeout=6.0, follow_redirects=True, headers={"User-Agent": _CHROME_UA}) as c:
                r = c.get("https://status.d420.de/api/v1/instances")
                if r.status_code == 200 and r.text.strip():
                    hosts = (r.json() or {}).get("hosts") or []
                    discovered = [
                        str(h.get("url") or "").rstrip("/")
                        for h in hosts
                        if h.get("rss") and h.get("healthy") and str(h.get("url") or "").startswith("http")
                    ]
                    if discovered:
                        _write_json_cache(_MIRRORS_CACHE_PATH, {"fetched_ts": now_ts, "mirrors": discovered})
        except Exception:
            pass

    merged: List[str] = []
    for base in [*_DEFAULT_NITTER_MIRRORS, *discovered]:
        b = base.rstrip("/")
        if b and b not in merged:
            merged.append(b)
    return merged


def _build_mirror_url(mirror: Tuple[str, str], handle: str) -> str:
    kind, base = mirror
    if kind == "rsshub":
        return f"{base}/twitter/user/{handle}"
    return f"{base}/{handle}/rss"


def _probe_working_mirrors(proxy: Optional[str]) -> List[Tuple[str, str]]:
    """并发快速探测可用 Nitter / RSSHub 镜像，选出真正返回有效 RSS 条目的节点。"""
    nitter_list = _discover_nitter_mirrors(proxy)
    candidates: List[Tuple[str, str]] = [("nitter", m) for m in nitter_list] + [
        ("rsshub", m) for m in _DEFAULT_RSSHUB_MIRRORS
    ]

    def _test_one(mirror: Tuple[str, str]) -> Optional[Tuple[str, str]]:
        url = _build_mirror_url(mirror, "OpenAI")
        try:
            with httpx.Client(
                proxy=proxy,
                timeout=6.0,
                follow_redirects=True,
                headers={"User-Agent": _CHROME_UA, "Accept": "application/rss+xml, application/xml, text/xml, */*"},
            ) as c:
                r = c.get(url)
                if r.status_code != 200 or not r.text:
                    return None
                fp = feedparser.parse(r.text)
                if fp.entries:
                    return mirror
        except Exception:
            return None
        return None

    working: List[Tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(candidates)))) as pool:
        futs = [pool.submit(_test_one, m) for m in candidates]
        for fut in as_completed(futs):
            res = fut.result()
            if res:
                working.append(res)

    # 优先 Nitter（单账号返回约 20 条完整推文），RSSHub 作为次选兜底
    working.sort(key=lambda m: (0 if m[0] == "nitter" else 1))
    return working


def _parse_mirror_rss_entries(handle: str, xml_text: str) -> List[Dict[str, Any]]:
    fp = feedparser.parse(xml_text)
    tweets: List[Dict[str, Any]] = []
    for entry in (fp.entries or [])[:25]:
        raw_title = str(entry.get("title") or "")
        raw_desc = str(entry.get("summary") or entry.get("description") or "")
        link = str(entry.get("link") or "").strip()

        title_clean = _clean_text(raw_title, max_len=600)
        # 剥离引用推文 <blockquote>，提取作者本人真正写出的正文（防止 "Exactly"/"Wow" + 长引用绕过 25 字过滤）
        own_desc_clean = _clean_text(_BLOCKQUOTE_RE.sub(" ", raw_desc), max_len=900)
        desc_clean = _clean_text(raw_desc, max_len=1000)

        # Nitter RSS 的 title 常带 "RT by @handle: ..." 或 "R to @someone: ..."
        is_rt = _RT_PREFIX_RE.match(title_clean) is not None or _RT_PREFIX_RE.match(own_desc_clean) is not None
        is_reply = False
        m_rto = re.match(r"^R\s+to\s+@(\w+)\s*:", title_clean, re.IGNORECASE)
        if m_rto:
            # 仅允许自连推（回复自己），其他回复全部丢弃
            if m_rto.group(1).lower() != handle.lower():
                is_reply = True
            else:
                title_clean = re.sub(r"^R\s+to\s+@\w+\s*:\s*", "", title_clean, flags=re.IGNORECASE).strip()
        elif _REPLY_PREFIX_RE.match(title_clean):
            is_reply = True

        # author_text 仅含作者本人发言（用于 25 字短句过滤与 @elonmusk 科技白名单）；full_text 保留完整上下文供展示
        author_text = own_desc_clean if len(own_desc_clean) >= len(title_clean) else title_clean
        full_text = desc_clean if len(desc_clean) >= len(author_text) else author_text
        if not author_text:
            continue

        # 解析时间
        dt_str = ""
        for k in ("published", "updated", "pubDate"):
            if entry.get(k):
                dt_str = str(entry.get(k))
                break
        if not dt_str and getattr(entry, "published_parsed", None):
            tp = entry.published_parsed
            dt_str = datetime(tp.tm_year, tp.tm_mon, tp.tm_mday, tp.tm_hour, tp.tm_min, tp.tm_sec, tzinfo=timezone.utc).isoformat()

        canon_url = _canonical_x_url(link, handle)
        tid_m = _TWEET_ID_RE.search(canon_url)
        tid = tid_m.group(1) if tid_m else hashlib.sha1(f"{handle}|{author_text[:80]}".encode("utf-8")).hexdigest()[:12]

        tweets.append(
            {
                "id": tid,
                "handle": handle,
                "author_text": author_text,
                "text": full_text,
                "created_at": dt_str,
                "url": canon_url,
                "is_retweet": is_rt,
                "is_reply": is_reply,
            }
        )
    return tweets


def _fetch_x_fallback_mirrors(
    proxy: Optional[str],
    force: bool = False,
) -> Tuple[List[Dict[str, Any]], List[str], bool, str]:
    """
    免登录兜底通道：多镜像 Nitter / RSSHub 轮询 14 个白名单账号。
    自带 15 分钟节流缓存，避免频繁请求导致公共镜像限流。
    """
    now_ts = time.time()
    if not force:
        cached = _read_json_cache(_FALLBACK_CACHE_PATH)
        if cached and (now_ts - float(cached.get("fetched_ts") or 0)) < 15 * 60 and cached.get("tweets"):
            return (
                list(cached.get("tweets") or []),
                list(cached.get("mirrors") or []),
                True,
                "命中 15 分钟免登录镜像缓存",
            )

    working = _probe_working_mirrors(proxy)
    if not working:
        return [], [], False, "所有公共 Nitter / RSSHub 镜像暂不可达（官方博客兜底仍正常工作）"

    used_domains = [urlsplit(m[1]).netloc for m in working]
    all_tweets: List[Dict[str, Any]] = []
    ok_accounts = 0

    def _fetch_account(idx: int, handle: str) -> List[Dict[str, Any]]:
        # 轮询分配起始镜像，失败时自动故障切换到下一个可用镜像
        ordered = working[idx % len(working) :] + working[: idx % len(working)]
        with httpx.Client(
            proxy=proxy,
            timeout=8.5,
            follow_redirects=True,
            headers={"User-Agent": _CHROME_UA, "Accept": "application/rss+xml, application/xml, text/xml, */*"},
        ) as client:
            for mirror in ordered:
                url = _build_mirror_url(mirror, handle)
                try:
                    resp = client.get(url)
                    if resp.status_code != 200 or not resp.text:
                        continue
                    parsed = _parse_mirror_rss_entries(handle, resp.text)
                    if parsed:
                        return parsed
                except Exception:
                    continue
        return []

    handles = [acc["handle"] for acc in X_TRACKED_ACCOUNTS]
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = {pool.submit(_fetch_account, idx, h): h for idx, h in enumerate(handles)}
        for fut in as_completed(futs):
            rows = fut.result()
            if rows:
                ok_accounts += 1
                all_tweets.extend(rows)

    if all_tweets:
        _write_json_cache(
            _FALLBACK_CACHE_PATH,
            {"fetched_ts": now_ts, "tweets": all_tweets, "mirrors": used_domains},
        )
    detail = f"免登录镜像成功抓取 {ok_accounts}/{len(handles)} 个大佬账号（节点：{', '.join(used_domains[:3])}）"
    return all_tweets, used_domains, False, detail


# ==============================================================================
# 对外统一入口：双通道采集 + 本地 0-Token 防刷屏过滤
# ==============================================================================

def collect_x_signals(
    start_bjt: datetime,
    end_bjt: datetime,
    proxy: Optional[str] = None,
    force: bool = False,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    返回: (filtered_records, meta)
    每条 record 包含 RawItem 所需字段：handle, org, title, summary, url, dt_bjt, tickers, signal_type, source_name
    """
    use_proxy = proxy if proxy is not None else detect_proxy()
    cfg = get_x_config()

    raw_tweets: List[Dict[str, Any]] = []
    channel = "fallback_mirrors"
    channel_label = "免登录兜底通道（Nitter/RSSHub）"
    used_cache = False
    fallback_reason = ""
    mirrors_used: List[str] = []
    detail = ""

    if cfg.list_configured:
        list_tweets, used_cache, msg = _fetch_x_list_primary(
            auth_token=cfg.auth_token,
            ct0=cfg.ct0,
            list_id=cfg.list_id,
            poll_interval_minutes=cfg.poll_interval_minutes,
            proxy=use_proxy,
            force=force,
        )
        if list_tweets is not None:
            raw_tweets = list_tweets
            channel = "x_list_cache" if used_cache else "x_list"
            channel_label = f"X List 主通道{'（30分钟节流缓存）' if used_cache else ''}"
            detail = msg
        else:
            fallback_reason = msg

    if not raw_tweets and (not cfg.list_configured or fallback_reason):
        fb_tweets, mirrors_used, fb_cache, fb_detail = _fetch_x_fallback_mirrors(
            proxy=use_proxy,
            force=force,
        )
        raw_tweets = fb_tweets
        used_cache = fb_cache
        channel = "fallback_mirrors" if fb_tweets else "official_blogs_only"
        channel_label = (
            f"免登录兜底通道（{', '.join(mirrors_used[:2])}）"
            if mirrors_used and fb_tweets
            else "官方博客兜底模式（公共 X 镜像暂不可用）"
        )
        detail = fb_detail

    # 按时间窗口与本地 0-Token 规则过滤
    in_window_raw = 0
    filtered_out = 0
    filter_breakdown: Dict[str, int] = {}
    records: List[Dict[str, Any]] = []
    seen_urls = set()

    for tw in raw_tweets:
        dt_bjt = _parse_x_time(tw.get("created_at"))
        if dt_bjt is None or not (start_bjt <= dt_bjt <= end_bjt):
            continue
        in_window_raw += 1

        handle = str(tw.get("handle") or "").lstrip("@").strip()
        author_text = str(tw.get("author_text") or tw.get("text") or "").strip()
        text = str(tw.get("text") or author_text).strip()
        ok, reason = filter_x_post(
            handle=handle,
            text=author_text,
            is_retweet=bool(tw.get("is_retweet")),
            is_reply=bool(tw.get("is_reply")),
        )
        if not ok:
            filtered_out += 1
            filter_breakdown[reason] = filter_breakdown.get(reason, 0) + 1
            continue

        acc = X_ACCOUNT_MAP[handle.lower()]
        canon_handle = acc["handle"]
        url = _canonical_x_url(str(tw.get("url") or ""), canon_handle, str(tw.get("id") or ""))
        if url in seen_urls:
            continue
        seen_urls.add(url)

        clean_body = _clean_text(text, max_len=900)
        # 构造可读英文原标题（前缀标明发帖人，方便 DeepSeek 识别权威身份）
        headline_core = _WS_RE.sub(" ", _URL_RE.sub("", clean_body)).strip()
        title = f"@{canon_handle}: {headline_core[:200]}"
        sig_type = infer_signal_type(canon_handle, clean_body)
        records.append(
            {
                "handle": f"@{canon_handle}",
                "org": acc["org"],
                "role": acc["role"],
                "title": title,
                "summary": clean_body,
                "url": url,
                "dt_bjt": dt_bjt,
                "tickers": list(acc.get("tickers") or []),
                "category": acc.get("category", "AI圈"),
                "signal_type": sig_type,
                "source_name": f"𝕏 @{canon_handle}",
            }
        )

    meta = {
        "ok": bool(raw_tweets) or bool(mirrors_used),
        "channel": channel,
        "channel_label": channel_label,
        "used_cache": used_cache,
        "fallback_reason": fallback_reason,
        "mirrors_used": mirrors_used,
        "detail": detail,
        "raw_total": len(raw_tweets),
        "in_window_raw": in_window_raw,
        "filtered_out": filtered_out,
        "kept_count": len(records),
        "filter_breakdown": filter_breakdown,
    }
    return records, meta


def test_x_channel(
    auth_token: Optional[str] = None,
    ct0: Optional[str] = None,
    list_id: Optional[str] = None,
) -> Dict[str, Any]:
    """供网页设置弹窗一键测试 X 主通道或免登录兜底通道连通性。"""
    from datetime import timedelta

    cfg = get_x_config()
    tok = (auth_token or "").strip() or cfg.auth_token
    c0 = (ct0 or "").strip() or cfg.ct0
    lid = (list_id or "").strip() or cfg.list_id
    proxy = detect_proxy()

    now_bjt = datetime.now(BJT)
    start_bjt = now_bjt - timedelta(hours=72)
    end_bjt = now_bjt + timedelta(minutes=5)

    if tok and c0 and lid:
        tweets, _, msg = _fetch_x_list_primary(tok, c0, lid, cfg.poll_interval_minutes, proxy=proxy, force=True)
        if tweets is not None:
            kept = sum(
                1
                for tw in tweets
                if filter_x_post(
                    str(tw.get("handle") or ""),
                    str(tw.get("text") or ""),
                    bool(tw.get("is_retweet")),
                    bool(tw.get("is_reply")),
                )[0]
            )
            return {
                "ok": True,
                "channel": "x_list",
                "message": f"X List 主通道测试成功！抓取 {len(tweets)} 条原始推文，本地过滤后保留 {kept} 条有效信号。",
            }
        # 主通道失败，顺便测试免登录兜底是否可用
        fb_tweets, mirrors, _, fb_detail = _fetch_x_fallback_mirrors(proxy=proxy, force=True)
        return {
            "ok": False,
            "channel": "fallback_mirrors",
            "message": f"X List 主通道失败（{msg}）；免登录兜底状态：{fb_detail}（拉取 {len(fb_tweets)} 条）。",
        }

    records, meta = collect_x_signals(start_bjt, end_bjt, proxy=proxy, force=True)
    if meta.get("raw_total", 0) > 0:
        return {
            "ok": True,
            "channel": meta["channel"],
            "message": (
                f"未配置 X Cookie，免登录兜底测试成功！{meta['detail']}，"
                f"拉取 {meta['raw_total']} 条，72h 窗口内本地 0-Token 过滤掉 {meta['filtered_out']} 条水贴/转发，"
                f"保留 {meta['kept_count']} 条有效大佬信号。"
            ),
        }
    return {
        "ok": True,
        "channel": "official_blogs_only",
        "message": "当前免登录公共 Nitter/RSSHub 镜像暂不可达，但 Anthropic / Meta / DeepMind 官方博客兜底正常，不会中断系统运行。",
    }
