from __future__ import annotations

import argparse
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


def cmd_run(args: argparse.Namespace) -> None:
    from src.pipeline import run_pipeline

    provider = None if args.provider == "auto" else args.provider
    payload, paths = run_pipeline(
        hours=args.hours,
        target_date=args.date,
        enrich=not args.no_enrich,
        disable_llm=args.no_llm,
        max_events=args.max_events,
        provider_override=provider,
        force_refresh=args.force,
        notify=not args.no_notify,
    )
    u = payload.get("usage") or {}
    totals = (payload.get("usage_totals") or {}).get("month") or {}
    print(f"\n=== 采集分析完成（{payload['label_date']} 北京时间）===")
    print(f"信源健康：{payload['sources_ok']} / {payload['sources_total']}")
    print(
        f"原始条数：{payload['raw_count']} -> 去重精选：{payload['event_count']} 条"
        f"（正式新闻 {payload.get('news_count', 0)} 条 ｜ 𝕏 大佬信号 {payload.get('social_count', 0)} 条，"
        f"其中 {payload.get('promoted_social_count', 0)} 条破格升级至正式新闻线）"
    )
    print(f"增量缓存：命中 {u.get('cached_hits', 0)} 条 / 新分析 {u.get('newly_analyzed', 0)} 条")
    print(f"Scrapling 深度正文：{payload['enriched_count']} 篇")
    print(f"分析模式：{payload['model_label']}")
    print(
        f"本次消耗：Tokens {u.get('total_tokens', 0)} (输入 {u.get('prompt_tokens', 0)} / 输出 {u.get('completion_tokens', 0)}) "
        f"| 预估 ¥{float(u.get('est_cost_cny', 0)):.4f} (${float(u.get('est_cost_usd', 0)):.5f})"
        f"{' [' + u['pricing_note'] + ']' if u.get('pricing_note') else ''}"
    )
    print(
        f"本月累计：Tokens {totals.get('total_tokens', 0)} | 预估 ¥{float(totals.get('est_cost_cny', 0)):.4f} "
        f"(${float(totals.get('est_cost_usd', 0)):.5f})"
    )
    notify = payload.get("notify") or {}
    if notify.get("enabled") or notify.get("attempted"):
        print(f"飞书推送：{notify.get('message', '')}")
    if payload["warnings"]:
        for w in payload["warnings"]:
            print(f"[警告] {w}")
    print(f"HTML 时间轴：{paths['latest_html']}")
    print(f"Markdown 简报：{paths['latest_md']}")
    print(f"JSON 数据：{paths['latest_json']}")


def cmd_compare(args: argparse.Namespace) -> None:
    from src.pipeline import run_ab_compare

    print(f"正在使用最近一批 {args.sample} 条高优新闻运行 Gemini vs DeepSeek 对比测试...")
    res = run_ab_compare(sample_size=args.sample)
    print(f"\n=== 双模型对比完成（样本 {res['sample_size']} 条）===")
    for p in ("gemini", "deepseek"):
        info = res["providers"][p]
        if not info["ok"]:
            print(f"[{p}] 未完成：{info['error']}")
        else:
            u = info["usage"]
            print(
                f"[{p}] {info['model_label']} | 耗时 {u.get('duration_sec', 0)}s | "
                f"Tokens {u.get('total_tokens', 0)} (输入 {u.get('prompt_tokens', 0)} / 输出 {u.get('completion_tokens', 0)}) | "
                f"预估 ¥{float(u.get('est_cost_cny', 0)):.4f} (${float(u.get('est_cost_usd', 0)):.5f})"
            )
    print("对比结果已保存到 output/compare_latest.json，可在网页中点击「⚖️ 双模型对比」查看。")


def cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn
    from src.config import detect_lan_ip, get_poll_interval_minutes, get_server_host

    if args.interval is not None:
        os.environ["POLL_INTERVAL_MINUTES"] = str(max(0, args.interval))
    bind_host = args.host or get_server_host()
    interval = get_poll_interval_minutes()
    lan_ip = detect_lan_ip()
    print(f"启动本地服务：监听 {bind_host}:{args.port}（本机 http://127.0.0.1:{args.port}）")
    if lan_ip:
        print(f"手机同 Wi-Fi 访问：http://{lan_ip}:{args.port}")
    print(f"后台增量轮询：{'每 ' + str(interval) + ' 分钟自动刷新一次' if interval > 0 else '已关闭'}")
    uvicorn.run("src.server:app", host=bind_host, port=args.port, reload=False)


def cmd_feishu_test(_args: argparse.Namespace) -> None:
    from src.config import get_llm_config, get_poll_interval_minutes
    from src.notifier import send_feishu_test

    cfg = get_llm_config()
    model_label = f"{cfg.provider} / {cfg.model}" if cfg else "规则引擎（未配置大模型 Key）"
    res = send_feishu_test(model_label=model_label, poll_interval=get_poll_interval_minutes())
    print(f"[飞书测试] {res.get('message', '')}")
    if not res.get("ok"):
        sys.exit(1)


def cmd_feishu_push(args: argparse.Namespace) -> None:
    from src.notifier import push_events_to_feishu
    from src.storage import load_latest_payload

    latest = load_latest_payload()
    if not latest:
        print("[飞书推送] 尚未生成情报数据，请先运行 python main.py run")
        sys.exit(1)
    res = push_events_to_feishu(latest, force_digest=True, max_items=args.max_items)
    print(f"[飞书推送] {res.get('message', '')}")
    if not res.get("ok"):
        sys.exit(1)


