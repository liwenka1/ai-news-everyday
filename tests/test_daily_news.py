import contextlib
from datetime import date
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import daily_news as news
from scripts import news_sources
from scripts.publication_time import ArticleMetadata, publisher_timestamp


DAY = date(2026, 12, 5)


def story(number):
    return {
        "title": f"新闻 {number}",
        "summary": "这项更新已发布。",
        "source": "新闻源",
        "url": f"https://example.com/news/{number}",
        "published": "2026-12-04T16:00:00Z",
    }


def event(kind, **payload):
    return json.dumps({"item": {"kind": kind, "payload": payload}})


class DailyNewsTests(unittest.TestCase):
    def test_midnight_and_cross_year_rerun(self):
        self.assertEqual(news.report_date("", "2026-12-31T15:59:59Z"), date(2026, 12, 30))
        self.assertEqual(news.report_date("", "2026-12-31T16:00:00Z"), date(2026, 12, 31))
        self.assertEqual(news.report_date("2026-12-05", "2027-01-10T16:00:00Z"), DAY)
        for invalid in ["2026-02-30", "20261205", "../2026-12-05"]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                news.report_date(invalid)

    def test_scheduled_checks_retry_only_yesterday_until_archived(self):
        def check_at(anchor):
            with (
                patch.dict("os.environ", {"AI_NEWS_RUN_CREATED_AT": anchor}),
                patch("sys.argv", ["daily_news", "--plan", "missing", ""]),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                news.main()
                return output.getvalue().strip()

        with tempfile.TemporaryDirectory() as workspace:
            root = Path(workspace)
            with patch.object(news, "ROOT", root), patch.object(news, "generate") as generate:
                # The Dec 5 and 6 editions are absent throughout this test.
                self.assertEqual(check_at("2026-12-07T16:00:00Z"), "2026-12-07")
                self.assertEqual(check_at("2026-12-08T10:17:00Z"), "2026-12-07")
                news.archive(date(2026, 12, 7), "已归档", root / "daily")
                self.assertEqual(check_at("2026-12-08T15:59:59Z"), "")
                self.assertEqual(check_at("2026-12-08T16:00:00Z"), "2026-12-08")
                generate.assert_not_called()

    def test_a_full_day_of_missed_triggers_leaves_the_older_gap_for_manual_runs(self):
        with tempfile.TemporaryDirectory() as workspace:
            root = Path(workspace)
            news.archive(DAY, "首期", root / "daily")
            for mode, requested, expected in [
                ("missing", "", "2026-12-08"),
                ("regenerate", "", "2026-12-08"),
                ("regenerate", "2026-12-05", "2026-12-05"),
            ]:
                with (
                    self.subTest(mode=mode, date=requested),
                    patch.object(news, "ROOT", root),
                    patch.dict("os.environ", {"AI_NEWS_RUN_CREATED_AT": "2026-12-08T16:17:00Z"}),
                    patch("sys.argv", ["daily_news", "--plan", mode, requested]),
                    contextlib.redirect_stdout(io.StringIO()) as output,
                ):
                    news.main()
                    self.assertEqual(output.getvalue().strip(), expected)

    def test_only_successful_fetches_in_this_run_count(self):
        good, bad = story(1)["url"], story(2)["url"]
        calls = [
            event("tool.started", tool_name="fetch_url", tool_call_id="a", arguments={"url": good}),
            event("tool.started", tool_name="fetch_url", tool_call_id="b", arguments={"url": bad}),
            event("tool.finished", tool_call_id="b", result={"status": "error"}),
            event("tool.finished", tool_call_id="a", result={"status": "success"}),
        ]
        answer = {"date": DAY.isoformat(), "items": []}
        finished = event("print.result", status="finished", result=json.dumps(answer))
        result, fetched = news.read_run([*calls, finished])
        self.assertEqual(result, answer)
        self.assertEqual(fetched, {news.source_key(good)})
        self.assertIn("共 0 条", news.render(DAY, result, fetched))
        with self.assertRaises(ValueError):
            news.read_run([finished])
        with self.assertRaisesRegex(ValueError, "timeout"):
            news.read_run([*calls, event("print.result", status="timeout", error="timeout")])

    def test_date_sources_duplicates_and_ten_item_limit(self):
        stories = [story(i) for i in range(12)]
        past_window = dict(story(20), published="2026-12-05T16:00:00Z")
        candidates = [past_window, story(30), stories[0], *stories]
        fetched = {news.source_key(item["url"]) for item in [past_window, *stories]}
        with contextlib.redirect_stderr(io.StringIO()):
            markdown = news.render(DAY, {"date": DAY.isoformat(), "items": candidates}, fetched)
        self.assertEqual(markdown.count("\n## "), 10)
        self.assertIn("共 10 条", markdown)
        self.assertIn("## 10. 新闻 9\n", markdown)
        self.assertNotIn("新闻 20", markdown)
        self.assertNotIn("新闻 30", markdown)
        with self.assertRaises(ValueError), contextlib.redirect_stderr(io.StringIO()):
            news.render(DAY, {"date": DAY.isoformat(), "items": [past_window]}, fetched)

    def test_rerun_replaces_one_file_and_failure_preserves_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with (
                patch.object(news, "ROOT", root),
                patch("sys.argv", ["daily_news", DAY.isoformat()]),
                patch.object(news, "generate", side_effect=["第一版", "第二版", ValueError("检索失败")]),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                news.main()
                news.main()
                with self.assertRaises(ValueError):
                    news.main()
            target = root / "daily/2026-12-05.md"
            self.assertEqual(list(target.parent.iterdir()), [target])
            self.assertEqual(target.read_text(encoding="utf-8"), "第二版")

    def test_publisher_time_overrules_the_models_local_date(self):
        article = ArticleMetadata()
        article.feed('<meta property="article:published_time" content="2026-12-06T01:32:16Z">')
        wrong_day = dict(story(1), published="2026-12-05")
        valid = story(2)
        fetched = {news.source_key(item["url"]) for item in [wrong_day, valid]}
        times = {wrong_day["url"]: article.timestamps[0]}
        with contextlib.redirect_stderr(io.StringIO()):
            report = news.render(DAY, {"date": DAY.isoformat(), "items": [wrong_day, valid]}, fetched, times.get)
        self.assertIn("共 1 条", report)
        self.assertNotIn("新闻 1", report)

    def test_metadata_checks_only_connect_to_public_publishers(self):
        with (
            patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 443))]),
            patch("socket.create_connection") as connect,
        ):
            self.assertIsNone(publisher_timestamp("https://example.com/news"))
            connect.assert_not_called()

    def test_rss_pagination_stops_after_the_target_day(self):
        def feed(day, number):
            return (f"<rss><channel><item><pubDate>{day} Dec 2026 16:00:00 GMT</pubDate>"
                    f"<link>https://example.com/{number}</link><title>新闻</title></item></channel></rss>").encode()

        with patch.object(news_sources, "download", side_effect=[feed("04", 1), feed("03", 2)]) as download:
            items = list(news_sources.rss("媒体", "https://example.com/feed", DAY, pages=5))
        self.assertEqual([item["url"] for item in items], ["https://example.com/1"])
        self.assertEqual(download.call_count, 2)
        self.assertEqual(download.call_args.args[0], "https://example.com/feed?paged=2")


if __name__ == "__main__":
    unittest.main()
