from __future__ import annotations

import os
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel

from .config import (
    BJT,
    ENV_PATH,
    OUTPUT_DIR,
    detect_lan_ip,
    get_feishu_config,
    get_feishu_status,
    get_llm_config,
    get_poll_interval_minutes,
    get_providers_status,
    get_timeline_url,
    get_x_status,
    reload_env,
)
from .enricher import fetch_article_text
from .notifier import push_events_to_feishu, send_feishu_test
from .x_collector import test_x_channel
from .storage import (
    get_db_summary,
    get_usage_totals,
    list_available_dates,
    load_compare_result,
    load_latest_payload,
    load_payload_by_date,
)

_PIPELINE_LOCK = threading.Lock()
_STOP_EVENT = threading.Event()
_POLL_THREAD: Optional[threading.Thread] = None

_POLL_STATE: Dict[str, Any] = {
    "is_refreshing": False,
    "last_refresh_at": None,
    "next_refresh_at": None,
    "last_error": "",
    "last_new_count": 0,
    "last_feishu_pushed": 0,
}


def _poll_loop() -> None:
    while not _STOP_EVENT.is_set():
        interval = get_poll_interval_minutes()
        if interval <= 0:
            _POLL_STATE["next_refresh_at"] = None
            if _STOP_EVENT.wait(timeout=30):
                break
            continue

        next_dt = datetime.now(BJT) + timedelta(minutes=interval)
        _POLL_STATE["next_refresh_at"] = next_dt.strftime("%H:%M:%S")
        # 等待间隔，每 10 秒响应一次退出或配置变化
        waited = 0
        target_sec = interval * 60
        while waited < target_sec and not _STOP_EVENT.is_set():
            step = min(10, target_sec - waited)
            if _STOP_EVENT.wait(timeout=step):
                return
            waited += step
            # 如果用户刚在网页把间隔改小或关闭，提前退出本轮等待
            cur_interval = get_poll_interval_minutes()
            if cur_interval <= 0 or cur_interval * 60 < target_sec:
                break

        if _STOP_EVENT.is_set() or get_poll_interval_minutes() <= 0:
            continue

        if _PIPELINE_LOCK.acquire(blocking=False):
            try:
                from .pipeline import run_pipeline

                _POLL_STATE["is_refreshing"] = True
                _POLL_STATE["last_error"] = ""
                payload, _ = run_pipeline(hours=24, enrich=True, disable_llm=False, force_refresh=False)
                _POLL_STATE["last_refresh_at"] = payload.get("generated_at")
                _POLL_STATE["last_new_count"] = int((payload.get("usage") or {}).get("newly_analyzed") or 0)
                _POLL_STATE["last_feishu_pushed"] = int((payload.get("notify") or {}).get("pushed_count") or 0)
            except Exception as exc:
                _POLL_STATE["last_error"] = str(exc)[:180]
            finally:
                _POLL_STATE["is_refreshing"] = False
                _PIPELINE_LOCK.release()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _POLL_THREAD
    _STOP_EVENT.clear()
    _POLL_THREAD = threading.Thread(target=_poll_loop, daemon=True, name="intel-auto-poll")
    _POLL_THREAD.start()
    try:
        yield
    finally:
        _STOP_EVENT.set()
        if _POLL_THREAD and _POLL_THREAD.is_alive():
            _POLL_THREAD.join(timeout=2.0)


app = FastAPI(title="美股 AI / 显卡 / 科技每日情报系统", version="2.0.0", lifespan=lifespan)


class ConfigUpdateRequest(BaseModel):
    default_provider: Optional[str] = None
    deepseek_api_key: Optional[str] = None
    deepseek_model: Optional[str] = None
    gemini_api_key: Optional[str] = None
    gemini_model: Optional[str] = None
    poll_interval_minutes: Optional[int] = None
    feishu_enabled: Optional[bool] = None
    feishu_webhook_url: Optional[str] = None
    feishu_secret: Optional[str] = None
    feishu_min_impact: Optional[str] = None
    clear_feishu_secret: Optional[bool] = None
    timeline_public_url: Optional[str] = None
    # X（推特）AI 大佬信号源配置
    x_auth_token: Optional[str] = None
    x_ct0: Optional[str] = None
    x_list_id: Optional[str] = None
    x_poll_interval_minutes: Optional[int] = None
    clear_x_credentials: Optional[bool] = None
    # 兼容 V1 简洁调用
    provider: Optional[str] = None
    api_key: Optional[str] = None