def cmd_status(_args: argparse.Namespace) -> None:
    from src.config import (
        detect_proxy,
        get_feishu_status,
        get_llm_config,
        get_poll_interval_minutes,
        get_providers_status,
        get_x_status,
    )
    from src.storage import get_db_summary, get_usage_totals, list_available_dates

    cfg = get_llm_config()
    ps = get_providers_status()
    fs = get_feishu_status()
    xs = get_x_status()
    proxy = detect_proxy()
    db = get_db_summary()
    totals = get_usage_totals()
    dates = list_available_dates()

    print("=== 系统状态 ===")
    print(f"代理配置：{proxy or '直连（未检测到代理）'}")
    print(f"默认通道：{ps['default_provider']} -> 当前生效：{f'{cfg.provider} / {cfg.model}' if cfg else '未配置'}")
    print(f"  Gemini  ：{'已配置 ' + ps['gemini']['key_masked'] if ps['gemini']['configured'] else '未配置'} ({ps['gemini']['model']})")
    print(f"  DeepSeek：{'已配置 ' + ps['deepseek']['key_masked'] if ps['deepseek']['configured'] else '未配置'} ({ps['deepseek']['model']})")
    print(f"后台轮询：每 {get_poll_interval_minutes()} 分钟增量刷新")
    fs_state = "已开启" if fs["enabled"] else ("已配置但暂停" if fs["configured"] else "未配置")
    fs_detail = f" ｜ {fs['webhook_masked']} ｜ 门槛 {fs['min_impact']}" if fs["configured"] else ""
    print(f"飞书推送：{fs_state}{fs_detail} ｜ 累计已推 {db.get('feishu_pushed', 0)} 条")
    if fs.get("lan_url"):
        print(f"手机局域网时间轴：{fs['lan_url']}")
    if fs.get("timeline_url_effective"):
        print(f"飞书卡片跳转地址：{fs['timeline_url_effective']}")
    x_detail = f" ｜ List {xs['list_id']} ({xs['auth_token_masked']})" if xs["list_configured"] else ""
    print(f"𝕏 信号线：{xs['mode_label']}{x_detail}")
    print(f"数据库运行记录：{db['runs']} 次 ｜ 增量缓存条数：{db['cached_entries']} 条")
    t_day = totals["today"]
    t_mon = totals["month"]
    print(f"今日累计：{t_day['runs']} 次 | Tokens {t_day['total_tokens']} | 预估 ¥{t_day['est_cost_cny']:.4f} (${t_day['est_cost_usd']:.5f})")
    print(f"本月累计：{t_mon['runs']} 次 | Tokens {t_mon['total_tokens']} | 预估 ¥{t_mon['est_cost_cny']:.4f} (${t_mon['est_cost_usd']:.5f})")
    print(f"已有历史报告日期：{', '.join(dates) if dates else '暂无'}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="美股 AI / 显卡 / 科技每日情报时间轴系统 V2")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="抓取最新情报并生成时间轴报告（默认增量缓存）")
    p_run.add_argument("--hours", type=int, default=24, help="回溯小时数（默认 24）")
    p_run.add_argument("--date", type=str, default=None, help="指定北京时间日期 YYYY-MM-DD")
    p_run.add_argument("--max-events", type=int, default=45, help="时间轴最多保留事件数（默认 45）")
    p_run.add_argument("--provider", type=str, choices=["auto", "gemini", "deepseek"], default="auto")
    p_run.add_argument("--force", action="store_true", help="忽略增量缓存，强制全量重新分析")
    p_run.add_argument("--no-enrich", action="store_true", help="跳过 Scrapling 正文深抓")
    p_run.add_argument("--no-llm", action="store_true", help="强制跳过 LLM，使用规则模式")
    p_run.add_argument("--no-notify", action="store_true", help="本次运行跳过飞书推送")
    p_run.set_defaults(func=cmd_run)

    p_ft = sub.add_parser("feishu-test", help="向 .env 中配置的飞书机器人发送测试卡片")
    p_ft.set_defaults(func=cmd_feishu_test)

    p_fp = sub.add_parser("feishu-push", help="立即推送最新报告中的重点速览卡到飞书")
    p_fp.add_argument("--max-items", type=int, default=None, help="速览卡最多展示条数（默认 8）")
    p_fp.set_defaults(func=cmd_feishu_push)

    p_cmp = sub.add_parser("compare", help="使用同一批新闻对比 Gemini 与 DeepSeek")
    p_cmp.add_argument("--sample", type=int, default=12, help="对比样本条数（默认 12）")
    p_cmp.set_defaults(func=cmd_compare)

    p_serve = sub.add_parser("serve", help="启动本地暗黑时间轴 Web 服务（含自动轮询）")
    p_serve.add_argument("--host", type=str, default=None, help="监听地址（默认读取 SERVER_HOST 或 0.0.0.0）")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--interval", type=int, default=None, help="后台增量轮询分钟数（0 关闭）")
    p_serve.set_defaults(func=cmd_serve)

    p_status = sub.add_parser("status", help="查看当前系统、API 与费用统计状态")
    p_status.set_defaults(func=cmd_status)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
