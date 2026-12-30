#!/usr/bin/env python3
"""Unit tests for Antigravity Gemini Quota Reset Monitor."""

from __future__ import annotations

import datetime as dt
import unittest

import monitor


SAMPLE_HTML = """<!DOCTYPE html>
<html lang="en">
<body>
<section class="glass" data-reset-tracker data-last-ts="2026-12-28T21:11:06Z">
  <div><span class="chip text-emerald-700"><span class="h-1.5 w-1.5 rounded-full"></span>Full reset · All plans</span></div>
  <time datetime="2026-12-29T03:56:02.143Z" data-sources-checked>Sources checked Dec 29, 2026</time>
  <blockquote class="twitter-tweet" cite="https://x.com/_mohansolo/status/2137657618319728735">
    <div>@_mohansolo</div><div>Google · Antigravity</div>
    <p>Resetting Gemini quota again for all Antigravity users without changing weekly refresh time!</p>
  </blockquote>
  <dl>
    <div><dt>Resets tracked</dt><dd>21</dd></div>
    <div><dt>Average gap</dt><dd>11.1 days</dd></div>
    <div><dt>Longest wait</dt><dd>44 days</dd></div>
    <div><dt>Pace</dt><dd>2.9 / month</dd></div>
  </dl>
</section>
<section aria-labelledby="ag-changelog-heading">
  <ol>
    <li>
      <span class="chip">Full reset</span><span class="chip">All plans</span>
      <time datetime="2026-12-28T21:11:06Z">Dec 28, 2026</time>
      <a href="https://x.com/_mohansolo/status/2137657618319728735">@_mohansolo ↗</a>
      <p>Resetting Gemini quota again without changing weekly refresh time!</p>
      <a href="/resets/2026-12-28/">Details →</a>
    </li>
    <li>
      <span class="chip">Full reset</span><span class="chip">All plans</span>
      <time datetime="2026-12-24T22:51:24Z">Dec 24, 2026</time>
      <a href="https://x.com/_mohansolo/status/2136233307503525904">@_mohansolo ↗</a>
      <p>Santa is in town with gifts, resetting Gemini quota on Antigravity</p>
      <a href="/resets/2026-12-24/">Details →</a>
    </li>
    <li>
      <span class="chip">Limit change</span><span class="chip">All plans</span>
      <time datetime="2026-12-18T17:44:19Z">Dec 18, 2026</time>
      <a href="https://x.com/_mohansolo/status/2133981701261189459">@_mohansolo ↗</a>
      <p>Gemini Helium is now available.</p>
      <a href="/resets/2026-12-18/">Details →</a>
    </li>
  </ol>
</section>
</body>
</html>
"""