class XTestRequest(BaseModel):
    auth_token: Optional[str] = None
    ct0: Optional[str] = None
    list_id: Optional[str] = None


class FeishuTestRequest(BaseModel):
    webhook_url: Optional[str] = None
    secret: Optional[str] = None
    min_impact: Optional[str] = None
    timeline_url: Optional[str] = None


class DefaultProviderRequest(BaseModel):
    provider: str


class RefreshRequest(BaseModel):
    hours: int = 24
    enrich: bool = True
    use_llm: bool = True
    force: bool = False


class CompareRequest(BaseModel):
    sample_size: int = 12


def _upsert_env(updates: Dict[str, str]) -> None:
    lines: List[str] = []
    if ENV_PATH.exists():
        lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    existing_keys = set()
    new_lines: List[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        k = line.split("=", 1)[0].strip()
        if k in updates:
            new_lines.append(f"{k}={updates[k]}")
            existing_keys.add(k)
        else:
            new_lines.append(line)
    for k, v in updates.items():
        if k not in existing_keys:
            new_lines.append(f"{k}={v}")
    ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    reload_env()


def _build_deepdive_prompt(ev: Dict[str, Any], article_body: str) -> str:
    tickers = " / ".join(ev.get("tickers") or []) or "美股科技/半导体板块"
    links_lines = [
        f"- {s.get('source', '来源')} ({s.get('time_hhmm', '')}): {s.get('url', '')}"
        for s in (ev.get("related_sources") or [])
    ]
    if not links_lines and ev.get("primary_url"):
        links_lines.append(f"- {ev.get('primary_source', '来源')}: {ev.get('primary_url')}")
    links_text = "\n".join(links_lines)

    body_text = (article_body or ev.get("summary_cn") or ev.get("summary_original") or "").strip()
    social_line = (
        f"【信号来源】𝕏 大佬信号线（{ev.get('author_handle') or ev.get('primary_source', '')} · {ev.get('signal_type') or '高管表态'}）\n"
        if ev.get("track") == "social"
        else ""
    )
    return (
        "你是一位华尔街顶级科技与半导体首席分析师，同时擅长把复杂金融逻辑和数据做成直观的中文可视化图表。"
        "请结合你最新的联网检索能力，围绕下面这条情报为我输出**结构化研报 + 清晰数据表格 + 3 张中文配图**：\n\n"
        f"【事件时间（北京时间）】{ev.get('date_bjt', '')} {ev.get('time_hhmm', '')}\n"
        f"{social_line}"
        f"【中文标题】{ev.get('display_title', '')}\n"
        f"【英文原标题】{ev.get('title_original', '')}\n"
        f"【分类 / 初步方向】{ev.get('category', '')} / {ev.get('sentiment', '')}\n"
        f"【关联美股标的】{tickers}\n"
        f"【系统摘要】{ev.get('summary_cn', '')}\n\n"
        f"【原文/深度摘录】\n{body_text[:3500]}\n\n"
        f"【信源链接】\n{links_text}\n\n"
        "请严格按以下两部分输出：\n\n"
        "### 第一部分：深度研报与数据表格\n"
        "1. **一句话结论**：这件事到底发生了什么、是不是超预期？\n"
        "2. **事件全貌与关键时间线**：补齐背景、核心数字和各方表态。\n"
        "3. **核心数据对比表（Markdown 表格）**：把涉及的金额、市场份额、增速、估值、营收敞口、投票数等关键数据整理成一目了然的表格（如有缺失请主动联网补齐并标注来源时间）。\n"
        "4. **美股标的利好 / 利空与传导矩阵表（Markdown 表格）**：按列展示 `美股代码 | 产业链环节 | 利好/利空 | 核心传导逻辑 | 短期/中期催化与风险`（覆盖 " + tickers + " 及上下游）。\n"
        "5. **后续关键节点与风险点**：未来 1 周 / 1 个月要盯哪些日期、财报、政策节点或反制动作（不构成投资建议）。\n\n"
        "### 第二部分：请直接调用生图/绘图能力，生成以下 3 张高清中文配图\n"
        "（所有图均采用暗黑华尔街科技风，中文大字清晰、留白充足、不堆砌密密麻麻的小字，避免乱码）：\n"
        "- **图 1｜事件因果与产业链传导逻辑图（16:9 横屏信息图）**：用清晰的箭头与模块化色块画出「触发事件 → 政策/技术机制 → 上下游产业链（光刻/晶圆/GPU/云厂/AI模型）→ 对应美股标的（绿色利好 / 红色利空）」。\n"
        "- **图 2｜核心数据可视化图表（16:9 横屏）**：如果本事件有明确数据（份额、订单金额、出货量预测、涨跌幅或中国收入占比），直接生成高对比度柱状图/对比图/折线图并标注精确数字；若偏政策或战略博弈，则绘制「后续关键时间节点与博弈路线图」。\n"
        "- **图 3｜一图看懂美股影响速览卡（9:16 竖屏深色卡片）**：深蓝黑底发光科技风，包含顶部大标题 + 3 条核心结论 + 利好/利空美股代码标签 + 底部风险提示，方便手机保存查阅。"
    )


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    latest_html: Path = OUTPUT_DIR / "latest.html"
    if not latest_html.exists():
        return HTMLResponse(
            "<h1>尚未生成报告</h1><p>请先运行 <code>python main.py run</code></p>",
            status_code=200,
        )
    return HTMLResponse(latest_html.read_text(encoding="utf-8"))


@app.get("/manifest.webmanifest")
def manifest_file() -> Response:
    from .renderer import MANIFEST_JSON

    p = OUTPUT_DIR / "manifest.webmanifest"
    content = p.read_text(encoding="utf-8") if p.exists() else MANIFEST_JSON
    return Response(content=content, media_type="application/manifest+json")


@app.get("/icon.svg")
def icon_svg() -> Response:
    from .renderer import ICON_SVG

    p = OUTPUT_DIR / "icon.svg"
    content = p.read_text(encoding="utf-8") if p.exists() else ICON_SVG
    return Response(content=content, media_type="image/svg+xml")


@app.get("/api/latest")
def api_latest() -> JSONResponse:
    data = load_latest_payload()
    if data is None:
        raise HTTPException(status_code=404, detail="尚未生成数据，请先执行采集。")
    return JSONResponse(data)


@app.get("/api/dates")
def api_dates() -> Dict[str, List[str]]:
    return {"dates": list_available_dates()}


@app.get("/api/data/{date_str}")
def api_by_date(date_str: str) -> JSONResponse:
    data = load_payload_by_date(date_str)
    if data is None:
        raise HTTPException(status_code=404, detail=f"未找到日期 {date_str} 的数据。")
    return JSONResponse(data)


@app.get("/api/status")
def api_status() -> Dict[str, Any]:
    cfg = get_llm_config()
    latest = load_latest_payload()
    lan_ip = detect_lan_ip()
    return {
        "db": get_db_summary(),
        "available_dates": list_available_dates(),
        "latest_generated_at": latest.get("generated_at") if latest else None,
        "llm_configured": cfg is not None,
        "llm_provider": cfg.provider if cfg else None,
        "llm_model": cfg.model if cfg else None,
        "providers": get_providers_status(),
        "feishu": get_feishu_status(),
        "x_social": get_x_status(),
        "usage_totals": get_usage_totals(),
        "poll_interval_minutes": get_poll_interval_minutes(),
        "poll_state": dict(_POLL_STATE),
        "lan_url": f"http://{lan_ip}:8765" if lan_ip else "",
        "timeline_url": get_timeline_url(),
    }


@app.post("/api/config")
def api_config(req: ConfigUpdateRequest) -> Dict[str, Any]:
    updates: Dict[str, str] = {}

    # 兼容 V1 单个 provider/api_key 入参
    if req.provider and req.api_key:
        p = req.provider.strip().lower()
        k = req.api_key.strip()
        if p not in ("deepseek", "gemini"):
            raise HTTPException(status_code=400, detail="仅支持 deepseek 或 gemini")
        updates["LLM_PROVIDER"] = p
        if p == "deepseek":
            updates["DEEPSEEK_API_KEY"] = k
        else:
            updates["GEMINI_API_KEY"] = k

    if req.default_provider is not None:
        dp = req.default_provider.strip().lower()
        if dp not in ("auto", "deepseek", "gemini", "openai"):
            raise HTTPException(status_code=400, detail="default_provider 仅支持 auto / deepseek / gemini / openai")
        updates["LLM_PROVIDER"] = dp

    if req.deepseek_api_key and req.deepseek_api_key.strip():
        updates["DEEPSEEK_API_KEY"] = req.deepseek_api_key.strip()
        updates.setdefault("DEEPSEEK_BASE_URL", os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"))
    if req.deepseek_model and req.deepseek_model.strip():
        updates["DEEPSEEK_MODEL"] = req.deepseek_model.strip()

    if req.gemini_api_key and req.gemini_api_key.strip():
        updates["GEMINI_API_KEY"] = req.gemini_api_key.strip()
        updates.setdefault(
            "GEMINI_BASE_URL",
            os.getenv("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai"),
        )
    if req.gemini_model and req.gemini_model.strip():
        updates["GEMINI_MODEL"] = req.gemini_model.strip()

    if req.poll_interval_minutes is not None:
        iv = max(0, min(1440, int(req.poll_interval_minutes)))
        updates["POLL_INTERVAL_MINUTES"] = str(iv)

    if req.feishu_webhook_url is not None:
        wh = req.feishu_webhook_url.strip()
        if wh:
            if not wh.startswith(("http://", "https://")):
                raise HTTPException(status_code=400, detail="飞书 Webhook 地址必须以 http:// 或 https:// 开头")
            updates["FEISHU_WEBHOOK_URL"] = wh

    if req.feishu_enabled is not None:
        updates["FEISHU_ENABLED"] = "1" if req.feishu_enabled else "0"

    if req.clear_feishu_secret:
        updates["FEISHU_SECRET"] = ""
    elif req.feishu_secret is not None and req.feishu_secret.strip():
        updates["FEISHU_SECRET"] = req.feishu_secret.strip()

    if req.feishu_min_impact is not None:
        imp = req.feishu_min_impact.strip().lower()
        if imp not in ("high", "medium", "all"):
            raise HTTPException(status_code=400, detail="feishu_min_impact 仅支持 high / medium / all")
        updates["FEISHU_MIN_IMPACT"] = imp

    if req.timeline_public_url is not None:
        tl = req.timeline_public_url.strip()
        if tl and not tl.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="完整时间轴跳转地址必须以 http:// 或 https:// 开头（或留空自动检测）")
        updates["TIMELINE_PUBLIC_URL"] = tl

    if req.clear_x_credentials:
        updates["X_AUTH_TOKEN"] = ""
        updates["X_CT0"] = ""
        updates["X_LIST_ID"] = ""
    else:
        if req.x_auth_token is not None and req.x_auth_token.strip():
            updates["X_AUTH_TOKEN"] = req.x_auth_token.strip()
        if req.x_ct0 is not None and req.x_ct0.strip():
            updates["X_CT0"] = req.x_ct0.strip()
        if req.x_list_id is not None:
            lid = req.x_list_id.strip()
            if lid and not lid.isdigit():
                raise HTTPException(status_code=400, detail="X_LIST_ID 应为纯数字列表 ID（如 URL 中 /i/lists/ 后的数字）")
            if lid:
                updates["X_LIST_ID"] = lid

    if req.x_poll_interval_minutes is not None:
        xiv = max(5, min(1440, int(req.x_poll_interval_minutes)))
        updates["X_POLL_INTERVAL_MINUTES"] = str(xiv)

    if updates:
        _upsert_env(updates)

    return {
        "ok": True,
        "providers": get_providers_status(),
        "feishu": get_feishu_status(),
        "x_social": get_x_status(),
        "poll_interval_minutes": get_poll_interval_minutes(),
    }


@app.post("/api/x/test")
def api_x_test(req: XTestRequest | None = None) -> Dict[str, Any]:
    opts = req or XTestRequest()
    res = test_x_channel(
        auth_token=opts.auth_token,
        ct0=opts.ct0,
        list_id=opts.list_id,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("message") or "X 信号通道测试失败")
    return res


@app.post("/api/feishu/test")
def api_feishu_test(req: FeishuTestRequest | None = None) -> Dict[str, Any]:
    opts = req or FeishuTestRequest()
    cfg = get_llm_config()
    model_label = f"{cfg.provider} / {cfg.model}" if cfg else "规则引擎（未配置大模型 Key）"
    res = send_feishu_test(
        webhook_url=opts.webhook_url,
        secret=opts.secret,
        model_label=model_label,
        poll_interval=get_poll_interval_minutes(),
        min_impact=opts.min_impact,
        timeline_url=opts.timeline_url,
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("message") or "飞书测试发送失败")
    return res


@app.post("/api/feishu/push-latest")
def api_feishu_push_latest() -> Dict[str, Any]:
    latest = load_latest_payload()
    if latest is None:
        raise HTTPException(status_code=404, detail="尚未生成情报数据，请先执行一次采集。")
    f_cfg = get_feishu_config()
    if not f_cfg.webhook_url:
        raise HTTPException(status_code=400, detail="尚未配置飞书 Webhook 地址，请先填写并点击「保存设置」。")
    res = push_events_to_feishu(latest, force_digest=True)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("message") or "推送今日重点失败")
    return res


