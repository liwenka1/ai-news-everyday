from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from scripts import build_site


STORY = """摘要中有 &lt;em&gt; 和 &amp;。

来源 · [研究所](<https://example.org/item?a=1&b=2>)
"""
LEGACY = "# AI 新闻日报 · 2026-12-05\n\n北京时间 · 共 1 条\n\n## 1. 新闻标题\n\n" + STORY
ISSUE = "# AI爱好者日报 #2：编辑标题：A &amp; B\n\n## 封面图\n\n待补图\n\n## 01｜新闻标题\n\n" + STORY
COVER = """![封面](2026-12-11.png)

图片说明

图源 · [研究所](<https://example.org/item?a=1&b=2>) · [原图](<https://example.org/cover.png>)"""


class SiteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.daily = Path(tmp.name) / "daily"
        self.daily.mkdir()
        self.site = Path(tmp.name) / "dist"

    def read(self, day=""):
        return (self.site / day / "index.html").read_text(encoding="utf-8")

    def channel(self):
        root = ET.parse(self.site / "rss.xml").getroot()
        self.assertEqual((root.tag, root.get("version")), ("rss", "2.0"))
        return root.find("channel")

    def test_both_formats_use_the_complete_first_heading_and_link_adjacent_files(self):
        (self.daily / "2026-12-05.md").write_text(LEGACY, encoding="utf-8")
        (self.daily / "2026-12-11.md").write_text(ISSUE, encoding="utf-8")
        build_site.build(self.daily, self.site)
        home, latest, first = self.read(), self.read("2026-12-11"), self.read("2026-12-05")
        self.assertLess(home.index('href="2026-12-11/"'), home.index('href="2026-12-05/"'))
        for title, article in [("AI 新闻日报 · 2026-12-05", first), ("AI爱好者日报 #2：编辑标题：A &amp; B", latest)]:
            self.assertIn(f"<h2>{title}</h2>", home)
            self.assertIn(f"<h1>{title}</h1>", article)
            self.assertIn("摘要中有 &lt;em&gt; 和 &amp;。", article)
            self.assertIn('href="https://example.org/item?a=1&amp;b=2"', article)
        self.assertIn('href="../2026-12-05/" rel="prev"', latest)
        self.assertIn('href="../2026-12-11/" rel="next"', first)
        self.assertNotIn("待补图", latest)
        self.assertNotIn("<figure>", latest)

    def test_only_referenced_local_images_are_published(self):
        path = self.daily / "2026-12-11.md"
        path.write_text(ISSUE.replace("待补图", COVER), encoding="utf-8")
        (self.daily / "2026-12-11.jpg").write_bytes(b"unreferenced")
        build_site.build(self.daily, self.site)
        self.assertNotIn("<figure>", self.read("2026-12-11"))
        self.assertFalse(list(self.site.rglob("*.jpg")))

        path.with_suffix(".png").write_bytes(b"image")
        build_site.build(self.daily, self.site)
        self.assertIn('src="2026-12-11/2026-12-11.png"', self.read())
        self.assertEqual((self.site / "2026-12-11/2026-12-11.png").read_bytes(), b"image")
        self.assertIn("图片说明", self.read("2026-12-11"))
        self.assertIn('href="https://example.org/cover.png"', self.read("2026-12-11"))

    def test_no_news(self):
        (self.daily / "2026-12-10.md").write_text(
            "# AI爱好者日报 #1：当天核对的来源中暂无可收录新闻\n\n## 封面图\n\n本期暂无新闻。\n", encoding="utf-8")
        build_site.build(self.daily, self.site)
        self.assertIn("本期暂无新闻。", self.read("2026-12-10"))
        self.assertIn("本期暂无新闻。", self.channel().findtext("item/description"))

    def test_feed_has_full_issues_and_is_discoverable_on_both_pages(self):
        second = "## 02｜第二条\n\n第二条摘要。\n\n来源 · [媒体](<https://example.org/second>)"
        (self.daily / "2026-12-11.md").write_text(ISSUE + "\n" + second, encoding="utf-8")
        build_site.build(self.daily, self.site)
        feed = "https://daily.liwenkai.fun/rss.xml"
        for html in (self.read(), self.read("2026-12-11")):
            self.assertIn(f'rel="alternate" type="application/rss+xml" title="AI爱好者日报" href="{feed}"', html)
            self.assertIn(f'id="rss" href="{feed}"', html)

        channel = self.channel()
        self.assertEqual(channel.findtext("title"), "AI爱好者日报")
        self.assertEqual(channel.findtext("link"), "https://daily.liwenkai.fun/")
        self.assertEqual(channel.find("{http://www.w3.org/2005/Atom}link[@rel='self']").get("href"), feed)
        item, = channel.findall("item")
        self.assertEqual(item.findtext("title"), "AI爱好者日报 #2：编辑标题：A & B")
        self.assertEqual(item.findtext("link"), "https://daily.liwenkai.fun/2026-12-11/")
        self.assertEqual(item.findtext("guid"), item.findtext("link"))
        self.assertEqual(item.findtext("pubDate"), "Sat, 12 Dec 2026 00:00:00 +0800")
        body = item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded")
        self.assertEqual(body, item.findtext("description"))
        for field in ("新闻标题", "摘要中有 &lt;em&gt; 和 &amp;。", 'href="https://example.org/item?a=1&amp;b=2"',
                      "第二条", "第二条摘要。", 'href="https://example.org/second"'):
            self.assertIn(field, body)
        self.assertNotIn("待补图", body)

    def test_adding_cover_keeps_feed_identity_and_publication_date(self):
        path = self.daily / "2026-12-11.md"
        path.write_text(ISSUE, encoding="utf-8")
        build_site.build(self.daily, self.site)
        before = self.channel().find("item")
        self.assertNotIn("<img", before.findtext("description"))

        path.write_text(ISSUE.replace("待补图", COVER), encoding="utf-8")
        path.with_suffix(".png").write_bytes(b"image")
        build_site.build(self.daily, self.site)
        after, = self.channel().findall("item")
        for key in ("guid", "pubDate"):
            self.assertEqual(before.findtext(key), after.findtext(key))
        body = after.findtext("description")
        self.assertIn('src="https://daily.liwenkai.fun/2026-12-11/2026-12-11.png"', body)
        self.assertIn("图片说明", body)
        self.assertIn('href="https://example.org/cover.png"', body)

    def test_feed_keeps_only_latest_30_issues_in_order_without_pruning_site(self):
        days = [date(2026, 12, 5) - timedelta(days=i) for i in range(31)]
        for day in days:
            (self.daily / f"{day}.md").write_text(LEGACY.replace("2026-12-05", str(day)), encoding="utf-8")
        build_site.build(self.daily, self.site, "https://example.org/")
        self.assertEqual([item.findtext("link") for item in self.channel().findall("item")],
                         [f"https://example.org/{day}/" for day in days[:30]])
        self.assertIn(f'href="{days[-1]}/"', self.read())
