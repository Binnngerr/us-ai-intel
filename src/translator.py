from __future__ import annotations

import html
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Optional

import httpx

from .config import detect_proxy
from .processor import ProcessedEvent

_MYMEMORY_URL = "https://api.mymemory.translated.net/get"
_GOOGLE_URL = "https://translate.googleapis.com/translate_a/single"
_MYMEMORY_EMAIL = "intel-local@example.com"

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_PENDING_PREFIX_RE = re.compile(r"^\[待AI翻译提炼\]\s*")

_GOOGLE_LOCK = threading.Lock()
_GOOGLE_BLOCKED = False


def is_mostly_chinese(text: str) -> bool:
    if not text or not text.strip():
        return True
    cjk_count = len(_CJK_RE.findall(text))
    latin_count = len(_LATIN_RE.findall(text))
    if latin_count == 0:
        return True
    if cjk_count == 0:
        return False
    return cjk_count >= 4 and cjk_count >= latin_count * 0.3


def _split_chunks(text: str, max_chunk: int = 420) -> List[str]:
    text = text.strip()
    if len(text) <= max_chunk:
        return [text]
    chunks: List[str] = []
    paragraphs = text.split("\n\n")
    buf = ""
    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        candidate = f"{buf}\n\n{para}" if buf else para
        if len(candidate) <= max_chunk:
            buf = candidate
            continue
        if buf:
            chunks.append(buf)
            buf = ""
        if len(para) <= max_chunk:
            buf = para
            continue
        sentences = re.split(r"(?<=[.!?])\s+", para)
        for sent in sentences:
            if not sent:
                continue
            if len(buf) + len(sent) + 1 <= max_chunk:
                buf = f"{buf} {sent}".strip()
            else:
                if buf:
                    chunks.append(buf)
                while len(sent) > max_chunk:
                    chunks.append(sent[:max_chunk])
                    sent = sent[max_chunk:]
                buf = sent
    if buf:
        chunks.append(buf)
    return chunks


def _translate_mymemory(client: httpx.Client, text: str) -> Optional[str]:
    q = text.strip()[:450]
    if not q:
        return None
    for attempt in range(2):
        try:
            resp = client.get(
                _MYMEMORY_URL,
                params={"q": q, "langpair": "en|zh-CN", "de": _MYMEMORY_EMAIL},
            )
            if resp.status_code == 429 and attempt == 0:
                time.sleep(1.2)
                continue
            if resp.status_code != 200:
                return None
            data = resp.json()
            if data.get("quotaFinished"):
                return None
            raw_out = str((data.get("responseData") or {}).get("translatedText") or "").strip()
            if not raw_out or "MYMEMORY WARNING" in raw_out.upper():
                return None
            out = html.unescape(raw_out).strip()
            if out and is_mostly_chinese(out):
                return out
            return None
        except Exception:
            if attempt == 0:
                time.sleep(0.8)
                continue
            return None
    return None


def _translate_google_once(client: httpx.Client, text: str) -> Optional[str]:
    global _GOOGLE_BLOCKED
    with _GOOGLE_LOCK:
        if _GOOGLE_BLOCKED:
            return None
    try:
        resp = client.post(
            _GOOGLE_URL,
            params={"client": "gtx", "sl": "auto", "tl": "zh-CN", "dt": "t"},
            data={"q": text},
            follow_redirects=False,
        )
        if resp.status_code in (302, 429, 403):
            with _GOOGLE_LOCK:
                _GOOGLE_BLOCKED = True
            return None
        if resp.status_code != 200:
            return None
        data = resp.json()
        if isinstance(data, list) and data and isinstance(data[0], list):
            joined = "".join(str(seg[0]) for seg in data[0] if seg and seg[0]).strip()
            if joined and is_mostly_chinese(joined):
                return joined
        return None
    except Exception:
        return None


def translate_text(client: httpx.Client, text: str, max_chunk: int = 420) -> str:
    if not text or is_mostly_chinese(text):
        return text
    chunks = _split_chunks(text, max_chunk=max_chunk)
    parts: List[str] = []
    for chunk in chunks:
        out = _translate_mymemory(client, chunk)
        if out is None:
            out = _translate_google_once(client, chunk)
        parts.append(out or chunk)
    return "\n\n".join(parts) if len(parts) > 1 else (parts[0] if parts else text)


def _translate_one_event(ev: ProcessedEvent, proxy: Optional[str]) -> bool:
    changed = False
    with httpx.Client(
        proxy=proxy,
        timeout=14.0,
        headers={"User-Agent": "Mozilla/5.0"},
    ) as client:
        if ev.display_title and not is_mostly_chinese(ev.display_title):
            zh_title = translate_text(client, ev.display_title)
            if zh_title != ev.display_title and is_mostly_chinese(zh_title):
                ev.display_title = zh_title
                changed = True

        clean_summary = _PENDING_PREFIX_RE.sub("", ev.summary_cn or "").strip()[:380]
        if clean_summary != ev.summary_cn:
            ev.summary_cn = clean_summary
        if clean_summary and not is_mostly_chinese(clean_summary):
            zh_summary = translate_text(client, clean_summary)
            if zh_summary != clean_summary and is_mostly_chinese(zh_summary):
                ev.summary_cn = zh_summary
                changed = True

        if ev.scraped_excerpt and not is_mostly_chinese(ev.scraped_excerpt):
            snippet = ev.scraped_excerpt[:800]
            zh_excerpt = translate_text(client, snippet)
            if zh_excerpt != snippet and is_mostly_chinese(zh_excerpt):
                ev.scraped_excerpt = zh_excerpt
                changed = True
    return changed


def translate_events_to_chinese(events: List[ProcessedEvent], max_workers: int = 4) -> int:
    """优先使用 MyMemory 免费接口（Google 遇 302/429 自动熔断）将标题、摘要和正文翻译为中文。"""
    global _GOOGLE_BLOCKED
    if not events:
        return 0
    with _GOOGLE_LOCK:
        _GOOGLE_BLOCKED = False

    proxy = detect_proxy()
    translated_count = 0
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [pool.submit(_translate_one_event, ev, proxy) for ev in events]
        for fut in as_completed(futs):
            try:
                if fut.result():
                    translated_count += 1
            except Exception:
                continue
    return translated_count