@app.post("/api/default-provider")
def api_default_provider(req: DefaultProviderRequest) -> Dict[str, Any]:
    p = req.provider.strip().lower()
    if p not in ("auto", "deepseek", "gemini"):
        raise HTTPException(status_code=400, detail="仅支持 auto / deepseek / gemini")
    _upsert_env({"LLM_PROVIDER": p})
    return {"ok": True, "default_provider": p, "providers": get_providers_status()}


@app.post("/api/refresh")
def api_refresh(req: RefreshRequest | None = None) -> JSONResponse:
    from .pipeline import run_pipeline

    opts = req or RefreshRequest()
    if not _PIPELINE_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="后台正在采集更新中，请稍后再试。")
    try:
        _POLL_STATE["is_refreshing"] = True
        _POLL_STATE["last_error"] = ""
        payload, _paths = run_pipeline(
            hours=opts.hours,
            enrich=opts.enrich,
            disable_llm=not opts.use_llm,
            force_refresh=opts.force,
        )
        _POLL_STATE["last_refresh_at"] = payload.get("generated_at")
        _POLL_STATE["last_new_count"] = int((payload.get("usage") or {}).get("newly_analyzed") or 0)
        _POLL_STATE["last_feishu_pushed"] = int((payload.get("notify") or {}).get("pushed_count") or 0)
        return JSONResponse(payload)
    finally:
        _POLL_STATE["is_refreshing"] = False
        _PIPELINE_LOCK.release()


