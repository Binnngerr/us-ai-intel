from __future__ import annotations

import re
import shutil
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List, Optional

import certifi

from .config import DEFAULT_USER_AGENT, detect_proxy, get_enrich_top_n
from .processor import ProcessedEvent

_MULTI_NL = re.compile(r"\n{3,}")
_MULTI_SP = re.compile(r"[ \t]{2,}")
_CA_LOCK = threading.Lock()
_ASCII_CA_PATH: Optional[str] = None


def _get_ascii_ca_bundle() -> str:
    """
    curl_cffi / libcurl 在 Windows 下无法读取含中文路径的 cacert.pem（报错 curl: (77)）。
    将 certifi 证书束复制到纯 ASCII 临时路径，保持完整的 TLS 证书校验。
    """
    global _ASCII_CA_PATH
    if _ASCII_CA_PATH and Path(_ASCII_CA_PATH).exists():
        return _ASCII_CA_PATH
    with _CA_LOCK:
        src = Path(certifi.where())
        if str(src).isascii():
            _ASCII_CA_PATH = str(src)
            return _ASCII_CA_PATH
        dst = Path(tempfile.gettempdir()) / "us_market_intel_cacert.pem"
        if not dst.exists() or dst.stat().st_size != src.stat().st_size:
            shutil.copy2(src, dst)
        _ASCII_CA_PATH = str(dst)
        return _ASCII_CA_PATH


def _clean_markdown(text: str, max_len: int = 2000) -> str:
    if not text:
        return ""
    lines = []
    for raw in text.splitlines():
        line = _MULTI_SP.sub(" ", raw).strip()
        if not line:
            lines.append("")
            continue
        # 过滤常见导航噪音短行
        if line.startswith(("Skip to ", "Subscribe", "Sign in", "Advertisement", "Cookie")):
            continue
        lines.append(line)
    cleaned = _MULTI_NL.sub("\n\n", "\n".join(lines)).strip()
    return cleaned[:max_len]


def _extract_article_text(resp, max_len: int = 2000) -> str:
    # 优先用精准 CSS 提取正文段落（避免 CNBC / Tom's Hardware 等站点的导航栏与订阅弹窗噪音）
    selectors = [
        ".ArticleBody-articleBody p::text",
        "#article-body p::text",
        "article p::text",
        "main p::text",
    ]
    for sel in selectors:
        try:
            paras = resp.css(sel).getall()
            kept = []
            for p in paras:
                t = _MULTI_SP.sub(" ", str(p)).strip()
                if len(t) < 35:
                    continue
                if t.startswith(("Skip to ", "Become a member", "Enter your email", "Contact me with news", "Got a confidential news tip")):
                    continue
                kept.append(t)
            joined = "\n\n".join(kept)
            if len(joined) >= 180:
                return _clean_markdown(joined, max_len=max_len)
        except Exception:
            continue

    # 回退：Scrapling 内置 main_content_only markdown 提取
    try:
        md = resp.markdown(main_content_only=True)
        cleaned = _clean_markdown(md or "", max_len=max_len)
        if len(cleaned) >= 120:
            return cleaned
    except Exception:
        pass

    # 最后兜底：全文提取
    try:
        txt = str(resp.get_all_text(separator="\n", strip=True))
        return _clean_markdown(txt, max_len=max_len)
    except Exception:
        return ""


def _fetch_one(url: str, proxy: Optional[str], max_len: int = 2000) -> str:
    from scrapling.fetchers import Fetcher

    kwargs = {
        "timeout": 12,
        "follow_redirects": True,
        "retries": 1,
        "verify": _get_ascii_ca_bundle(),
        "headers": {"User-Agent": DEFAULT_USER_AGENT},
    }
    if proxy:
        kwargs["proxy"] = proxy
    # 尝试使用 Chrome 指纹伪装绕过基础反爬，失败再降级普通请求
    try:
        resp = Fetcher.get(url, impersonate="chrome", **kwargs)
    except Exception:
        resp = Fetcher.get(url, **kwargs)
    status = getattr(resp, "status", 0)
    if status and status >= 400:
        return ""
    return _extract_article_text(resp, max_len=max_len)


def fetch_article_text(url: str, max_len: int = 3500) -> str:
    """按需抓取单篇文章正文（供「复制深挖包」按钮实时补抓使用）。"""
    if not url or not url.startswith("http"):
        return ""
    try:
        return _fetch_one(url, detect_proxy(), max_len=max_len)
    except Exception:
        return ""


def enrich_top_events(
    events: List[ProcessedEvent],
    top_n: Optional[int] = None,
    max_workers: int = 4,
) -> int:
    """使用 Scrapling 并发抓取未缓存的高优事件正文，返回成功深抓数量。"""
    limit = get_enrich_top_n() if top_n is None else top_n
    if limit <= 0 or not events:
        return 0

    proxy = detect_proxy()
    # 跳过已缓存、已深抓过、以及 X/Twitter 推文链接（推文本身已在正文摘要中完整保留，无需 Scrapling 重抓）
    candidates = sorted(
        [
            ev
            for ev in events
            if ev.primary_url.startswith("http")
            and not ev.primary_url.startswith(("https://x.com/", "http://x.com/", "https://twitter.com/", "http://twitter.com/"))
            and not ev.enriched_by_scrapling
            and not ev.from_cache
        ],
        key=lambda e: e.score,
        reverse=True,
    )[:limit]

    if not candidates:
        return 0

    enriched = 0
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_to_ev = {
            pool.submit(_fetch_one, ev.primary_url, proxy, 2000): ev
            for ev in candidates
        }
        for fut in as_completed(future_to_ev):
            ev = future_to_ev[fut]
            try:
                excerpt = fut.result()
                if excerpt and len(excerpt) >= 80:
                    ev.scraped_excerpt = excerpt
                    ev.enriched_by_scrapling = True
                    enriched += 1
            except Exception:
                continue
    return enriched
