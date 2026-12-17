from pathlib import Path
import tempfile
import unittest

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