@app.post("/api/compare")
def api_compare(req: CompareRequest | None = None) -> JSONResponse:
    from .pipeline import run_ab_compare

    opts = req or CompareRequest()
    if not _PIPELINE_LOCK.acquire(timeout=2):
        raise HTTPException(status_code=409, detail="后台正在执行采集任务，请稍后再运行对比。")
    try:
        result = run_ab_compare(sample_size=opts.sample_size)
        return JSONResponse(result)
    finally:
        _PIPELINE_LOCK.release()


@app.get("/api/compare/latest")
def api_compare_latest() -> JSONResponse:
    data = load_compare_result()
    if data is None:
        raise HTTPException(status_code=404, detail="尚未运行过双模型对比测试。")
    return JSONResponse(data)


@app.post("/api/deepdive/{event_id}")
def api_deepdive(event_id: str) -> JSONResponse:
    latest = load_latest_payload()
    if not latest:
        raise HTTPException(status_code=404, detail="尚未生成情报数据。")
    target = next((e for e in (latest.get("events") or []) if e.get("id") == event_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="未找到该事件。")

    article_body = str(target.get("scraped_excerpt") or "").strip()
    fetched_live = False
    if len(article_body) < 280 and target.get("primary_url"):
        live_text = fetch_article_text(str(target["primary_url"]), max_len=3500)
        if len(live_text) >= 120:
            article_body = live_text
            fetched_live = True

    prompt = _build_deepdive_prompt(target, article_body)
    return JSONResponse(
        {
            "ok": True,
            "event_id": event_id,
            "fetched_live": fetched_live,
            "prompt": prompt,
        }
    )
