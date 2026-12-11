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
                patch.object(news, "latest_deepcode", return_value=contextlib.nullcontext("deepcode")),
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

    def test_wechat_round_trip_keeps_original_sources_and_issue_number(self):
        day = news.wechat.FIRST_ISSUE
        markdown = (f"# AI 新闻日报 · {day}\n\n北京时间 · 共 1 条\n\n"
                    "## 1. 一项研究\n\n研究团队公布测量结果。\n\n来源 · [原文](<https://example.com/a?x=1&y=2>)\n")
        stories = news.wechat.archive_stories(markdown, day)
        edit = {"theme": "research", "cover_line": "一项测量", "items": [
            {"id": 1, "title": "团队公布新测量", "summary": "结果来自仿真；测试涵盖两项。",
             "url": "https://example.com/wrong"}]}
        article = news.wechat.format_article(day, stories, edit, news.plain_text)
        self.assertTrue(article.startswith("# AI爱好者日报 #1：团队公布新测量\n"))
        self.assertEqual(article.count(f"]({day}.png)"), 1)
        self.assertIn("## 01｜团队公布新测量", article)
        self.assertIn("结果来自仿真。测试涵盖两项。", article)
        self.assertEqual(news.wechat.archive_stories(article, day)[0]["url"], stories[0]["url"])
        self.assertEqual(news.wechat.issue_number(date(2026, 12, 11)), 2)
        edit["items"][0]["id"] = 2
        with self.assertRaisesRegex(ValueError, "顺序"):
            news.wechat.format_article(day, stories, edit, news.plain_text)
        with self.assertRaisesRegex(ValueError, "条目或来源"):
            news.wechat.archive_stories(markdown.replace("共 1 条", "共 2 条"), day)

    def test_scheduled_wechat_check_requires_both_files(self):
        with tempfile.TemporaryDirectory() as workspace:
            folder = Path(workspace)
            day = news.wechat.FIRST_ISSUE
            article = folder / f"{day}.md"
            article.write_text(f"# AI爱好者日报 #1：标题\n")
            self.assertFalse(news.wechat.complete(folder, day))
            article.with_suffix(".png").write_bytes(b"\x89PNG\r\n\x1a\n")
            self.assertTrue(news.wechat.complete(folder, day))
            article.write_text(f"# AI 新闻日报 · {day}\n")
            self.assertFalse(news.wechat.complete(folder, day))

    def test_editing_an_archived_report_does_not_relax_research_verification(self):
        payload = event("print.result", status="finished", result='{"items":[]}')
        self.assertEqual(news.read_run([payload], require_fetch=False), ({"items": []}, set()))
        with self.assertRaisesRegex(ValueError, "未成功读取"):
            news.read_run([payload])

    def test_cover_failure_preserves_the_previous_article_and_image(self):
        day = news.wechat.FIRST_ISSUE
        with tempfile.TemporaryDirectory() as workspace:
            directory = Path(workspace)
            article, cover = directory / f"{day}.md", directory / f"{day}.png"
            article.write_text("旧稿", encoding="utf-8")
            cover.write_bytes(b"old-cover")
            with patch.object(news.wechat, "draw_cover", side_effect=OSError("字体不可用")):
                with self.assertRaises(OSError):
                    news.wechat.save_edition(day, "新稿", {}, directory, directory / "art.jpg")
            self.assertEqual(article.read_text(encoding="utf-8"), "旧稿")
            self.assertEqual(cover.read_bytes(), b"old-cover")

    def test_new_day_researches_once_and_retries_an_incomplete_edit(self):
        day = date(2026, 12, 11)
        original = (f"# AI 新闻日报 · {day}\n\n北京时间 · 共 1 条\n\n"
                    "## 1. 模型发布\n\n团队公布了一项测试。\n\n来源 · [发布方](<https://example.com/new>)\n")
        edit = {"theme": "research", "cover_line": "一次新测试",
                "items": [{"id": 1, "title": "团队发布模型", "summary": "团队公布了一项测试。"}]}
        with tempfile.TemporaryDirectory() as workspace:
            root = Path(workspace)
            (root / "prompts").mkdir()
            (root / "prompts/wechat.md").write_text("请改稿", encoding="utf-8")
            with (
                patch.object(news, "ROOT", root),
                patch("sys.argv", ["daily_news", str(day)]),
                patch.object(news, "latest_deepcode", return_value=contextlib.nullcontext("deepcode")),
                patch.object(news, "generate", return_value=original) as research,
                patch.object(news, "ask_deepcode", side_effect=[({}, set()), (edit, set())]) as editor,
                patch.object(news.wechat, "draw_cover",
                             side_effect=lambda day, edit, art, path: path.write_bytes(b"\x89PNG\r\n\x1a\n")),
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()),
            ):
                news.main()
            research.assert_called_once_with(day, "deepcode")
            self.assertEqual(editor.call_count, 2)
            self.assertTrue(news.wechat.complete(root / "daily", day))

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