class TestQuotaMonitor(unittest.TestCase):
    def test_parse_tracker_page_success(self) -> None:
        data = monitor.parse_tracker_page(SAMPLE_HTML)
        self.assertEqual(monitor.format_iso_utc(data.latest_reset_utc), "2026-12-28T21:11:06Z")
        self.assertEqual(data.reset_label, "Full reset · All plans")
        self.assertEqual(data.announcement_author, "@_mohansolo")
        self.assertIn("without changing weekly refresh time", data.announcement_text)
        self.assertEqual(data.resets_tracked, 21)
        self.assertAlmostEqual(data.average_gap_days, 11.1)
        self.assertAlmostEqual(data.longest_wait_days or 0.0, 44.0)
        self.assertEqual(data.pace, "2.9 / month")
        self.assertEqual(len(data.history), 3)
        self.assertEqual(len([h for h in data.history if h.is_full_reset]), 2)

    def test_parse_failure_raises_parse_error(self) -> None:
        with self.assertRaises(monitor.ParseError):
            monitor.parse_tracker_page("<html><body>Broken page</body></html>")

    def test_weekly_refresh_impact_analysis(self) -> None:
        unchanged = monitor.analyze_weekly_refresh_impact(
            "Resetting Gemini quota without changing weekly refresh time!"
        )
        self.assertIn("不影响原有周刷新时间", unchanged)

        changed = monitor.analyze_weekly_refresh_impact(
            "This reset restarts your weekly refresh timer."
        )
        self.assertIn("可能顺延/变更周刷新时间", changed)

    def test_probability_estimate_bounds_and_buckets(self) -> None:
        early = monitor.estimate_reset_probability(1.0, 11.1)
        self.assertEqual(early.range_label, "5% ~ 15%")
        self.assertGreaterEqual(early.point_pct, 5)

        mid = monitor.estimate_reset_probability(11.1, 11.1)
        self.assertEqual(mid.range_label, "55% ~ 75%")

        late = monitor.estimate_reset_probability(40.0, 11.1)
        self.assertEqual(late.range_label, "85% ~ 90%")
        self.assertLessEqual(late.point_pct, 90)

    def test_decide_action_deduplication(self) -> None:
        data = monitor.parse_tracker_page(SAMPLE_HTML)
        now_utc = dt.datetime(2026, 12, 29, 1, 0, 0, tzinfo=monitor.UTC)  # 09:00 Beijing

        # 1. Empty state -> first run new_reset
        action, first = monitor.decide_action(data, {}, now_utc)
        self.assertEqual((action, first), ("new_reset", True))

        # 2. Older stored timestamp -> immediate new_reset
        state_old = {
            "last_notified_reset_ts": "2026-12-24T22:51:24Z",
            "last_daily_brief_date": "2026-12-29",
        }
        action, first = monitor.decide_action(data, state_old, now_utc)
        self.assertEqual((action, first), ("new_reset", False))

        # 3. Same timestamp, brief NOT yet sent today -> daily_brief
        state_same_no_brief = {
            "last_notified_reset_ts": "2026-12-28T21:11:06Z",
            "last_daily_brief_date": "2026-12-28",
        }
        action, first = monitor.decide_action(data, state_same_no_brief, now_utc)
        self.assertEqual((action, first), ("daily_brief", False))

        # 4. Same timestamp, brief ALREADY sent today -> skip
        state_same_sent = {
            "last_notified_reset_ts": "2026-12-28T21:11:06Z",
            "last_daily_brief_date": "2026-12-29",
        }
        action, first = monitor.decide_action(data, state_same_sent, now_utc)
        self.assertEqual((action, first), ("skip", False))

        # 5. Stale/rolled-back page timestamp (< stored) -> never false-alarm as new_reset
        state_newer = {
            "last_notified_reset_ts": "2026-12-30T00:00:00Z",
            "last_daily_brief_date": "2026-12-29",
        }
        action, first = monitor.decide_action(data, state_newer, now_utc)
        self.assertEqual((action, first), ("skip", False))

    def test_messages_include_disclaimer_and_beijing_time(self) -> None:
        data = monitor.parse_tracker_page(SAMPLE_HTML)
        now_utc = dt.datetime(2026, 12, 29, 1, 0, 0, tzinfo=monitor.UTC)

        t1, b1, c1 = monitor.build_new_reset_message(data, now_utc, is_first_run=False)
        self.assertEqual(c1, "green")
        self.assertIn("2026-12-28 21:11:06 UTC", b1)
        self.assertIn("2026-12-29 05:11:06 北京时间", b1)
        self.assertIn("周刷新影响说明", b1)
        self.assertIn("官方不定期公告", b1)

        t2, b2, c2 = monitor.build_daily_brief_message(data, now_utc)
        self.assertEqual(c2, "blue")
        self.assertIn("历史平均间隔", b2)
        self.assertIn("粗略参考概率区间", b2)
        self.assertIn("官方不定期公告", b2)

        payload = monitor.build_feishu_payload(t2, b2, c2, msg_type="interactive", secret="my-secret")
        self.assertEqual(payload["msg_type"], "interactive")
        self.assertIn("sign", payload)
        self.assertIn("timestamp", payload)


if __name__ == "__main__":
    unittest.main()
