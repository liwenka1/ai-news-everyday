from base64 import b64decode
from contextlib import redirect_stderr
from dataclasses import replace
from importlib.util import find_spec
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import daily_news as news, source_cover, wechat


DAY = wechat.FIRST_ISSUE
LEAD = {"id": 1, "title": "一项研究", "summary": "团队公布测量结果。", "source": "研究所",
        "url": "https://publisher.example/research"}
IMAGE = "https://media.example/fig.png?a=1&b=2"
RIGHTS = "https://publisher.example/media"
PNG = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGNgAAAAAgABSK+kcQAAAABJRU5ErkJggg==")
COVER = source_cover.Cover("png", PNG, LEAD["url"], IMAGE, RIGHTS, "研究所", "研究团队发布的结构图。", "发布方提供给媒体报道使用。")
SELECTION = {"source_url": LEAD["url"], "image_url": IMAGE, "rights_url": RIGHTS, "credit": COVER.credit,
             "caption": COVER.caption, "rights_basis": COVER.rights_basis}
BODY = (f"# AI爱好者日报 #1：编辑改过的标题\n\n## 封面图\n\n待补图\n\n## 01｜{LEAD['title']}\n\n"
        f"{LEAD['summary']}\n\n来源 · [{LEAD['source']}](<{LEAD['url']}>)\n")


