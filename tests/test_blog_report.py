import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from blog_report import (
    AISections,
    BlogStats,
    build_report,
    current_week_window,
    has_explicit_publish_intent,
    normalize_ai_mode,
    parse_ai_sections,
    report_to_html,
)


class BlogReportTests(unittest.TestCase):
    def test_week_window_uses_monday_in_shanghai(self):
        now = datetime(2026, 7, 2, 12, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        window = current_week_window(now)
        self.assertEqual("2026-W27", window.period)
        self.assertEqual(datetime(2026, 6, 29, tzinfo=now.tzinfo), window.start)
        self.assertEqual(datetime(2026, 7, 6, tzinfo=now.tzinfo), window.end)

    def test_ai_parser_rejects_numbers(self):
        with self.assertRaises(ValueError):
            parse_ai_sections(
                '{"introduction":"本周有 3 个惊喜","insight":"","quote":"","closing":""}'
            )

    def test_report_keeps_verified_numbers(self):
        report = build_report(
            BlogStats(51, 2, 28, 3, 234, 12),
            author_name="拾光 Bot",
            completed_items=["系统健康检查"],
            default_quote="静待花开",
            default_closing="继续守护",
            ai_sections=AISections(insight="内容更新节奏稳定"),
        )
        self.assertIn("博客文章：51 篇（本周新增 2 篇）", report)
        self.assertIn("瞬间动态：28 条（本周新增 3 条）", report)
        self.assertIn("评论总数：234 条（本周新增 12 条）", report)
        self.assertIn("本周观察：内容更新节奏稳定", report)

    def test_html_escapes_custom_text(self):
        result = report_to_html("标题\n- <script>alert(1)</script>")
        self.assertNotIn("<script>", result)
        self.assertIn("&lt;script&gt;", result)

    def test_ai_mode(self):
        self.assertTrue(normalize_ai_mode("true", False))
        self.assertFalse(normalize_ai_mode("noai", True))
        self.assertTrue(normalize_ai_mode("default", True))

    def test_publish_intent_requires_explicit_action(self):
        self.assertTrue(
            has_explicit_publish_intent(
                "调用 publish_blog_weekly_report，生成并发布本周博客周报"
            )
        )
        self.assertTrue(has_explicit_publish_intent("请发布本周博客周报"))
        self.assertFalse(has_explicit_publish_intent("你好"))
        self.assertFalse(has_explicit_publish_intent("如何发布博客周报？"))
        self.assertFalse(has_explicit_publish_intent("暂不发布本周博客周报"))


if __name__ == "__main__":
    unittest.main()
