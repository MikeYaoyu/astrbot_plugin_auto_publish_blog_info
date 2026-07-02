import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from blog_report import current_week_window
from halo_client import HaloClient, calculate_snapshot


def resource(spec=None, timestamp="2026-07-01T00:00:00Z", annotations=None):
    return {
        "metadata": {
            "creationTimestamp": timestamp,
            "annotations": annotations or {},
        },
        "spec": spec or {},
    }


class HaloClientTests(unittest.TestCase):
    def setUp(self):
        self.window = current_week_window(
            datetime(2026, 7, 2, 12, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        )

    def test_snapshot_filters_unpublished_private_and_hidden(self):
        posts = [
            resource({"publish": True, "publishTime": "2026-07-01T00:00:00Z"}),
            resource({"publish": False}),
        ]
        moments = [
            resource(
                {
                    "approved": True,
                    "visible": "PUBLIC",
                    "releaseTime": "2026-07-01T00:00:00Z",
                }
            ),
            resource({"approved": True, "visible": "PRIVATE"}),
        ]
        comments = [
            resource({"approved": True, "hidden": False}),
            resource({"approved": True, "hidden": True}),
        ]
        snapshot = calculate_snapshot(posts, moments, comments, self.window)
        self.assertEqual(1, snapshot.stats.posts_total)
        self.assertEqual(1, snapshot.stats.moments_total)
        self.assertEqual(1, snapshot.stats.comments_total)
        self.assertEqual(1, snapshot.stats.posts_new)
        self.assertEqual(1, snapshot.stats.moments_new)
        self.assertEqual(1, snapshot.stats.comments_new)

    def test_period_annotation_detects_duplicate(self):
        moments = [
            resource(
                {"approved": True, "visible": "PUBLIC"},
                annotations={
                    "astrbot-plugin-auto-publish/report-period": "2026-W27"
                },
            )
        ]
        self.assertIsNotNone(
            HaloClient.find_report_for_period(moments, "2026-W27")
        )
        self.assertIsNone(
            HaloClient.find_report_for_period(moments, "2026-W28")
        )


if __name__ == "__main__":
    unittest.main()
