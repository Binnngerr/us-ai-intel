from __future__ import annotations

import os
import socket
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"
DB_PATH = DATA_DIR / "intel.db"

# 使用固定 UTC+8 偏移，避免 Windows 缺少 tzdata 时 ZoneInfo("Asia/Shanghai") 报错
BJT = timezone(timedelta(hours=8))

DEFAULT_USER_AGENT = "USMarketIntelBot/1.0 (local-research@example.com)"
USD_TO_CNY = 7.25


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def reload_env() -> None:
    load_dotenv(dotenv_path=ENV_PATH, override=True)


reload_env()


def detect_proxy() -> Optional[str]:
    """依次读取环境变量和 Windows 系统代理设置。"""
    reload_env()
    for key in ("PROXY_URL", "HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        val = os.getenv(key, "").strip()
        if val:
            return val
    sys_proxies = urllib.request.getproxies()
    return sys_proxies.get("https") or sys_proxies.get("http") or None


def get_enrich_top_n() -> int:
    reload_env()
    raw = os.getenv("ENRICH_TOP_N", "10").strip()
    try:
        return max(0, min(50, int(raw)))
    except ValueError:
        return 10


def get_poll_interval_minutes() -> int:
    """读取后台自动轮询间隔（分钟），0 表示关闭。"""
    reload_env()
    raw = os.getenv("POLL_INTERVAL_MINUTES", "15").strip()
    try:
        return max(0, min(1440, int(raw)))
    except ValueError:
        return 15


def _mask_key(key: str) -> str:
    k = (key or "").strip()
    if not k:
        return ""
    if len(k) <= 8:
        return "****"
    return f"{k[:4]}...{k[-4:]}"


def _mask_webhook(url: str) -> str:
    u = (url or "").strip()
    if not u:
        return ""
    if "/hook/" in u:
        prefix, token = u.split("/hook/", 1)
        scheme_host = prefix.split("/open-apis/", 1)[0]
        if len(token) > 8:
            return f"{scheme_host}/.../{token[:4]}****{token[-4:]}"
        return f"{scheme_host}/.../****"
    return _mask_key(u)


@dataclass(frozen=True)
class FeishuConfig:
    webhook_url: str
    secret: str
    enabled: bool
    min_impact: str
    max_per_run: int


def get_feishu_config() -> FeishuConfig:
    reload_env()
    webhook_url = os.getenv("FEISHU_WEBHOOK_URL", "").strip()
    secret = os.getenv("FEISHU_SECRET", "").strip()
    raw_enabled = os.getenv("FEISHU_ENABLED", "1").strip().lower()
    enabled = bool(webhook_url) and raw_enabled not in ("0", "false", "off", "no")

    min_impact = os.getenv("FEISHU_MIN_IMPACT", "high").strip().lower()
    if min_impact not in ("high", "medium", "all"):
        min_impact = "high"

    raw_max = os.getenv("FEISHU_MAX_PER_RUN", "10").strip()
    try:
        max_per_run = max(1, min(20, int(raw_max)))
    except ValueError:
        max_per_run = 10

    return FeishuConfig(
        webhook_url=webhook_url,
        secret=secret,
        enabled=enabled,
        min_impact=min_impact,
        max_per_run=max_per_run,
    )


def get_feishu_status() -> Dict[str, Any]:
    cfg = get_feishu_config()
    lan_ip = detect_lan_ip()
    lan_url = f"http://{lan_ip}:8765" if lan_ip else ""
    return {
        "configured": bool(cfg.webhook_url),
        "enabled": cfg.enabled,
        "webhook_masked": _mask_webhook(cfg.webhook_url),
        "secret_configured": bool(cfg.secret),
        "min_impact": cfg.min_impact,
        "max_per_run": cfg.max_per_run,
        "timeline_url_configured": os.getenv("TIMELINE_PUBLIC_URL", "").strip(),
        "timeline_url_effective": get_timeline_url(),
        "lan_url": lan_url,
    }


def get_server_host() -> str:
    reload_env()
    return os.getenv("SERVER_HOST", "0.0.0.0").strip() or "0.0.0.0"


def _is_virtual_or_loopback_ip(ip: str) -> bool:
    if not ip or ip.startswith(("127.", "169.254.", "198.18.", "198.19.", "0.")):
        return True
    # 过滤常见代理 TUN 虚拟网卡网关地址（如 v2rayN xray_tun 的 172.18.0.1）
    if ip.endswith(".0.1") and ip.startswith("172."):
        return True
    return False


def detect_lan_ip() -> str:
    """优先返回真实局域网 IPv4（如 192.168.x.x），避开 VPN/TUN 虚拟网卡地址。"""
    candidates: list[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0])
            if not _is_virtual_or_loopback_ip(ip) and ip not in candidates:
                candidates.append(ip)
    except Exception:
        pass

    def _prio(ip: str) -> int:
        if ip.startswith("192.168."):
            return 0
        if ip.startswith("10."):
            return 1
        if ip.startswith("172."):
            return 2
        return 3

    if candidates:
        candidates.sort(key=_prio)
        return candidates[0]

    # 回退 UDP 探测
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("223.5.5.5", 80))
            ip = str(s.getsockname()[0])
            if not _is_virtual_or_loopback_ip(ip):
                return ip
    except Exception:
        pass
    return ""


