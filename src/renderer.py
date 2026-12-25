from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from .config import OUTPUT_DIR, ensure_dirs

_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="theme-color" content="#05080f">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<link rel="icon" type="image/svg+xml" href="icon.svg">
<link rel="manifest" href="manifest.webmanifest">
<title>美股 AI / 显卡 / 科技每日情报时间轴</title>
<style>
  :root {
    --bg: #05080f;
    --bg-panel: #0b1120;
    --bg-card: #0e1629;
    --bg-hover: #14203a;
    --line-cyan: #58a6ff;
    --dot-core: #e6f4ff;
    --dot-glow: rgba(88, 178, 255, 0.92);
    --rail-glow: rgba(56, 152, 255, 0.45);
    --text-main: #f3f7ff;
    --text-dim: #8ea0be;
    --text-time: #e2ecff;
    --border: rgba(120, 160, 220, 0.16);
    --good: #2ecc71;
    --bad: #ff6b6b;
    --watch: #f7b955;
    --neutral: #8ea0be;
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }

  body {
    background: radial-gradient(circle at 18% 10%, #0d1830 0%, var(--bg) 52%, #03050a 100%);
    color: var(--text-main);
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", "Segoe UI", sans-serif;
    min-height: 100vh;
    line-height: 1.5;
  }

  .container {
    max-width: 1080px;
    margin: 0 auto;
    padding: 26px 20px 64px;
  }

  /* 顶部栏 */
  .hero {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: flex-start;
    gap: 14px;
    margin-bottom: 18px;
    padding-bottom: 16px;
    border-bottom: 1px solid var(--border);
  }

  .hero-title h1 {
    font-size: 22px;
    font-weight: 700;
    letter-spacing: 0.4px;
    display: flex;
    align-items: center;
    gap: 10px;
  }

  .live-dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: #61c7ff;
    box-shadow: 0 0 12px #61c7ff, 0 0 22px rgba(97, 199, 255, 0.7);
    display: inline-block;
  }

  .hero-sub {
    color: var(--text-dim);
    font-size: 12.5px;
    margin-top: 6px;
  }

  .hero-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
  }

  .btn {
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid var(--border);
    color: var(--text-main);
    padding: 7px 12px;
    border-radius: 8px;
    font-size: 12.5px;
    cursor: pointer;
    transition: all 0.16s ease;
    text-decoration: none;
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .btn:hover { background: var(--bg-hover); border-color: rgba(120, 180, 255, 0.45); }
  .btn.primary {
    background: rgba(74, 158, 255, 0.18);
    border-color: rgba(97, 199, 255, 0.55);
    color: #d8eeff;
  }
  .btn.primary:hover { background: rgba(74, 158, 255, 0.3); }
  .btn.warn {
    background: rgba(247, 185, 85, 0.14);
    border-color: rgba(247, 185, 85, 0.48);
    color: #ffe2a8;
  }
  .btn.good {
    background: rgba(56, 217, 169, 0.14);
    border-color: rgba(56, 217, 169, 0.48);
    color: #b4ffea;
  }
  .btn.sm { padding: 3px 9px; font-size: 11px; border-radius: 6px; }
  .btn:disabled { opacity: 0.55; cursor: wait; }

  /* 双轨视图切换条 */
  .track-switcher-bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 14px;
  }
  .track-switcher {
    display: inline-flex;
    background: rgba(11, 17, 32, 0.92);
    border: 1px solid rgba(120, 160, 220, 0.24);
    border-radius: 12px;
    padding: 4px;
    gap: 4px;
  }
  .track-btn {
    background: transparent;
    border: 1px solid transparent;
    color: var(--text-dim);
    padding: 7px 15px;
    border-radius: 9px;
    font-size: 13.5px;
    font-weight: 600;
    cursor: pointer;
    transition: all 0.16s ease;
    display: inline-flex;
    align-items: center;
    gap: 7px;
  }
  .track-btn:hover { color: var(--text-main); background: rgba(255, 255, 255, 0.04); }
  .track-btn.active-news {
    color: #eaf5ff;
    background: rgba(74, 158, 255, 0.22);
    border-color: rgba(97, 199, 255, 0.55);
    box-shadow: 0 0 14px rgba(88, 166, 255, 0.2);
  }
  .track-btn.active-social {
    color: #f3ebff;
    background: rgba(151, 117, 250, 0.24);
    border-color: rgba(177, 151, 252, 0.58);
    box-shadow: 0 0 14px rgba(151, 117, 250, 0.24);
  }
  .track-count {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 11px;
    padding: 1px 6px;
    border-radius: 99px;
    background: rgba(255, 255, 255, 0.1);
    color: #e6f2ff;
  }
  .track-promo-pill {
    font-size: 11px;
    padding: 2px 8px;
    border-radius: 99px;
    background: rgba(177, 151, 252, 0.14);
    border: 1px solid rgba(177, 151, 252, 0.36);
    color: #d8c8ff;
  }
  .track-channel-info {
    font-size: 11.5px;
    color: var(--text-dim);
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }

  /* 指标卡片 */
  .stats {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(165px, 1fr));
    gap: 10px;
    margin-bottom: 16px;
  }
  .stat {
    background: rgba(14, 22, 41, 0.72);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 13px;
  }
  .stat-label { font-size: 11px; color: var(--text-dim); }
  .stat-val { font-size: 15px; font-weight: 600; margin-top: 3px; color: #f5f9ff; }
  .stat-val.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
  .stat-sub { font-size: 10.5px; color: #7e93b5; margin-top: 2px; }

  .banner {
    background: rgba(247, 185, 85, 0.09);
    border: 1px solid rgba(247, 185, 85, 0.34);
    border-radius: 10px;
    padding: 10px 14px;
    font-size: 12.5px;
    color: #f6d594;
    margin-bottom: 16px;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
  }

  /* 筛选栏 */
  .controls {
    background: rgba(11, 17, 32, 0.85);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px 14px;
    margin-bottom: 22px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .ctrl-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }

  .tabs { display: flex; flex-wrap: wrap; gap: 6px; }
  .tab {
    background: transparent;
    border: 1px solid transparent;
    color: var(--text-dim);
    padding: 5px 11px;
    border-radius: 999px;
    font-size: 12.5px;
    cursor: pointer;
    transition: all 0.15s ease;
  }
  .tab:hover { color: var(--text-main); background: rgba(255,255,255,0.05); }
  .tab.active {
    color: #e9f5ff;
    background: rgba(88, 166, 255, 0.2);
    border-color: rgba(88, 166, 255, 0.55);
  }

  .search-input {
    background: rgba(5, 8, 15, 0.75);
    border: 1px solid var(--border);
    color: var(--text-main);
    padding: 6px 11px;
    border-radius: 8px;
    font-size: 12.5px;
    width: 220px;
    outline: none;
  }
  .search-input:focus { border-color: rgba(88, 166, 255, 0.65); }

  .ticker-bar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .ticker-bar-label { font-size: 11.5px; color: var(--text-dim); margin-right: 2px; }
  .chip {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 11px;
    padding: 3px 8px;
    border-radius: 6px;
    background: rgba(255,255,255,0.04);
    border: 1px solid var(--border);
    color: #b7c8e5;
    cursor: pointer;
  }
  .chip:hover { border-color: rgba(88, 166, 255, 0.5); color: #fff; }
  .chip.active { background: rgba(56, 217, 169, 0.18); border-color: rgba(56, 217, 169, 0.6); color: #b8ffea; }

  /* 核心时间轴 */
  .timeline-wrap { position: relative; padding: 10px 0 8px; }

  .timeline-item {
    display: grid;
    grid-template-columns: 74px 28px 1fr;
    align-items: flex-start;
    position: relative;
  }

  .tl-time {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 18px;
    font-weight: 500;
    color: var(--text-time);
    text-align: right;
    padding-right: 8px;
    padding-top: 8px;
    letter-spacing: 0.5px;
    user-select: all;
  }
  .tl-date-sub {
    display: block;
    font-size: 10px;
    color: #6f82a3;
    font-weight: 400;
    margin-top: 1px;
  }

  .tl-rail { position: relative; display: flex; justify-content: center; align-self: stretch; }
  .tl-rail::before {
    content: "";
    position: absolute;
    top: 0;
    bottom: 0;
    width: 2px;
    background: linear-gradient(180deg, rgba(88,166,255,0.75), rgba(88,166,255,0.5));
    box-shadow: 0 0 10px var(--rail-glow);
  }
  .timeline-item:first-child .tl-rail::before { top: 18px; }
  .timeline-item:last-child .tl-rail::before { bottom: calc(100% - 22px); }

  .tl-dot {
    position: relative;
    z-index: 2;
    margin-top: 15px;
    width: 11px;
    height: 11px;
    border-radius: 50%;
    background: var(--dot-core);
    box-shadow: 0 0 0 3px rgba(88, 178, 255, 0.25), 0 0 14px 3px var(--dot-glow);
  }
  .tl-dot.high {
    width: 13px;
    height: 13px;
    margin-top: 14px;
    background: #ffffff;
    box-shadow: 0 0 0 4px rgba(105, 195, 255, 0.34), 0 0 18px 5px rgba(90, 185, 255, 1);
  }
  .tl-dot.low {
    width: 9px;
    height: 9px;
    margin-top: 16px;
    opacity: 0.72;
    box-shadow: 0 0 8px rgba(88, 166, 255, 0.65);
  }

  .tl-body { padding: 6px 0 16px 14px; min-width: 0; }

  .tl-card {
    background: rgba(14, 22, 41, 0.56);
    border: 1px solid rgba(120, 160, 220, 0.12);
    border-radius: 10px;
    padding: 11px 15px;
    cursor: pointer;
    transition: all 0.16s ease;
  }
  .tl-card:hover {
    background: rgba(20, 32, 58, 0.8);
    border-color: rgba(100, 175, 255, 0.38);
  }

  .tl-head-row {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
  }

  .tl-headline {
    font-size: 16.5px;
    font-weight: 600;
    color: #f6f9ff;
    line-height: 1.45;
  }

  .tl-copy-btn {
    flex-shrink: 0;
    background: rgba(88, 166, 255, 0.1);
    border: 1px solid rgba(88, 166, 255, 0.32);
    color: #b7dcff;
    font-size: 11.5px;
    padding: 3px 9px;
    border-radius: 6px;
    cursor: pointer;
    transition: all 0.15s ease;
    white-space: nowrap;
  }
  .tl-copy-btn:hover {
    background: rgba(88, 166, 255, 0.25);
    border-color: rgba(120, 195, 255, 0.65);
    color: #ffffff;
  }

  .tl-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    margin-top: 8px;
  }

  .badge { font-size: 11px; padding: 2px 7px; border-radius: 5px; font-weight: 500; }
  .badge-cat-AI圈 { background: rgba(124,156,255,0.16); color: #b8c9ff; border: 1px solid rgba(124,156,255,0.34); }
  .badge-cat-显卡芯片 { background: rgba(56,217,169,0.14); color: #96f2d7; border: 1px solid rgba(56,217,169,0.34); }
  .badge-cat-美股政策 { background: rgba(255,135,135,0.15); color: #ffc0c0; border: 1px solid rgba(255,135,135,0.34); }
  .badge-cat-巨头财报 { background: rgba(255,212,59,0.14); color: #ffec99; border: 1px solid rgba(255,212,59,0.34); }
  .badge-cat-科技前沿 { background: rgba(102,217,232,0.14); color: #a8eef7; border: 1px solid rgba(102,217,232,0.32); }

  .badge-senti-利好 { color: var(--good); background: rgba(46,204,113,0.12); border: 1px solid rgba(46,204,113,0.3); }
  .badge-senti-利空 { color: var(--bad); background: rgba(255,107,107,0.12); border: 1px solid rgba(255,107,107,0.3); }
  .badge-senti-关注 { color: var(--watch); background: rgba(247,185,85,0.12); border: 1px solid rgba(247,185,85,0.3); }
  .badge-senti-中性 { color: var(--neutral); background: rgba(142,160,190,0.1); border: 1px solid rgba(142,160,190,0.22); }

  .badge-high { background: rgba(97, 199, 255, 0.2); color: #d0f0ff; border: 1px solid rgba(97, 199, 255, 0.52); }
  .badge-promoted {
    background: linear-gradient(90deg, rgba(151, 117, 250, 0.28), rgba(88, 166, 255, 0.28));
    color: #efe6ff;
    border: 1px solid rgba(186, 158, 255, 0.62);
    font-weight: 600;
  }
  .badge-handle {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 11px;
    padding: 2px 7px;
    border-radius: 5px;
    background: rgba(255, 255, 255, 0.08);
    color: #eaf2ff;
    border: 1px solid rgba(177, 197, 232, 0.3);
  }
  .badge-sig-官方发布 { background: rgba(56, 217, 169, 0.16); color: #96f2d7; border: 1px solid rgba(56, 217, 169, 0.42); }
  .badge-sig-高管表态 { background: rgba(247, 185, 85, 0.15); color: #ffe09e; border: 1px solid rgba(247, 185, 85, 0.42); }
  .badge-sig-前瞻暗示 { background: rgba(177, 151, 252, 0.16); color: #dccbff; border: 1px solid rgba(177, 151, 252, 0.42); }
  .badge-cache { font-size: 10.5px; color: #8ea0be; padding: 1px 6px; border-radius: 4px; border: 1px solid rgba(142,160,190,0.22); }
  .badge-ticker {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 11px;
    padding: 2px 6px;
    border-radius: 4px;
    background: rgba(255, 255, 255, 0.06);
    color: #dce9ff;
    border: 1px solid rgba(255, 255, 255, 0.12);
  }
  .badge-scrapling {
    font-size: 10.5px;
    color: #8ce99a;
    padding: 1px 6px;
    border-radius: 4px;
    border: 1px solid rgba(140, 233, 154, 0.3);
    background: rgba(140, 233, 154, 0.08);
  }
  .source-text { font-size: 11.5px; color: var(--text-dim); margin-left: auto; }

  .tl-detail {
    display: none;
    margin-top: 11px;
    padding-top: 11px;
    border-top: 1px dashed rgba(120, 160, 220, 0.2);
    font-size: 13px;
    color: #c8d7f0;
  }
  .tl-card.open .tl-detail { display: block; }
  .tl-detail p { margin-bottom: 7px; }
  .tl-detail strong { color: #eef5ff; }
  .excerpt-box {
    background: rgba(4, 7, 14, 0.72);
    border-left: 2px solid rgba(88, 166, 255, 0.6);
    padding: 8px 11px;
    border-radius: 0 6px 6px 0;
    font-size: 12px;
    color: #9cb2d4;
    margin: 8px 0;
    max-height: 150px;
    overflow-y: auto;
    white-space: pre-wrap;
  }
  .links-row { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 8px; align-items: center; }
  .links-row a { color: #7cc4ff; text-decoration: none; font-size: 12px; }
  .links-row a:hover { text-decoration: underline; }

  /* 极简截图模式 */
  body.compact-mode .container { max-width: 720px; }
  body.compact-mode .stats,
  body.compact-mode .banner,
  body.compact-mode .track-channel-info,
  body.compact-mode .ticker-bar,
  body.compact-mode .tl-meta,
  body.compact-mode .tl-copy-btn,
  body.compact-mode .tl-date-sub { display: none; }
  body.compact-mode .timeline-wrap {
    background: #02040a;
    border: 1px solid rgba(88,166,255,0.16);
    border-radius: 14px;
    padding: 26px 26px;
    box-shadow: 0 0 60px rgba(0, 0, 0, 0.6);
  }
  body.compact-mode .timeline-item { grid-template-columns: 78px 34px 1fr; }
  body.compact-mode .tl-time { font-size: 20px; padding-top: 10px; }
  body.compact-mode .tl-dot { margin-top: 18px; }
  body.compact-mode .tl-body { padding: 9px 0 18px 16px; }
  body.compact-mode .tl-card { background: transparent; border: none; padding: 0; }
  body.compact-mode .tl-card:hover { background: transparent; }
  body.compact-mode .tl-headline { font-size: 20px; font-weight: 500; color: #f8fbff; letter-spacing: 0.2px; }

  .empty { text-align: center; padding: 48px 16px; color: var(--text-dim); border: 1px dashed var(--border); border-radius: 12px; }

  .footer-sources {
    margin-top: 28px;
    padding-top: 16px;
    border-top: 1px solid var(--border);
    font-size: 12px;
    color: var(--text-dim);
  }
  .src-grid { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
  .src-pill { padding: 3px 8px; border-radius: 6px; background: rgba(255,255,255,0.04); border: 1px solid var(--border); font-size: 11px; }
  .src-pill.ok { color: #96f2d7; border-color: rgba(56,217,169,0.28); }
  .src-pill.err { color: #ffa8a8; border-color: rgba(255,107,107,0.34); }

  /* 弹窗通用 */
  .modal-mask {
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.76);
    z-index: 100;
    align-items: center;
    justify-content: center;
    padding: 16px;
  }
  .modal-mask.open { display: flex; }
  .modal {
    background: #0c1426;
    border: 1px solid rgba(97, 199, 255, 0.35);
    border-radius: 14px;
    padding: 20px 22px;
    width: 100%;
    max-width: 520px;
    max-height: 88vh;
    overflow-y: auto;
    box-shadow: 0 20px 60px rgba(0, 0, 0, 0.65);
  }
  .modal.wide { max-width: 980px; }
  .modal h2 { font-size: 17px; margin-bottom: 6px; display: flex; justify-content: space-between; align-items: center; }
  .modal p.desc { font-size: 12.5px; color: var(--text-dim); margin-bottom: 14px; }
  .field { margin-bottom: 12px; }
  .field label { display: block; font-size: 12px; color: #b7c8e5; margin-bottom: 5px; }
  .field-row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .field select, .field input, .field textarea {
    width: 100%;
    background: #050912;
    border: 1px solid var(--border);
    color: var(--text-main);
    padding: 8px 10px;
    border-radius: 8px;
    font-size: 12.5px;
    font-family: inherit;
  }
  .field textarea { min-height: 220px; line-height: 1.5; font-size: 12px; }
  .status-pill {
    display: inline-block;
    font-size: 10.5px;
    padding: 1px 6px;
    border-radius: 99px;
    margin-left: 6px;
  }
  .status-pill.on { background: rgba(56,217,169,0.16); color: #96f2d7; }
  .status-pill.off { background: rgba(255,135,135,0.14); color: #ffc0c0; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; flex-wrap: wrap; }

  /* A/B 对比视图 */
  .cmp-summary {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
    margin-bottom: 16px;
  }
  .cmp-box {
    background: #070d1b;
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px 14px;
  }
  .cmp-box h3 { font-size: 14px; margin-bottom: 6px; display: flex; justify-content: space-between; align-items: center; }
  .cmp-metrics { font-size: 12px; color: #b7c8e5; line-height: 1.7; }
  .cmp-table { display: flex; flex-direction: column; gap: 10px; }
  .cmp-row {
    background: rgba(14, 22, 41, 0.55);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 11px 13px;
  }
  .cmp-orig { font-size: 11.5px; color: #7e93b5; margin-bottom: 8px; }
  .cmp-cols { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .cmp-col {
    background: rgba(5, 9, 18, 0.72);
    border: 1px solid rgba(120, 160, 220, 0.14);
    border-radius: 8px;
    padding: 9px 11px;
    font-size: 12.5px;
  }
  .cmp-col-title { font-weight: 600; color: #f3f7ff; margin-bottom: 4px; }
  .cmp-col-meta { font-size: 11px; color: #8ea0be; margin-bottom: 4px; }
  .cmp-col-reason { font-size: 12px; color: #b7c8e5; }

  .toast {
    position: fixed;
    bottom: 24px;
    left: 50%;
    transform: translateX(-50%);
    background: #142646;
    border: 1px solid rgba(97, 199, 255, 0.55);
    color: #eaf5ff;
    padding: 9px 16px;
    border-radius: 999px;
    font-size: 13px;
    display: none;
    z-index: 200;
    box-shadow: 0 10px 30px rgba(0,0,0,0.5);
  }
  .toast.show { display: block; }

  @media (max-width: 720px) {
    .container { padding: 16px 12px 48px; }
    .hero-title h1 { font-size: 18px; }
    .hero-actions { gap: 6px; }
    .btn { padding: 6px 10px; font-size: 12px; }
    .stats { grid-template-columns: 1fr 1fr; gap: 8px; }
    .stat { padding: 8px 10px; }
    .stat-val { font-size: 13.5px; }
    .timeline-item { grid-template-columns: 54px 20px 1fr; }
    .tl-time { font-size: 14px; padding-right: 4px; }
    .tl-card { padding: 10px 12px; }
    .tl-headline { font-size: 14.5px; }
    .tl-copy-btn { align-self: flex-start; }
    .search-input { width: 100%; }
    .cmp-summary, .cmp-cols, .field-row { grid-template-columns: 1fr; }
    .tl-head-row { flex-direction: column; gap: 6px; }
  }
</style>
</head>
<body>
<div class="container">
  <header class="hero">
    <div class="hero-title">
      <h1><span class="live-dot"></span>美股 AI · 显卡 · 科技每日时间轴</h1>
      <div class="hero-sub" id="heroSub">加载中...</div>
    </div>
    <div class="hero-actions">
      <button class="btn primary" id="btnMode">切换：极简时间轴</button>
      <button class="btn primary" id="btnDailyPack" title="打包今日重点大事件，粘贴给 Gemini App 一键生成复盘表格与多张配图">🎨 复制今日复盘出图包</button>
      <button class="btn" id="btnSort">排序：时间正序</button>
      <button class="btn good" id="btnCompare" style="display:none;">⚖️ 双模型对比</button>
      <button class="btn" id="btnRefresh" style="display:none;">立即增量刷新</button>
      <button class="btn warn" id="btnConfig" style="display:none;">⚙️ 模型 / 定时 / 飞书 / X设置</button>
    </div>
  </header>

  <div class="track-switcher-bar" id="trackSwitcherBar">
    <div class="track-switcher" role="tablist" aria-label="双轨时间轴视图切换">
      <button class="track-btn active-news" id="btnTrackNews" data-track="news">
        📰 正式新闻线 <span class="track-count" id="cntTrackNews">0</span>
      </button>
      <button class="track-btn" id="btnTrackSocial" data-track="social">
        𝕏 大佬信号线 <span class="track-count" id="cntTrackSocial">0</span>
      </button>
    </div>
    <div class="track-channel-info" id="trackChannelInfo"></div>
  </div>

  <div class="stats" id="statsGrid"></div>
  <div class="banner" id="llmBanner" style="display:none;"></div>

  <section class="controls">
    <div class="ctrl-row">
      <div class="tabs" id="catTabs"></div>
      <input type="text" class="search-input" id="searchInput" placeholder="搜索关键词 / NVDA / 法案...">
    </div>
    <div class="ticker-bar" id="tickerBar"></div>
  </section>

  <main class="timeline-wrap" id="timeline"></main>

  <footer class="footer-sources" id="footerSources"></footer>
</div>

<!-- 双 Key 与轮询设置弹窗 -->
<div class="modal-mask" id="configModal">
  <div class="modal">
    <h2>模型通道、自动轮询与飞书推送设置 <button class="btn sm" id="cfgCloseTop">✕</button></h2>
    <p class="desc">两个 Key 可同时保存（仅写入本地 <code>.env</code>，留空表示保持原有 Key 不变）。开启后台轮询后，只对<strong>新增新闻</strong>调用 API，老新闻直接命中缓存。</p>
    <div class="field">
      <label>默认生成引擎</label>
      <select id="cfgDefault">
        <option value="gemini">Gemini（默认使用 Gemini 生成时间轴）</option>
        <option value="deepseek">DeepSeek（默认使用 DeepSeek 生成时间轴）</option>
        <option value="auto">自动选择（DeepSeek → Gemini）</option>
      </select>
    </div>
    <div class="field-row">
      <div class="field">
        <label>Gemini API Key <span id="gmStatus" class="status-pill off">未配置</span></label>
        <input type="password" id="cfgGeminiKey" placeholder="留空保持不变">
      </div>
      <div class="field">
        <label>Gemini 模型</label>
        <input type="text" id="cfgGeminiModel" value="gemini-3.5-flash-lite">
      </div>
    </div>
    <div class="field-row">
      <div class="field">
        <label>DeepSeek API Key <span id="dsStatus" class="status-pill off">未配置</span></label>
        <input type="password" id="cfgDeepseekKey" placeholder="sk-...（留空保持不变）">
      </div>
      <div class="field">
        <label>DeepSeek 模型</label>
        <input type="text" id="cfgDeepseekModel" value="deepseek-chat">
      </div>
    </div>
    <div class="field">
      <label>后台自动增量轮询频率</label>
      <select id="cfgInterval">
        <option value="15">每 15 分钟自动扫一次（推荐，增量省钱）</option>
        <option value="30">每 30 分钟自动扫一次</option>
        <option value="60">每 60 分钟自动扫一次</option>
        <option value="0">关闭自动轮询（仅手动刷新）</option>
      </select>
    </div>
    <hr style="border:none;border-top:1px dashed var(--border);margin:14px 0 12px;">
    <div class="field" style="margin-bottom:8px;">
      <label style="font-size:13px;color:#eaf5ff;font-weight:600;margin-bottom:4px;">
        📱 飞书手机推送（安卓 / iOS 系统级秒达）
        <span id="feishuStatus" class="status-pill off">未配置</span>
      </label>
      <div id="feishuHint" style="font-size:11.5px;color:var(--text-dim);margin-bottom:6px;">
        电脑飞书建个单人群 → 群机器人 → 添加自定义机器人 → 复制 Webhook 地址粘在下面即可。
      </div>
    </div>
    <div class="field-row">
      <div class="field">
        <label>飞书自动推送开关</label>
        <select id="cfgFeishuEnabled">
          <option value="1">开启（发现新重点情报自动推送）</option>
          <option value="0">暂停（仅手动测试/推送）</option>
        </select>
      </div>
      <div class="field">
        <label>推送重要度门槛</label>
        <select id="cfgFeishuImpact">
          <option value="high">仅高影响 + SEC/美联储（推荐）</option>
          <option value="medium">中高影响以上</option>
          <option value="all">全部精选事件</option>
        </select>
      </div>
    </div>
    <div class="field">
      <label>飞书自定义机器人 Webhook 地址</label>
      <input type="text" id="cfgFeishuWebhook" placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/...（留空保持不变）">
    </div>
    <div class="field">
      <label>签名校验密钥 Secret（可选） <span id="feishuSecretStatus" class="status-pill off" style="display:none;">已配置</span></label>
      <input type="password" id="cfgFeishuSecret" placeholder="未在飞书开启签名校验则留空">
    </div>
    <div class="field">
      <label>完整时间轴跳转地址（供飞书卡片按钮点击）</label>
      <input type="text" id="cfgTimelineUrl" placeholder="留空自动使用局域网地址，上云可填 GitHub Pages 地址">
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:4px;margin-bottom:4px;">
      <button class="btn good sm" type="button" id="btnFeishuTest">📤 发送测试消息</button>
      <button class="btn primary sm" type="button" id="btnFeishuPushNow">📨 推送今日重点快讯</button>
    </div>
    <hr style="border:none;border-top:1px dashed var(--border);margin:14px 0 12px;">
    <div class="field" style="margin-bottom:8px;">
      <label style="font-size:13px;color:#eaf5ff;font-weight:600;margin-bottom:4px;">
        𝕏 X（推特）AI 大佬信号源设置
        <span id="xStatus" class="status-pill off">免登录兜底</span>
      </label>
      <div id="xHint" style="font-size:11.5px;color:var(--text-dim);margin-bottom:6px;">
        监控 14 个官方/创始人本人号（OpenAI / Anthropic / Google / xAI / Meta）。填入小号 Cookie + List ID 可走主通道（每 30 分钟仅请求 1 次 List）；留空或失效时自动回退免登录 Nitter/RSSHub + 官方博客。
      </div>
    </div>
    <div class="field-row">
      <div class="field">
        <label>X_AUTH_TOKEN（小号 Cookie）</label>
        <input type="password" id="cfgXAuthToken" placeholder="留空保持不变（未填走免登录兜底）">
      </div>
      <div class="field">
        <label>X_CT0（小号 CSRF Token）</label>
        <input type="password" id="cfgXCt0" placeholder="留空保持不变">
      </div>
    </div>
    <div class="field-row">
      <div class="field">
        <label>X_LIST_ID（大佬监控列表数字 ID）</label>
        <input type="text" id="cfgXListId" placeholder="例如 1892345678901234567">
      </div>
      <div class="field">
        <label>X List 主通道节流频率</label>
        <select id="cfgXPollInterval">
          <option value="30">每 30 分钟请求 1 次（推荐防风控）</option>
          <option value="45">每 45 分钟请求 1 次</option>
          <option value="60">每 60 分钟请求 1 次</option>
        </select>
      </div>
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:4px;margin-bottom:4px;">
      <button class="btn good sm" type="button" id="btnXTest">🔍 测试 X 信号通道</button>
      <button class="btn sm" type="button" id="btnXClear">🗑️ 清除 Cookie（回退免登录）</button>
    </div>
    <div class="modal-actions">
      <button class="btn" id="btnForceRefresh">强制全量重分析</button>
      <button class="btn" id="cfgCancel">取消</button>
      <button class="btn primary" id="cfgSave">保存设置</button>
    </div>
  </div>
</div>

<!-- Gemini vs DeepSeek A/B 对比弹窗 -->
<div class="modal-mask" id="compareModal">
  <div class="modal wide">
    <h2>
      <span>⚖️ Gemini vs DeepSeek 同批新闻效果与费用对比</span>
      <button class="btn sm" id="cmpClose">✕</button>
    </h2>
    <p class="desc">使用当前最新一批高优新闻分别跑一次 Gemini 与 DeepSeek，直观对比中文爆点标题质量、美股影响点评以及真实 Token 成本。</p>
    <div style="display:flex;gap:8px;align-items:center;margin-bottom:14px;flex-wrap:wrap;">
      <label style="font-size:12.5px;color:#b7c8e5;">对比样本数：</label>
      <select id="cmpSample" style="background:#050912;border:1px solid var(--border);color:#fff;padding:5px 9px;border-radius:7px;font-size:12.5px;">
        <option value="6">6 条（快速对比，超省钱）</option>
        <option value="12" selected>12 条（推荐）</option>
        <option value="20">20 条（深度对比）</option>
      </select>
      <button class="btn primary" id="btnRunCompare">开始运行对比</button>
      <span id="cmpMeta" style="font-size:12px;color:var(--text-dim);margin-left:auto;"></span>
    </div>
    <div id="cmpBody"><div class="empty">点击「开始运行对比」查看并排效果与真实费用。</div></div>
  </div>
</div>

<!-- 复制深挖包兜底弹窗（仅剪贴板受限时弹出） -->
<div class="modal-mask" id="copyModal">
  <div class="modal">
    <h2>📋 深挖包内容（直接全选复制发给 Gemini） <button class="btn sm" id="copyClose">✕</button></h2>
    <p class="desc">你的浏览器限制了自动写入剪贴板，请按 <code>Ctrl+C</code> 复制下方内容，粘贴到 Gemini 网页版或手机版即可生成深度长文（不消耗 API 费用）。</p>
    <div class="field"><textarea id="copyTextarea" readonly></textarea></div>
    <div class="modal-actions">
      <button class="btn primary" id="copySelectBtn">全选</button>
    </div>
  </div>
</div>

<div class="toast" id="toast"></div>

<script id="intel-data" type="application/json">__PAYLOAD_JSON__</script>
<script>
(() => {
  let IS_SERVER = false;
  let _pollTimer = null;
  let DATA = JSON.parse(document.getElementById("intel-data").textContent || "{}");
  let SERVER_STATUS = null;
  let state = {
    track: "news", // "news"（默认正式新闻线） | "social"（大佬信号线）
    category: "全部",
    signalType: "全部信号",
    onlyHigh: false,
    ticker: "",
    socialOrg: "",
    socialHandle: "",
    query: "",
    sortAsc: true,
    compact: false,
  };

  const CATS = ["全部", "AI圈", "显卡芯片", "美股政策", "巨头财报", "科技前沿", "仅看高影响"];
  const SOCIAL_TABS = ["全部信号", "官方发布", "高管表态", "前瞻暗示", "仅看高影响"];
  const HANDLE_TO_ORG = {
    "@openai": "OpenAI", "@sama": "OpenAI", "@gdb": "OpenAI",
    "@anthropicai": "Anthropic",
    "@googledeepmind": "Google", "@geminiapp": "Google", "@demishassabis": "Google", "@sundarpichai": "Google", "@officiallogank": "Google",
    "@xai": "xAI", "@grok": "xAI", "@elonmusk": "xAI",
    "@aiatmeta": "Meta", "@ylecun": "Meta",
  };
  const SOCIAL_ORGS = ["OpenAI", "Anthropic", "Google", "xAI", "Meta"];

  function getTrackBaseEvents(trackName) {
    const all = DATA.events || [];
    if (trackName === "social") {
      return all.filter(ev => ev.track === "social");
    }
    // 正式新闻线：全部正式新闻 + 破格升级的 high 级大佬直发
    return all.filter(ev => (ev.track || "news") === "news" || (ev.track === "social" && ev.impact_level === "high"));
  }

  function inferEventOrg(ev) {
    const h = String(ev.author_handle || "").toLowerCase();
    if (HANDLE_TO_ORG[h]) return HANDLE_TO_ORG[h];
    const src = String(ev.primary_source || "").toLowerCase();
    if (src.includes("openai")) return "OpenAI";
    if (src.includes("anthropic")) return "Anthropic";
    if (src.includes("google") || src.includes("deepmind") || src.includes("gemini")) return "Google";
    if (src.includes("xai") || src.includes("grok") || src.includes("musk")) return "xAI";
    if (src.includes("meta")) return "Meta";
    return "其他";
  }

  function renderTrackSwitcher() {
    const newsList = getTrackBaseEvents("news");
    const socialList = getTrackBaseEvents("social");
    const promotedCnt = socialList.filter(e => e.impact_level === "high").length;

    document.getElementById("cntTrackNews").textContent = String(newsList.length);
    document.getElementById("cntTrackSocial").textContent = String(socialList.length);

    const btnN = document.getElementById("btnTrackNews");
    const btnS = document.getElementById("btnTrackSocial");
    btnN.className = `track-btn ${state.track === "news" ? "active-news" : ""}`;
    btnS.className = `track-btn ${state.track === "social" ? "active-social" : ""}`;

    const xm = DATA.x_meta || {};
    const xs = (SERVER_STATUS && SERVER_STATUS.x_social) || {};
    const chLabel = xm.channel_label || xs.mode_label || "免登录兜底通道";
    const filteredOut = Number(xm.filtered_out || 0);
    const infoParts = [];
    if (promotedCnt > 0) {
      infoParts.push(`<span class="track-promo-pill">⚡ ${promotedCnt} 条重磅大佬直发已同步至正式新闻线</span>`);
    }
    infoParts.push(`<span>𝕏 通道：${esc(chLabel)}</span>`);
    if (filteredOut > 0) {
      infoParts.push(`<span>本地已零消耗滤除 ${filteredOut} 条水贴/转发</span>`);
    }
    document.getElementById("trackChannelInfo").innerHTML = infoParts.join(" · ");
  }

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[c]));

  function formatErr(j, fallback = "请求失败") {
    const d = j && j.detail;
    if (!d) return fallback;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) {
      const missingOld = d.some(item =>
        item && Array.isArray(item.loc) && (item.loc.includes("provider") || item.loc.includes("api_key"))
      );
      if (missingOld) {
        return "检测到旧版后端服务仍在运行，请关闭旧终端窗口并重新双击「一键启动.bat」重启服务";
      }
      return d.map(item => (item && (item.msg || item.type)) || JSON.stringify(item)).join("；");
    }
    return JSON.stringify(d);
  }

  function showToast(msg, ms = 3200) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove("show"), ms);
  }

  function fmtCost(u) {
    if (!u) return "¥0.0000";
    const cny = Number(u.est_cost_cny || 0);
    const usd = Number(u.est_cost_usd || 0);
    return `¥${cny.toFixed(4)} ($${usd.toFixed(5)})`;
  }

  function renderHeaderAndStats() {
    let sub = `日期 ${DATA.label_date || "-"} ｜ 全部为北京时间 (UTC+8) ｜ 更新于 ${DATA.generated_at || "-"}`;
    if (IS_SERVER && SERVER_STATUS) {
      const iv = Number(SERVER_STATUS.poll_interval_minutes || 0);
      const nextAt = (SERVER_STATUS.poll_state || {}).next_refresh_at;
      sub += iv > 0 ? ` ｜ 后台每 ${iv} 分钟增量扫描${nextAt ? "（下次 " + nextAt + "）" : ""}` : " ｜ 自动轮询已关闭";
      if ((SERVER_STATUS.feishu || {}).enabled) {
        sub += " ｜ 📱 飞书推送已开启";
      }
    }
    document.getElementById("heroSub").textContent = sub;

    const events = DATA.events || [];
    const newsCnt = events.filter(e => (e.track || "news") === "news").length;
    const socialCnt = events.filter(e => e.track === "social").length;
    const promotedCnt = events.filter(e => e.track === "social" && e.impact_level === "high").length;
    const highCount = events.filter(e => e.impact_level === "high").length;
    const isLLM = DATA.analysis_mode && DATA.analysis_mode !== "rule_engine";
    const u = DATA.usage || {};
    const monthTotals = ((DATA.usage_totals || {}).month) || ((SERVER_STATUS || {}).usage_totals || {}).month || {};
    const todayTotals = ((DATA.usage_totals || {}).today) || ((SERVER_STATUS || {}).usage_totals || {}).today || {};

    renderTrackSwitcher();

    document.getElementById("statsGrid").innerHTML = `
      <div class="stat">
        <div class="stat-label">双轨精选（新闻 / 大佬）</div>
        <div class="stat-val mono">${newsCnt} / ${socialCnt} 条</div>
        <div class="stat-sub">高影响 ${highCount}（含大佬直发 ${promotedCnt}）· 信源 ${DATA.sources_ok || 0}/${DATA.sources_total || 0}</div>
      </div>
      <div class="stat">
        <div class="stat-label">增量缓存省钱</div>
        <div class="stat-val mono">新 ${u.newly_analyzed ?? events.length} / 复用 ${u.cached_hits ?? 0}</div>
        <div class="stat-sub">Scrapling 深抓 ${DATA.enriched_count || 0} 篇</div>
      </div>
      <div class="stat">
        <div class="stat-label">本次 Token / 预估费用</div>
        <div class="stat-val mono">${Number(u.total_tokens || 0).toLocaleString()} tok</div>
        <div class="stat-sub">${fmtCost(u)}</div>
      </div>
      <div class="stat">
        <div class="stat-label">今日 / 本月累计估算</div>
        <div class="stat-val mono">¥${Number(todayTotals.est_cost_cny || 0).toFixed(4)} / ¥${Number(monthTotals.est_cost_cny || 0).toFixed(4)}</div>
        <div class="stat-sub">本月 ${Number(monthTotals.total_tokens || 0).toLocaleString()} tok · ${monthTotals.runs || 0} 次运行</div>
      </div>
      <div class="stat">
        <div class="stat-label">当前默认分析引擎</div>
        <div class="stat-val" style="font-size:13px;color:${isLLM ? '#96f2d7' : '#ffe2a8'}">${esc(DATA.model_label || "规则引擎")}</div>
        <div class="stat-sub">${esc(u.pricing_note || "点击右上角切换 Gemini/DeepSeek")}</div>
      </div>
    `;

    const banner = document.getElementById("llmBanner");
    if (!isLLM) {
      banner.style.display = "flex";
      banner.innerHTML = `
        <span>当前已自动翻译为<strong>全中文</strong>（无需 API Key）。配置 DeepSeek / Gemini API Key 后，可升级为华尔街研报级 <strong>14~28 字爆点标题</strong>与多空分析。</span>
        ${IS_SERVER ? '<button class="btn warn" id="bannerCfgBtn">立即设置</button>' : '<span>请在 <code>.env</code> 填写 Key 后重跑 <code>python main.py run</code></span>'}
      `;
      const bbtn = document.getElementById("bannerCfgBtn");
      if (bbtn) bbtn.onclick = openConfigModal;
    } else {
      banner.style.display = "none";
    }

    if (IS_SERVER) {
      document.getElementById("btnRefresh").style.display = "inline-flex";
      document.getElementById("btnCompare").style.display = "inline-flex";
      document.getElementById("btnConfig").style.display = "inline-flex";
    }
  }

  function renderTabsAndTickers() {
    const tabsEl = document.getElementById("catTabs");
    const bar = document.getElementById("tickerBar");
    const searchEl = document.getElementById("searchInput");

    if (state.track === "social") {
      searchEl.placeholder = "搜索大佬 @sama / 模型名 / 关键词...";
      tabsEl.innerHTML = SOCIAL_TABS.map(c => {
        const active = (c === "仅看高影响" && state.onlyHigh) || (c !== "仅看高影响" && !state.onlyHigh && state.signalType === c);
        return `<button class="tab ${active ? "active" : ""}" data-sig="${c}">${c}</button>`;
      }).join("");
      tabsEl.querySelectorAll(".tab").forEach(btn => {
        btn.onclick = () => {
          const c = btn.dataset.sig;
          if (c === "仅看高影响") {
            state.onlyHigh = !state.onlyHigh;
            if (state.onlyHigh) state.signalType = "全部信号";
          } else {
            state.onlyHigh = false;
            state.signalType = c;
          }
          renderTabsAndTickers();
          renderTimeline();
        };
      });

      const socialBase = getTrackBaseEvents("social");
      const orgFreq = {};
      const handleFreq = {};
      socialBase.forEach(e => {
        const org = inferEventOrg(e);
        orgFreq[org] = (orgFreq[org] || 0) + 1;
        if (e.author_handle) handleFreq[e.author_handle] = (handleFreq[e.author_handle] || 0) + 1;
      });
      const orgBtns = SOCIAL_ORGS.filter(o => orgFreq[o]).map(o =>
        `<button class="chip ${state.socialOrg === o ? "active" : ""}" data-org="${esc(o)}">${esc(o)} (${orgFreq[o]})</button>`
      ).join("");
      const handleBtns = Object.entries(handleFreq).sort((a, b) => b[1] - a[1]).slice(0, 12).map(([h, n]) =>
        `<button class="chip ${state.socialHandle === h ? "active" : ""}" data-handle="${esc(h)}">${esc(h)} (${n})</button>`
      ).join("");
      if (!orgBtns && !handleBtns) {
        bar.innerHTML = `<span class="ticker-bar-label">监控阵营：OpenAI · Anthropic · Google/Gemini · xAI · Meta（14 个官方/创始人本人号）</span>`;
        return;
      }
      const clearBtn = (state.socialOrg || state.socialHandle) ? `<button class="chip" data-clear-social="1">清除</button>` : "";
      bar.innerHTML = `<span class="ticker-bar-label">阵营 / 账号：</span>${orgBtns}${handleBtns}${clearBtn}`;
      bar.querySelectorAll("[data-org]").forEach(ch => {
        ch.onclick = () => {
          state.socialOrg = ch.dataset.org === state.socialOrg ? "" : ch.dataset.org;
          state.socialHandle = "";
          renderTabsAndTickers();
          renderTimeline();
        };
      });
      bar.querySelectorAll("[data-handle]").forEach(ch => {
        ch.onclick = () => {
          state.socialHandle = ch.dataset.handle === state.socialHandle ? "" : ch.dataset.handle;
          state.socialOrg = "";
          renderTabsAndTickers();
          renderTimeline();
        };
      });
      const clr = bar.querySelector("[data-clear-social]");
      if (clr) {
        clr.onclick = () => {
          state.socialOrg = "";
          state.socialHandle = "";
          renderTabsAndTickers();
          renderTimeline();
        };
      }
      return;
    }

    searchEl.placeholder = "搜索关键词 / NVDA / 法案...";
    tabsEl.innerHTML = CATS.map(c => {
      const active = (c === "仅看高影响" && state.onlyHigh) || (c !== "仅看高影响" && !state.onlyHigh && state.category === c);
      return `<button class="tab ${active ? "active" : ""}" data-cat="${c}">${c}</button>`;
    }).join("");
    tabsEl.querySelectorAll(".tab").forEach(btn => {
      btn.onclick = () => {
        const c = btn.dataset.cat;
        if (c === "仅看高影响") {
          state.onlyHigh = !state.onlyHigh;
          if (state.onlyHigh) state.category = "全部";
        } else {
          state.onlyHigh = false;
          state.category = c;
        }
        renderTabsAndTickers();
        renderTimeline();
      };
    });

    const freq = {};
    getTrackBaseEvents("news").forEach(e => (e.tickers || []).forEach(t => freq[t] = (freq[t] || 0) + 1));
    const topTickers = Object.entries(freq).sort((a, b) => b[1] - a[1]).slice(0, 14);
    if (!topTickers.length) { bar.innerHTML = ""; return; }
    bar.innerHTML = `<span class="ticker-bar-label">热门标的：</span>` +
      topTickers.map(([t, n]) => `<button class="chip ${state.ticker === t ? "active" : ""}" data-tk="${t}">${t} (${n})</button>`).join("") +
      (state.ticker ? `<button class="chip" data-tk="">清除</button>` : "");
    bar.querySelectorAll(".chip").forEach(ch => {
      ch.onclick = () => {
        state.ticker = ch.dataset.tk === state.ticker ? "" : ch.dataset.tk;
        renderTabsAndTickers();
        renderTimeline();
      };
    });
  }

  function filteredEvents() {
    const q = state.query.trim().toLowerCase();
    const base = getTrackBaseEvents(state.track);
    let list = base.filter(ev => {
      if (state.onlyHigh && ev.impact_level !== "high") return false;
      if (state.track === "social") {
        if (state.signalType !== "全部信号" && (ev.signal_type || "高管表态") !== state.signalType) return false;
        if (state.socialOrg && inferEventOrg(ev) !== state.socialOrg) return false;
        if (state.socialHandle && ev.author_handle !== state.socialHandle) return false;
      } else {
        if (state.category !== "全部" && ev.category !== state.category) return false;
        if (state.ticker && !(ev.tickers || []).includes(state.ticker)) return false;
      }
      if (q) {
        const hay = `${ev.display_title} ${ev.title_original} ${ev.summary_cn} ${(ev.tickers || []).join(" ")} ${ev.primary_source} ${ev.category} ${ev.author_handle || ""} ${ev.signal_type || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    list = [...list].sort((a, b) => {
      const cmp = String(a.published_iso).localeCompare(String(b.published_iso));
      return state.sortAsc ? cmp : -cmp;
    });
    return list;
  }

  function buildOfflinePrompt(ev) {
    const tks = (ev.tickers || []).join(" / ") || "美股科技/半导体板块";
    const links = (ev.related_sources || []).map(s => `- ${s.source} (${s.time_hhmm}): ${s.url}`).join("\n") || `- ${ev.primary_source}: ${ev.primary_url}`;
    const body = (ev.scraped_excerpt || ev.summary_cn || ev.summary_original || "").slice(0, 3500);
    const socialLine = ev.track === "social"
      ? `【信号来源】𝕏 大佬信号线（${ev.author_handle || ev.primary_source || ""} · ${ev.signal_type || "高管表态"}）\n`
      : "";
    return `你是一位华尔街顶级科技与半导体首席分析师，同时擅长把复杂金融逻辑和数据做成直观的中文可视化图表。请结合你最新的联网检索能力，围绕下面这条情报为我输出**结构化研报 + 清晰数据表格 + 3 张中文配图**：\n\n` +
      `【事件时间（北京时间）】${ev.date_bjt || ""} ${ev.time_hhmm || ""}\n` +
      socialLine +
      `【中文标题】${ev.display_title || ""}\n` +
      `【英文原标题】${ev.title_original || ""}\n` +
      `【分类 / 初步方向】${ev.category || ""} / ${ev.sentiment || ""}\n` +
      `【关联美股标的】${tks}\n` +
      `【系统摘要】${ev.summary_cn || ""}\n\n` +
      `【原文/深度摘录】\n${body}\n\n` +
      `【信源链接】\n${links}\n\n` +
      `请严格按以下两部分输出：\n\n` +
      `### 第一部分：深度研报与数据表格\n` +
      `1. **一句话结论**：这件事到底发生了什么、是不是超预期？\n` +
      `2. **事件全貌与关键时间线**：补齐背景、核心数字和各方表态。\n` +
      `3. **核心数据对比表（Markdown 表格）**：整理金额、市场份额、增速、估值、营收敞口、投票数等关键数据（缺失请联网补齐）。\n` +
      `4. **美股标的利好 / 利空与传导矩阵表（Markdown 表格）**：按列展示 美股代码 | 产业链环节 | 利好/利空 | 核心传导逻辑 | 短期/中期催化与风险（覆盖 ${tks} 及上下游）。\n` +
      `5. **后续关键节点与风险点**：未来 1 周 / 1 个月需关注的关键日期与风险（不构成投资建议）。\n\n` +
      `### 第二部分：请直接调用生图/绘图能力，生成以下 3 张高清中文配图\n` +
      `（统一暗黑华尔街科技风，中文大字清晰、留白充足、不堆砌小字）：\n` +
      `- **图 1｜事件因果与产业链传导逻辑图（16:9 横屏信息图）**：用箭头与色块画出「触发事件 → 政策/技术机制 → 上下游产业链 → 对应美股标的（绿利好 / 红利空）」。\n` +
      `- **图 2｜核心数据可视化图表（16:9 横屏）**：有明确数据就画高对比度柱状图/对比图/折线图并标注精确数字；偏政策/博弈就画「后续关键时间节点与博弈路线图」。\n` +
      `- **图 3｜一图看懂美股影响速览卡（9:16 竖屏深色卡片）**：深蓝黑底发光科技风，顶部大标题 + 3 条核心结论 + 利好/利空代码标签 + 风险提示。`;
  }

  function buildDailyPackPrompt() {
    const all = getTrackBaseEvents("news");
    const ranked = [...all].sort((a, b) => {
      const ha = a.impact_level === "high" ? 1 : 0;
      const hb = b.impact_level === "high" ? 1 : 0;
      if (hb !== ha) return hb - ha;
      return Number(b.score || 0) - Number(a.score || 0);
    }).slice(0, 15).sort((a, b) => String(a.published_iso).localeCompare(String(b.published_iso)));

    const lines = ranked.map(ev => {
      const tks = (ev.tickers || []).length ? ` [${ev.tickers.join(" ")}]` : "";
      const sum = (ev.summary_cn || "").replace(/\s+/g, " ").slice(0, 110);
      return `- ${ev.time_hhmm} ｜ [${ev.category}｜${ev.sentiment}] ${ev.display_title}${tks}\n  摘要：${sum}`;
    }).join("\n");

    const prompt = `你是一位华尔街科技与半导体首席研究员兼顶级信息图设计师。以下是 **${DATA.label_date || "今日"}（北京时间 UTC+8）** 美国 AI 圈、显卡芯片、科技巨头与影响美股的 ${ranked.length} 条重点情报：\n\n` +
      `${lines}\n\n` +
      `请为我生成一份**可直接收藏/发手机查看的每日复盘报告 + 3 张高清中文配图**：\n\n` +
      `### 第一部分：文字复盘与表格\n` +
      `1. **今日 3 条核心交易主线**（按重要性排序，每条 2 句讲清因果）。\n` +
      `2. **板块与美股标的强弱汇总表（Markdown 表格）**：按列展示 \`板块/标的 | 关键事件 | 情绪方向(利好/利空/关注) | 影响逻辑\`。\n` +
      `3. **明日/本周必盯催化清单**（不构成投资建议）。\n\n` +
      `### 第二部分：请直接调用生图/绘图能力，生成以下 3 张中文配图\n` +
      `- **图 1｜今日美股 AI & 科技大事时间轴长图（9:16 竖屏暗黑发光时间轴风）**：深蓝黑底、左侧发光青蓝竖线与明亮圆点、等宽白色北京时间 HH:MM，精挑 6~8 条最重磅中文短标题（14~22字以内），复刻短视频研报时间轴质感。\n` +
      `- **图 2｜今日热门美股标的利好/利空情绪图（16:9 横屏可视化）**：横向对比今日提及最多的美股代码（如 NVDA/AMD/ASML/INTC/AMZN/MSFT 等）的利好(绿)/利空(红)/中性(灰)事件分布与热度。\n` +
      `- **图 3｜今日最大主线事件的产业链逻辑拆解图（16:9 横屏信息图）**：选出今天影响最大的一条核心主线，用简洁箭头流程图画清前因后果与上下游传导。`;
    return { prompt, count: ranked.length };
  }

  async function copyTextSafe(text) {
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_) {}
    }
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (_) {}
    document.body.removeChild(ta);
    if (!ok) {
      document.getElementById("copyTextarea").value = text;
      document.getElementById("copyModal").classList.add("open");
    }
    return ok;
  }

  async function handleDeepDive(evId, btnEl) {
    const ev = (DATA.events || []).find(x => x.id === evId);
    if (!ev) return;
    const origLabel = btnEl.textContent;
    btnEl.disabled = true;
    btnEl.textContent = "打包中...";
    try {
      let prompt = "";
      let liveNote = "";
      if (IS_SERVER) {
        try {
          const r = await fetch(`/api/deepdive/${encodeURIComponent(evId)}`, { method: "POST" });
          const j = await r.json();
          if (!r.ok) throw new Error(formatErr(j, "生成失败"));
          prompt = j.prompt;
          liveNote = j.fetched_live ? "（已实时 Scrapling 补抓原文）" : "";
        } catch (_netErr) {
          // 后台服务未运行或网络中断时，自动回退页面内置数据打包，不再报 Failed to fetch
          prompt = buildOfflinePrompt(ev);
          liveNote = "（离线兜底打包；如需实时补抓全文请先双击「无黑框后台启动.vbs」）";
        }
      } else {
        prompt = buildOfflinePrompt(ev);
      }
      const copied = await copyTextSafe(prompt);
      if (copied) {
        showToast(`✅ 已复制深挖包${liveNote}！切到 Gemini 网页/手机版直接粘贴发送即可`, 4200);
      }
    } catch (err) {
      showToast("打包失败：" + err.message);
    } finally {
      btnEl.disabled = false;
      btnEl.textContent = origLabel;
    }
  }

  function renderTimeline() {
    const el = document.getElementById("timeline");
    const list = filteredEvents();
    if (!list.length) {
      const emptyMsg = state.track === "social"
        ? "当前窗口内暂无符合条件的 𝕏 大佬信号（本地已自动滤除纯转发、对话回复及无关水贴），可切换阵营筛选或在设置中配置 X List 主通道。"
        : "当前筛选条件下没有事件，试试切换分类或清空搜索词。";
      el.innerHTML = `<div class="empty">${emptyMsg}</div>`;
      return;
    }
    el.innerHTML = list.map(ev => {
      const isSocial = ev.track === "social";
      const isPromoted = isSocial && ev.impact_level === "high";
      const showOrig = ev.display_title && ev.title_original && ev.display_title !== ev.title_original;
      const tks = (ev.tickers || []).map(t => `<span class="badge-ticker">${esc(t)}</span>`).join("");
      const highBadge = ev.impact_level === "high" ? `<span class="badge badge-high">高影响</span>` : "";
      const promoBadge = isPromoted
        ? `<span class="badge badge-promoted">${state.track === "news" ? "𝕏 大佬直发" : "⚡ 破格同步正式新闻线"}</span>`
        : "";
      const handleBadge = isSocial && ev.author_handle
        ? `<span class="badge-handle">𝕏 ${esc(ev.author_handle)}</span>`
        : "";
      const sigType = isSocial ? (ev.signal_type || "高管表态") : "";
      const sigBadge = sigType
        ? `<span class="badge badge-sig-${esc(sigType)}">${esc(sigType)}</span>`
        : "";
      const scrapBadge = ev.enriched_by_scrapling ? `<span class="badge-scrapling">Scrapling 正文</span>` : "";
      const cacheBadge = ev.from_cache ? `<span class="badge-cache">缓存复用</span>` : "";
      const links = (ev.related_sources || []).map(s =>
        `<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.source)} (${esc(s.time_hhmm)}) ↗</a>`
      ).join("");
      const excerptBlock = ev.scraped_excerpt
        ? `<div class="excerpt-box"><strong>Scrapling 深度正文（中文）：</strong>\n${esc(ev.scraped_excerpt.slice(0, 900))}</div>`
        : "";
      const origLabel = isSocial ? "原文推文 / 原始内容：" : "英文原标题：";
      const origContent = isSocial ? (ev.summary_original || ev.title_original) : ev.title_original;
      const origTitleBlock = (showOrig || isSocial)
        ? `<p style="font-size:12px;color:#7d93b5;"><strong>${origLabel}</strong>${esc(origContent)}</p>`
        : "";
      return `
        <article class="timeline-item">
          <div class="tl-time">
            ${esc(ev.time_hhmm)}
            <span class="tl-date-sub">${esc((ev.date_bjt || "").slice(5))}</span>
          </div>
          <div class="tl-rail"><span class="tl-dot ${esc(ev.impact_level)}"></span></div>
          <div class="tl-body">
            <div class="tl-card" data-id="${esc(ev.id)}">
              <div class="tl-head-row">
                <div class="tl-headline">${esc(ev.display_title)}</div>
                <button class="tl-copy-btn" data-copy-id="${esc(ev.id)}" title="抓取原文并复制完整提示词，粘贴到 Gemini 会员免费写深度分析">📋 复制深挖包</button>
              </div>
              <div class="tl-meta">
                ${promoBadge}
                ${handleBadge}
                ${sigBadge}
                ${highBadge}
                <span class="badge badge-cat-${esc(ev.category)}">${esc(ev.category)}</span>
                <span class="badge badge-senti-${esc(ev.sentiment)}">${esc(ev.sentiment)}</span>
                ${tks}
                ${scrapBadge}
                ${cacheBadge}
                <span class="source-text">${esc(ev.primary_source)}</span>
              </div>
              <div class="tl-detail">
                <p><strong>摘要：</strong>${esc(ev.summary_cn)}</p>
                <p><strong>美股影响：</strong>${esc(ev.impact_reason)}</p>
                ${excerptBlock}
                ${origTitleBlock}
                <div class="links-row">
                  ${links || `<a href="${esc(ev.primary_url)}" target="_blank" rel="noopener noreferrer">查看原文 ↗</a>`}
                </div>
              </div>
            </div>
          </div>
        </article>
      `;
    }).join("");

    el.querySelectorAll(".tl-copy-btn").forEach(btn => {
      btn.onclick = (e) => {
        e.stopPropagation();
        handleDeepDive(btn.dataset.copyId, btn);
      };
    });

    el.querySelectorAll(".tl-card").forEach(card => {
      card.onclick = (e) => {
        if (e.target.tagName === "A" || e.target.closest(".tl-copy-btn")) return;
        card.classList.toggle("open");
      };
    });
  }

  function renderFooter() {
    const statuses = DATA.sources_status || [];
    const pills = statuses.map(s =>
      `<span class="src-pill ${s.ok ? "ok" : "err"}" title="${esc(s.error || '')}">${esc(s.source_name)} (${s.in_window_count})</span>`
    ).join("");
    const warns = (DATA.warnings || []).length
      ? `<div style="margin-top:8px;color:#ffd08a;">提示：${esc(DATA.warnings.join("；"))}</div>`
      : "";
    document.getElementById("footerSources").innerHTML =
      `<div>已接入公开信源（括号内为窗口期命中条数）：</div><div class="src-grid">${pills}</div>${warns}`;
  }

  async function refreshStatus(probeMode = false) {
    if (!probeMode && !IS_SERVER) return false;
    try {
      const r = await fetch("/api/status");
      if (!r.ok) return false;
      const ctype = (r.headers.get("content-type") || "").toLowerCase();
      if (!ctype.includes("application/json")) return false;
      const json = await r.json();
      if (!json || typeof json !== "object" || !("providers" in json)) return false;
      const wasServer = IS_SERVER;
      IS_SERVER = true;
      const prevGen = DATA.generated_at;
      SERVER_STATUS = json;
      if (SERVER_STATUS.latest_generated_at && prevGen && SERVER_STATUS.latest_generated_at !== prevGen) {
        const lr = await fetch("/api/latest");
        if (lr.ok) {
          DATA = await lr.json();
          renderTabsAndTickers();
          renderTimeline();
          renderFooter();
          showToast("检测到后台自动增量更新，已为你刷新最新时间轴！");
        }
      }
      renderHeaderAndStats();
      if (!wasServer && !_pollTimer) {
        _pollTimer = setInterval(() => refreshStatus(false), 60000);
      }
      return true;
    } catch (_) {
      return false;
    }
  }

  async function openConfigModal() {
    await refreshStatus();
    if (SERVER_STATUS && SERVER_STATUS.providers) {
      const ps = SERVER_STATUS.providers;
      document.getElementById("cfgDefault").value = ps.default_provider || "auto";
      document.getElementById("cfgGeminiModel").value = ps.gemini.model || "gemini-3.5-flash-lite";
      document.getElementById("cfgDeepseekModel").value = ps.deepseek.model || "deepseek-chat";
      const gmSt = document.getElementById("gmStatus");
      gmSt.textContent = ps.gemini.configured ? `已配置 ${ps.gemini.key_masked}` : "未配置";
      gmSt.className = `status-pill ${ps.gemini.configured ? "on" : "off"}`;
      const dsSt = document.getElementById("dsStatus");
      dsSt.textContent = ps.deepseek.configured ? `已配置 ${ps.deepseek.key_masked}` : "未配置";
      dsSt.className = `status-pill ${ps.deepseek.configured ? "on" : "off"}`;
      document.getElementById("cfgInterval").value = String(SERVER_STATUS.poll_interval_minutes ?? 15);
    }
    if (SERVER_STATUS && SERVER_STATUS.feishu) {
      const fs = SERVER_STATUS.feishu;
      const fsSt = document.getElementById("feishuStatus");
      if (fs.enabled) {
        fsSt.textContent = "已开启";
        fsSt.className = "status-pill on";
      } else if (fs.configured) {
        fsSt.textContent = "已暂停";
        fsSt.className = "status-pill off";
      } else {
        fsSt.textContent = "未配置";
        fsSt.className = "status-pill off";
      }
      const fsHint = document.getElementById("feishuHint");
      const lanNote = fs.lan_url ? ` ｜ 手机同 Wi-Fi 打开：${fs.lan_url}（可添加到桌面）` : "";
      fsHint.textContent = fs.configured
        ? `当前已保存 Webhook：${fs.webhook_masked}${lanNote}`
        : `电脑飞书建单人群 → 添加自定义机器人 → 复制 Webhook 地址粘在下面。${lanNote}`;
      document.getElementById("cfgTimelineUrl").value = fs.timeline_url_configured || "";
      document.getElementById("cfgTimelineUrl").placeholder = fs.lan_url
        ? `留空自动使用局域网地址 ${fs.lan_url}，上云可填 GitHub Pages 地址`
        : "留空自动检测局域网地址，上云可填 GitHub Pages 地址";
      document.getElementById("cfgFeishuEnabled").value = fs.enabled ? "1" : (fs.configured ? "0" : "1");
      document.getElementById("cfgFeishuImpact").value = fs.min_impact || "high";
      const secSt = document.getElementById("feishuSecretStatus");
      if (fs.secret_configured) {
        secSt.style.display = "inline-block";
        secSt.className = "status-pill on";
        secSt.textContent = "已配置";
      } else {
        secSt.style.display = "none";
      }
    }
    if (SERVER_STATUS && SERVER_STATUS.x_social) {
      const xs = SERVER_STATUS.x_social;
      const xSt = document.getElementById("xStatus");
      if (xs.list_configured) {
        xSt.textContent = "X List 主通道";
        xSt.className = "status-pill on";
      } else {
        xSt.textContent = "免登录兜底";
        xSt.className = "status-pill off";
      }
      const xHint = document.getElementById("xHint");
      xHint.textContent = xs.list_configured
        ? `当前已启用 X List 主通道（List ID: ${xs.list_id} ｜ auth_token: ${xs.auth_token_masked} ｜ ct0: ${xs.ct0_masked}），每 ${xs.poll_interval_minutes} 分钟仅请求 1 次 List 时间线；下方留空保持不变。`
        : "未配置 X Cookie，当前自动使用免登录多镜像 Nitter/RSSHub + Anthropic/Meta/DeepMind 官方博客兜底。填入小号 auth_token、ct0 与 List ID 即可升级为主通道。";
      document.getElementById("cfgXListId").value = xs.list_id || "";
      document.getElementById("cfgXPollInterval").value = String(xs.poll_interval_minutes || 30);
    }
    document.getElementById("configModal").classList.add("open");
  }

  function renderCompareResult(res) {
    const body = document.getElementById("cmpBody");
    const meta = document.getElementById("cmpMeta");
    meta.textContent = `对比时间：${res.generated_at || "-"} ｜ 样本 ${res.sample_size || 0} 条`;

    const card = (key, title) => {
      const p = (res.providers || {})[key] || {};
      const u = p.usage || {};
      const isCur = SERVER_STATUS && SERVER_STATUS.llm_provider === key;
      const metrics = p.ok
        ? `模型：${esc(p.model_label)}<br>耗时：${u.duration_sec || 0} 秒 ｜ Tokens：${Number(u.total_tokens || 0).toLocaleString()}（输入 ${u.prompt_tokens || 0} / 输出 ${u.completion_tokens || 0}）<br>本批预估费用：<strong style="color:#96f2d7">${fmtCost(u)}</strong><br><span style="color:#7e93b5">${esc(u.pricing_note || "")}</span>`
        : `<span style="color:#ff9b9b">${esc(p.error || "调用失败")}</span>`;
      return `
        <div class="cmp-box">
          <h3>
            <span>${title}</span>
            ${p.ok ? `<button class="btn sm ${isCur ? "good" : "primary"}" data-set-default="${key}">${isCur ? "当前默认" : "设为默认引擎"}</button>` : ""}
          </h3>
          <div class="cmp-metrics">${metrics}</div>
        </div>
      `;
    };

    const rowsHtml = (res.rows || []).map(row => {
      const cell = (d, label) => {
        if (!d) return `<div class="cmp-col"><div class="cmp-col-meta">${label} — 无输出</div></div>`;
        return `
          <div class="cmp-col">
            <div class="cmp-col-title">${esc(d.display_title)}</div>
            <div class="cmp-col-meta">${esc(d.category)} ｜ ${esc(d.sentiment)} ｜ ${esc((d.tickers || []).join(" ") || "板块")}</div>
            <div class="cmp-col-reason">${esc(d.impact_reason || d.summary_cn)}</div>
          </div>
        `;
      };
      return `
        <div class="cmp-row">
          <div class="cmp-orig">${esc(row.time_hhmm)} · ${esc(row.primary_source)} · 原文：${esc(row.title_original)}</div>
          <div class="cmp-cols">
            ${cell(row.gemini, "Gemini")}
            ${cell(row.deepseek, "DeepSeek")}
          </div>
        </div>
      `;
    }).join("");

    body.innerHTML = `<div class="cmp-summary">${card("gemini", "Gemini")}${card("deepseek", "DeepSeek")}</div><div class="cmp-table">${rowsHtml}</div>`;
    body.querySelectorAll("[data-set-default]").forEach(btn => {
      btn.onclick = async () => {
        const p = btn.dataset.setDefault;
        const r = await fetch("/api/default-provider", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ provider: p }),
        });
        if (r.ok) {
          showToast(`已将默认引擎切换为 ${p.toUpperCase()}！后续自动轮询都将使用它。`);
          await refreshStatus();
          renderCompareResult(res);
        }
      };
    });
  }

  async function runRefresh(force = false) {
    const btn = document.getElementById("btnRefresh");
    btn.disabled = true;
    btn.textContent = force ? "全量重跑中..." : "增量刷新中...";
    showToast(force ? "正在全量重抓并重新分析..." : "正在扫描全部公开信源与 𝕏 大佬信号并仅分析新增条目...", 8000);
    try {
      const r = await fetch("/api/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ hours: 24, enrich: true, use_llm: true, force }),
      });
      const j = await r.json();
      if (!r.ok) throw new Error(formatErr(j, "刷新失败"));
      DATA = j;
      await refreshStatus();
      renderHeaderAndStats();
      renderTabsAndTickers();
      renderTimeline();
      renderFooter();
      const u = j.usage || {};
      const pushedCnt = Number((j.notify || {}).pushed_count || 0);
      const pushNote = pushedCnt > 0 ? `，飞书已推 ${pushedCnt} 条` : "";
      showToast(`更新完成！新分析 ${u.newly_analyzed || 0} 条 / 缓存复用 ${u.cached_hits || 0} 条，约 ¥${Number(u.est_cost_cny || 0).toFixed(4)}${pushNote}`);
    } catch (err) {
      showToast("刷新失败：" + err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "立即增量刷新";
    }
  }

  // 事件绑定
  function switchTrack(nextTrack) {
    if (state.track === nextTrack) return;
    state.track = nextTrack;
    state.onlyHigh = false;
    state.query = "";
    document.getElementById("searchInput").value = "";
    renderTrackSwitcher();
    renderTabsAndTickers();
    renderTimeline();
  }
  document.getElementById("btnTrackNews").onclick = () => switchTrack("news");
  document.getElementById("btnTrackSocial").onclick = () => switchTrack("social");

  document.getElementById("btnMode").onclick = () => {
    state.compact = !state.compact;
    document.body.classList.toggle("compact-mode", state.compact);
    document.getElementById("btnMode").textContent = state.compact ? "切换：研报详情模式" : "切换：极简时间轴";
  };
  document.getElementById("btnSort").onclick = () => {
    state.sortAsc = !state.sortAsc;
    document.getElementById("btnSort").textContent = state.sortAsc ? "排序：时间正序" : "排序：最新优先";
    renderTimeline();
  };
  document.getElementById("btnDailyPack").onclick = async () => {
    const { prompt, count } = buildDailyPackPrompt();
    if (!count) { showToast("当前没有可打包的事件"); return; }
    const ok = await copyTextSafe(prompt);
    if (ok) {
      showToast(`✅ 已复制今日复盘出图包（含 ${count} 条重点事件），粘贴到 Gemini App 即可生成复盘表格 + 3 张配图！`, 4800);
    }
  };
  document.getElementById("searchInput").oninput = (e) => {
    state.query = e.target.value;
    renderTimeline();
  };
  document.getElementById("btnRefresh").onclick = () => runRefresh(false);
  document.getElementById("btnConfig").onclick = openConfigModal;
  document.getElementById("cfgCancel").onclick = () => document.getElementById("configModal").classList.remove("open");
  document.getElementById("cfgCloseTop").onclick = () => document.getElementById("configModal").classList.remove("open");
  document.getElementById("btnForceRefresh").onclick = () => {
    document.getElementById("configModal").classList.remove("open");
    runRefresh(true);
  };
  document.getElementById("cfgSave").onclick = async () => {
    const payload = {
      default_provider: document.getElementById("cfgDefault").value,
      gemini_api_key: document.getElementById("cfgGeminiKey").value.trim() || null,
      gemini_model: document.getElementById("cfgGeminiModel").value.trim() || null,
      deepseek_api_key: document.getElementById("cfgDeepseekKey").value.trim() || null,
      deepseek_model: document.getElementById("cfgDeepseekModel").value.trim() || null,
      poll_interval_minutes: Number(document.getElementById("cfgInterval").value),
      feishu_enabled: document.getElementById("cfgFeishuEnabled").value === "1",
      feishu_webhook_url: document.getElementById("cfgFeishuWebhook").value.trim() || null,
      feishu_secret: document.getElementById("cfgFeishuSecret").value.trim() || null,
      feishu_min_impact: document.getElementById("cfgFeishuImpact").value,
      timeline_public_url: document.getElementById("cfgTimelineUrl").value.trim(),
      x_auth_token: document.getElementById("cfgXAuthToken").value.trim() || null,
      x_ct0: document.getElementById("cfgXCt0").value.trim() || null,
      x_list_id: document.getElementById("cfgXListId").value.trim() || null,
      x_poll_interval_minutes: Number(document.getElementById("cfgXPollInterval").value || 30),
    };
    const r = await fetch("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const j = await r.json();
    if (!r.ok) { showToast("保存失败：" + formatErr(j, "请求参数错误"), 5500); return; }
    document.getElementById("cfgGeminiKey").value = "";
    document.getElementById("cfgDeepseekKey").value = "";
    document.getElementById("cfgFeishuWebhook").value = "";
    document.getElementById("cfgFeishuSecret").value = "";
    document.getElementById("cfgXAuthToken").value = "";
    document.getElementById("cfgXCt0").value = "";
    document.getElementById("configModal").classList.remove("open");
    await refreshStatus();
    showToast("设置已保存到本地 .env！");
  };

  document.getElementById("btnXTest").onclick = async () => {
    const btn = document.getElementById("btnXTest");
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "测试中...";
    try {
      const r = await fetch("/api/x/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          auth_token: document.getElementById("cfgXAuthToken").value.trim() || null,
          ct0: document.getElementById("cfgXCt0").value.trim() || null,
          list_id: document.getElementById("cfgXListId").value.trim() || null,
        }),
      });
      const j = await r.json();
      if (!r.ok) throw new Error(formatErr(j, "X 信号通道测试失败"));
      showToast("✅ " + (j.message || "X 信号通道可用！"), 5500);
    } catch (err) {
      showToast("X 测试提示：" + err.message, 6000);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  };

  document.getElementById("btnXClear").onclick = async () => {
    const r = await fetch("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clear_x_credentials: true }),
    });
    if (r.ok) {
      document.getElementById("cfgXAuthToken").value = "";
      document.getElementById("cfgXCt0").value = "";
      document.getElementById("cfgXListId").value = "";
      await openConfigModal();
      showToast("已清除 X Cookie，自动回退免登录兜底通道");
    }
  };

  document.getElementById("btnFeishuTest").onclick = async () => {
    const btn = document.getElementById("btnFeishuTest");
    const orig = btn.textContent;
    btn.disabled = true;
    btn.textContent = "发送中...";
    try {
      const r = await fetch("/api/feishu/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          webhook_url: document.getElementById("cfgFeishuWebhook").value.trim() || null,
          secret: document.getElementById("cfgFeishuSecret").value.trim() || null,
          min_impact: document.getElementById("cfgFeishuImpact").value,
          timeline_url: document.getElementById("cfgTimelineUrl").value.trim() || null,
        }),
      });
      const j = await r.json();
      if (!r.ok) throw new Error(formatErr(j, "测试发送失败"));
      showToast("✅ " + (j.message || "测试卡片已发送！"), 4800);
    } catch (err) {
      showToast("飞书测试失败：" + err.message, 5500);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  };

  document.getElementById("btnFeishuPushNow").onclick = async () => {
    const btn = document.getElementById("btnFeishuPushNow");
    const orig = btn.textContent;
    const pendingWh = document.getElementById("cfgFeishuWebhook").value.trim();
    if (pendingWh) {
      showToast("提示：检测到你输入了新的 Webhook 地址，请先点「保存设置」后再推送今日重点", 4500);
      return;
    }
    btn.disabled = true;
    btn.textContent = "推送中...";
    try {
      const r = await fetch("/api/feishu/push-latest", { method: "POST" });
      const j = await r.json();
      if (!r.ok) throw new Error(formatErr(j, "推送失败"));
      showToast("✅ " + (j.message || "已推送今日重点速览卡到飞书！"), 4800);
    } catch (err) {
      showToast("推送今日重点失败：" + err.message, 5500);
    } finally {
      btn.disabled = false;
      btn.textContent = orig;
    }
  };

  document.getElementById("btnCompare").onclick = async () => {
    document.getElementById("compareModal").classList.add("open");
    try {
      const r = await fetch("/api/compare/latest");
      if (r.ok) renderCompareResult(await r.json());
    } catch (_) {}
  };
  document.getElementById("cmpClose").onclick = () => document.getElementById("compareModal").classList.remove("open");
  document.getElementById("btnRunCompare").onclick = async () => {
    const btn = document.getElementById("btnRunCompare");
    const sample = Number(document.getElementById("cmpSample").value || 12);
    btn.disabled = true;
    btn.textContent = "双模型对比中...";
    document.getElementById("cmpBody").innerHTML = `<div class="empty">正在用同一批 ${sample} 条新闻同时调用 Gemini 与 DeepSeek，请稍候约 15~30 秒...</div>`;
    try {
      const r = await fetch("/api/compare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sample_size: sample }),
      });
      const j = await r.json();
      if (!r.ok) throw new Error(formatErr(j, "对比失败"));
      await refreshStatus();
      renderCompareResult(j);
      showToast("双模型对比完成！");
    } catch (err) {
      document.getElementById("cmpBody").innerHTML = `<div class="empty">对比失败：${esc(err.message)}</div>`;
    } finally {
      btn.disabled = false;
      btn.textContent = "开始运行对比";
    }
  };

  document.getElementById("copyClose").onclick = () => document.getElementById("copyModal").classList.remove("open");
  document.getElementById("copySelectBtn").onclick = () => {
    const ta = document.getElementById("copyTextarea");
    ta.select();
    document.execCommand("copy");
    showToast("已全选并复制！");
  };

  renderHeaderAndStats();
  renderTabsAndTickers();
  renderTimeline();
  renderFooter();

  if (location.protocol === "http:" || location.protocol === "https:") {
    refreshStatus(true);
  }
})();
</script>
</body>
</html>
"""

MANIFEST_JSON = json.dumps(
    {
        "name": "美股 AI 情报时间轴",
        "short_name": "美股情报",
        "description": "美股 AI · 显卡芯片 · 科技每日情报暗黑时间轴",
        "start_url": "./",
        "scope": "./",
        "display": "standalone",
        "background_color": "#05080f",
        "theme_color": "#05080f",
        "icons": [
            {
                "src": "icon.svg",
                "sizes": "any",
                "type": "image/svg+xml",
                "purpose": "any maskable",
            }
        ],
    },
    ensure_ascii=False,
    indent=2,
)

ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
  <defs>
    <radialGradient id="bg" cx="25%" cy="15%" r="85%">
      <stop offset="0%" stop-color="#112244"/>
      <stop offset="55%" stop-color="#060b16"/>
      <stop offset="100%" stop-color="#03050a"/>
    </radialGradient>
    <linearGradient id="line" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#7cd4ff"/>
      <stop offset="100%" stop-color="#3b82f6"/>
    </linearGradient>
    <filter id="glow" x="-50%" y="-50%" width="200%" height="200%">
      <feGaussianBlur stdDeviation="10" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>
  </defs>
  <rect width="512" height="512" rx="108" fill="url(#bg)"/>
  <rect x="148" y="88" width="12" height="336" rx="6" fill="url(#line)" filter="url(#glow)"/>
  <circle cx="154" cy="148" r="24" fill="#e6f4ff" filter="url(#glow)"/>
  <circle cx="154" cy="256" r="19" fill="#9fd8ff" filter="url(#glow)"/>
  <circle cx="154" cy="364" r="24" fill="#2ecc71" filter="url(#glow)"/>
  <rect x="208" y="132" width="192" height="30" rx="15" fill="#e6f4ff" fill-opacity="0.92"/>
  <rect x="208" y="241" width="154" height="28" rx="14" fill="#8fb8e8" fill-opacity="0.72"/>
  <rect x="208" y="349" width="212" height="30" rx="15" fill="#58a6ff" fill-opacity="0.88"/>
</svg>
"""


def render_html_files(payload: Dict[str, Any]) -> Dict[str, Path]:
    ensure_dirs()
    safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html = _HTML_TEMPLATE.replace("__PAYLOAD_JSON__", safe_json)

    dated_path = OUTPUT_DIR / f"timeline_{payload['label_date']}.html"
    latest_path = OUTPUT_DIR / "latest.html"
    manifest_path = OUTPUT_DIR / "manifest.webmanifest"
    icon_path = OUTPUT_DIR / "icon.svg"

    dated_path.write_text(html, encoding="utf-8")
    latest_path.write_text(html, encoding="utf-8")
    manifest_path.write_text(MANIFEST_JSON, encoding="utf-8")
    icon_path.write_text(ICON_SVG, encoding="utf-8")
    return {
        "html": dated_path,
        "latest_html": latest_path,
        "manifest": manifest_path,
        "icon": icon_path,
    }