class SourceCoverTests(unittest.TestCase):
    def test_pending_decision_requires_a_real_attempt_to_read_the_lead(self):
        calls = []
        null = {"cover": None, "reason": "头条来源不可读。"}
        def ask(binary, prompt, data, *, research, evidence):
            calls.append(binary)
            events = []
            if len(calls) == 2:
                events = [{"kind": "tool.started", "payload": {"tool_name": "fetch_url", "tool_call_id": "x",
                           "arguments": {"url": LEAD["url"]}}},
                          {"kind": "tool.finished", "payload": {"tool_call_id": "x", "result": {"status": "error"}}}]
            events.append({"kind": "print.result", "payload": {"status": "finished", "result": json.dumps(null)}})
            return news.read_run((json.dumps({"item": event}) for event in events), require_fetch=False, evidence=evidence)
        with (patch.object(source_cover, "page_images", side_effect=ValueError("HTTP 403")),
              patch.object(news, "ask_deepcode", side_effect=ask), redirect_stderr(StringIO()) as log):
            self.assertIsNone(news.select_cover(LEAD, "deepcode"))
        self.assertEqual(calls, ["deepcode", "deepcode"])
        self.assertIn("头条读取失败", log.getvalue())

    def test_html_inventory_resolves_image_urls_and_preserves_captions(self):
        page = source_cover.PageImages(LEAD["url"])
        page.feed('<meta property="og:image" content="/share.jpg"><link rel="license" href="/media">'
                  '<figure><picture><source srcset="data:image/png;base64,QQ== 1w, /small.png 300w, /large.png?auto=a,b 800w"></picture>'
                  '<img src="//media.example/fig.png?a=1&amp;b=2" alt="研究"><figcaption>图为 <b>原始</b> 测量。</figcaption>'
                  '</figure><img src="data:image/png,123">')
        self.assertEqual(page.images[IMAGE]["figcaption"], "图为 原始 测量。")
        self.assertEqual(page.images[IMAGE]["alt"], "研究")
        self.assertIn("https://publisher.example/large.png?auto=a,b", page.images)
        self.assertEqual(page.usage_links(), [{"url": RIGHTS, "label": "license"}])
        self.assertEqual(len(page.images), 4)

    def test_deepcode_can_request_a_publisher_page_when_its_fetch_tool_fails(self):
        article = source_cover.PageImages(LEAD["url"])
        article.feed(f'<p>本次测量见图。</p><img src="{IMAGE}"><a href="/media">媒体使用说明</a>')
        terms = source_cover.PageImages(RIGHTS)
        terms.feed('<script>hidden JS</script><p>供媒体报道使用，请注明研究所。</p>')
        def choose(binary, prompt, data, *, research, evidence):
            evidence[news.source_key(LEAD["url"])] = ""
            self.assertIn("本次测量见图", data["source_text"])
            if "requested_page" not in data:
                return {"read_url": RIGHTS}, set()
            self.assertEqual(data["requested_page"]["text"], "供媒体报道使用，请注明研究所。")
            return {"cover": SELECTION}, set()
        with (patch.object(source_cover, "page_images", side_effect=[article, terms]) as pages,
              patch.object(news, "ask_deepcode", side_effect=choose), redirect_stderr(StringIO()),
              patch.object(source_cover, "fetch_public", return_value=(IMAGE, "image/png", PNG)) as download,
              patch.object(source_cover, "image_format", return_value="png")):
            self.assertEqual(news.select_cover(LEAD, "deepcode"), COVER)
            self.assertEqual([call.args[0] for call in pages.call_args_list], [LEAD["url"], RIGHTS])
            self.assertEqual(download.call_args.args, (IMAGE,))

    def test_selection_requires_fetched_lead_rights_and_image_in_that_article(self):
        fetched = {news.source_key(LEAD["url"]), news.source_key(RIGHTS)}
        def verify(selection, candidates, visited, evidence=None):
            return source_cover.verify(selection, LEAD, candidates, visited, evidence or {}, news.source_key)
        with (patch.object(source_cover, "fetch_public", return_value=(IMAGE, "image/png", PNG)) as download,
              patch.object(source_cover, "image_format", return_value="png")):
            with self.assertRaisesRegex(ValueError, "头条原文中"):
                verify(SELECTION, {}, fetched)
            with self.assertRaisesRegex(ValueError, "使用说明"):
                verify(SELECTION, {IMAGE}, {news.source_key(LEAD["url"])})
            with self.assertRaisesRegex(ValueError, "核实本期头条"):
                verify(dict(SELECTION, source_url=RIGHTS), {IMAGE}, fetched)
            download.assert_not_called()
            self.assertEqual(verify(SELECTION, {IMAGE}, fetched), COVER)
            self.assertEqual(verify(SELECTION, {}, fetched, {news.source_key(LEAD["url"]): f"![图]({IMAGE})"}), COVER)

    def test_original_bundle_preserves_bytes_and_hand_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle, dest = Path(tmp) / "bundle", Path(tmp) / "daily"
            dest.mkdir()
            # The former illustration used the very same basename as an original PNG could.
            (dest / f"{DAY}.png").write_bytes(b"old illustration")
            (dest / f"{DAY}.md").write_text(BODY.replace("待补图", f"![旧图]({DAY}.png)"), encoding="utf-8")
            self.assertFalse(wechat.complete(dest, DAY))
            markdown = wechat.with_cover(BODY, wechat.cover_text(DAY, COVER, news.plain_text))
            wechat.save_edition(DAY, markdown, PNG, bundle)
            hand_edit = (dest / f"{DAY}.md").read_text().replace(LEAD["summary"], "编辑保留的句子。")
            (dest / f"{DAY}.md").write_text(hand_edit, encoding="utf-8")
            target = wechat.copy_edition(DAY, bundle, dest, keep_text=True)
            self.assertIn("编辑保留的句子。", target.read_text())
            self.assertEqual(target.read_text().count(f"]({DAY}.png)"), 1)
            self.assertEqual((dest / f"{DAY}.png").read_bytes(), PNG)
            self.assertTrue(wechat.complete(dest, DAY))
            # The same story can keep a previously verified original on a transient failure.
            pending = Path(tmp) / "pending"
            wechat.save_edition(DAY, BODY, None, pending)
            self.assertFalse(wechat.complete(pending, DAY))
            wechat.copy_edition(DAY, pending, dest)
            self.assertTrue(wechat.complete(dest, DAY))
            # A change of original format removes the obsolete file for the same edition.
            jpg = replace(COVER, extension="jpg", data=b"\xff\xd8\xff" + b"fixture")
            markdown = wechat.with_cover(BODY, wechat.cover_text(DAY, jpg, news.plain_text))
            wechat.save_edition(DAY, markdown, jpg.data, bundle)
            wechat.copy_edition(DAY, bundle, dest)
            self.assertFalse((dest / f"{DAY}.png").exists())
            self.assertEqual((dest / f"{DAY}.jpg").read_bytes(), jpg.data)
            self.assertTrue(wechat.complete(dest, DAY))

    def test_pending_is_publishable_and_zero_news_is_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / f"{DAY}.png").write_bytes(b"old illustration")
            wechat.save_edition(DAY, BODY, None, folder)
            self.assertFalse((folder / f"{DAY}.png").exists())
            self.assertFalse(wechat.complete(folder, DAY))
            empty = wechat.format_article(DAY, [], {"items": []}, news.plain_text)
            wechat.save_edition(DAY, empty, None, folder)
            self.assertTrue(wechat.complete(folder, DAY))

    @unittest.skipUnless(find_spec("PIL"), "图片解码测试需要生成环境中的 Pillow")
    def test_download_decodes_without_reencoding(self):
        # A complete GIF with a normal trailing extension that must survive the download.
        gif = b64decode("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==") + b"trailer"
        self.assertEqual(source_cover.image_format(gif), "gif")
        with patch.object(source_cover, "fetch_public", return_value=(IMAGE, "image/png", PNG)):
            verified = source_cover.verify(SELECTION, LEAD, {IMAGE}, {news.source_key(LEAD["url"]), news.source_key(RIGHTS)},
                                           {}, news.source_key)
            self.assertEqual(verified.data, PNG)
        for invalid in (b"<html>denied</html>", gif[:12]):
            with self.assertRaises(ValueError):
                source_cover.image_format(invalid)