def get_timeline_url(port: int = 8765) -> str:
    """返回飞书卡片跳转用的完整时间轴 URL：优先 TIMELINE_PUBLIC_URL，本地自动回退局域网地址。"""
    reload_env()
    configured = os.getenv("TIMELINE_PUBLIC_URL", "").strip()
    if configured.startswith(("http://", "https://")):
        return configured
    if os.getenv("GITHUB_ACTIONS") == "true":
        return ""
    lan_ip = detect_lan_ip()
    return f"http://{lan_ip}:{port}" if lan_ip else ""


@dataclass(frozen=True)
class XConfig:
    auth_token: str
    ct0: str
    list_id: str
    poll_interval_minutes: int
    list_configured: bool


def get_x_config() -> XConfig:
    reload_env()
    auth_token = os.getenv("X_AUTH_TOKEN", "").strip()
    ct0 = os.getenv("X_CT0", "").strip()
    list_id = os.getenv("X_LIST_ID", "").strip()
    raw_iv = os.getenv("X_POLL_INTERVAL_MINUTES", "30").strip()
    try:
        poll_iv = max(5, min(1440, int(raw_iv)))
    except ValueError:
        poll_iv = 30
    return XConfig(
        auth_token=auth_token,
        ct0=ct0,
        list_id=list_id,
        poll_interval_minutes=poll_iv,
        list_configured=bool(auth_token and ct0 and list_id),
    )


def get_x_status() -> Dict[str, Any]:
    cfg = get_x_config()
    return {
        "list_configured": cfg.list_configured,
        "auth_token_configured": bool(cfg.auth_token),
        "auth_token_masked": _mask_key(cfg.auth_token),
        "ct0_configured": bool(cfg.ct0),
        "ct0_masked": _mask_key(cfg.ct0),
        "list_id": cfg.list_id,
        "poll_interval_minutes": cfg.poll_interval_minutes,
        "mode_label": (
            f"X List 主通道（每 {cfg.poll_interval_minutes} 分钟 1 次）"
            if cfg.list_configured
            else "免登录兜底通道（多镜像 Nitter/RSSHub + 官方博客）"
        ),
    }


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    api_key: str
    base_url: str
    model: str


def _build_deepseek() -> Optional[LLMConfig]:
    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not key:
        return None
    return LLMConfig(
        provider="deepseek",
        api_key=key,
        base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").strip().rstrip("/"),
        model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat").strip(),
    )


def _build_gemini() -> Optional[LLMConfig]:
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return None
    return LLMConfig(
        provider="gemini",
        api_key=key,
        base_url=os.getenv(
            "GEMINI_BASE_URL",
            "https://generativelanguage.googleapis.com/v1beta/openai",
        ).strip().rstrip("/"),
        model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
    )


def _build_openai() -> Optional[LLMConfig]:
    key = os.getenv("OPENAI_API_KEY", "").strip()
    base_url = os.getenv("OPENAI_BASE_URL", "").strip().rstrip("/")
    model = os.getenv("OPENAI_MODEL", "").strip()
    if not key:
        return None
    return LLMConfig(
        provider="openai",
        api_key=key,
        base_url=base_url or "https://api.openai.com/v1",
        model=model or "gpt-4o-mini",
    )


def get_llm_config(provider_override: Optional[str] = None) -> Optional[LLMConfig]:
    """按 provider_override 或 LLM_PROVIDER 选择模型，auto 模式下按 DeepSeek -> Gemini -> OpenAI 顺序启用。"""
    reload_env()
    pref = (provider_override or os.getenv("LLM_PROVIDER", "auto")).strip().lower()
    builders = {
        "deepseek": _build_deepseek,
        "gemini": _build_gemini,
        "openai": _build_openai,
    }
    if pref in builders:
        return builders[pref]()
    for name in ("deepseek", "gemini", "openai"):
        cfg = builders[name]()
        if cfg is not None:
            return cfg
    return None


def get_providers_status() -> Dict[str, Any]:
    """返回各模型通道配置状态（仅返回脱敏 Key，绝不暴露明文）。"""
    reload_env()
    ds_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    gm_key = os.getenv("GEMINI_API_KEY", "").strip()
    return {
        "default_provider": os.getenv("LLM_PROVIDER", "auto").strip().lower(),
        "deepseek": {
            "configured": bool(ds_key),
            "model": os.getenv("DEEPSEEK_MODEL", "deepseek-chat").strip(),
            "base_url": os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").strip().rstrip("/"),
            "key_masked": _mask_key(ds_key),
        },
        "gemini": {
            "configured": bool(gm_key),
            "model": os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
            "base_url": os.getenv(
                "GEMINI_BASE_URL",
                "https://generativelanguage.googleapis.com/v1beta/openai",
            ).strip().rstrip("/"),
            "key_masked": _mask_key(gm_key),
        },
    }


def _is_deepseek_peak(now_bjt: datetime) -> bool:
    """DeepSeek 高峰时段：北京时间周一至周五 09:00-12:00 与 14:00-18:00。"""
    if now_bjt.weekday() >= 5:
        return False
    h = now_bjt.hour
    return (9 <= h < 12) or (14 <= h < 18)


def estimate_cost(
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    cache_hit_tokens: int = 0,
) -> Dict[str, Any]:
    """按官方常规费率估算单次调用人民币与美元费用。"""
    p = (provider or "").lower()
    m = (model or "").lower()
    miss_tokens = max(0, prompt_tokens - max(0, cache_hit_tokens))
    off_peak = False
    pricing_note = ""

    if p == "deepseek":
        peak = _is_deepseek_peak(datetime.now(BJT))
        off_peak = not peak
        factor = 1.0 if peak else 0.5
        if "pro" in m or "reasoner" in m or "r1" in m:
            in_rate, hit_rate, out_rate = 9.0, 0.30, 27.0
        else:
            in_rate, hit_rate, out_rate = 2.0, 0.04, 8.0
        cny = (
            (miss_tokens / 1_000_000.0) * in_rate * factor
            + (cache_hit_tokens / 1_000_000.0) * hit_rate * factor
            + (completion_tokens / 1_000_000.0) * out_rate * factor
        )
        usd = cny / USD_TO_CNY
        pricing_note = "DeepSeek 闲时半价" if off_peak else "DeepSeek 高峰时段费率"
        return {
            "est_cost_cny": round(cny, 6),
            "est_cost_usd": round(usd, 6),
            "off_peak": off_peak,
            "pricing_note": pricing_note,
        }

    if p == "gemini":
        if "flash-lite" in m:
            in_rate_usd, out_rate_usd = 0.10, 0.40
        elif "pro" in m:
            in_rate_usd, out_rate_usd = 1.25, 10.00
        else:
            in_rate_usd, out_rate_usd = 0.30, 2.50
        usd = (prompt_tokens / 1_000_000.0) * in_rate_usd + (completion_tokens / 1_000_000.0) * out_rate_usd
        cny = usd * USD_TO_CNY
        pricing_note = "按付费标准价估算（免费层或 $10 赠金优先抵扣）"
        return {
            "est_cost_cny": round(cny, 6),
            "est_cost_usd": round(usd, 6),
            "off_peak": False,
            "pricing_note": pricing_note,
        }

    # OpenAI 或其他兼容接口兜底估算
    usd = (prompt_tokens / 1_000_000.0) * 0.15 + (completion_tokens / 1_000_000.0) * 0.60
    cny = usd * USD_TO_CNY
    return {
        "est_cost_cny": round(cny, 6),
        "est_cost_usd": round(usd, 6),
        "off_peak": False,
        "pricing_note": "按通用轻量模型费率估算",
    }
