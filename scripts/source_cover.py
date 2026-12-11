"""Expose a publisher's image references to DeepCode and verify its selection."""

from dataclasses import dataclass
from html import unescape
from html.parser import HTMLParser
from http.client import HTTPException
from io import BytesIO
import re
from urllib.parse import urldefrag, urljoin, urlsplit

from .public_http import fetch_public


EXTENSIONS = {"JPEG": "jpg", "PNG": "png", "GIF": "gif", "WEBP": "webp"}
READ_ERRORS = (OSError, ValueError, HTTPException)


def https_url(value):
    if not isinstance(value, str) or not value or re.search(r"[\s<>\\]", value):
        raise ValueError("图片或来源地址无效")
    url = urldefrag(value)[0]
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.port not in (None, 443):
        raise ValueError("图片或来源应为 HTTPS 地址")
    return url


def srcset_urls(value):
    # Commas inside a CDN URL or data URI are part of the URL. A width/density
    # descriptor and its trailing comma introduce the next candidate.
    rest = value.strip()
    while rest:
        words = rest.split(maxsplit=1)
        url = words[0]
        rest = words[1] if len(words) == 2 else ""
        yield url.rstrip(",")
        if not url.endswith(","):
            rest = rest.partition(",")[2]
        rest = rest.lstrip(" ,\t\r\n\f")


class PageImages(HTMLParser):
    def __init__(self, base):
        super().__init__()
        self.base = base
        self.images = {}
        self.links = {}
        self.text = []
        self.hidden = None
        self.anchor = None
        self.figure = None
        self.in_caption = False

    def add(self, value, label, kind):
        if not value:
            return
        try:
            url = https_url(urljoin(self.base, value.strip()))
        except ValueError:
            return
        candidate = self.images.setdefault(url, {"url": url, "kind": kind})
        if label:
            candidate["alt"] = label[:300]
        if self.figure is not None:
            self.figure["images"].append(candidate)

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if self.hidden:
            return
        if tag in {"script", "style", "noscript", "svg", "template"}:
            self.hidden = tag
        elif tag == "a" and a.get("href"):
            try:
                url = https_url(urljoin(self.base, a["href"]))
            except ValueError:
                self.anchor = None
                return
            self.anchor = (url, [])
            self.links.setdefault(url, a.get("title", ""))
            if re.search(r"\.(?:jpe?g|png|gif|webp)$", urlsplit(url).path, re.IGNORECASE):
                self.add(url, a.get("title"), "原文图片链接")
        elif tag == "figure":
            self.figure = {"images": [], "text": []}
        elif tag == "figcaption":
            self.in_caption = True
        elif tag == "meta" and (a.get("property") or a.get("name")) in {
            "og:image", "og:image:url", "og:image:secure_url", "twitter:image", "twitter:image:src"
        }:
            self.add(a.get("content"), "", "页面分享图")
        elif tag == "link":
            rel = a.get("rel", "").lower().split()
            if "image_src" in rel:
                self.add(a.get("href"), "", "页面图片")
            if "license" in rel and a.get("href"):
                self.links[urljoin(self.base, a["href"])] = "license"
        elif tag in {"img", "source"}:
            if tag == "img":
                for key in ("src", "data-src", "data-original"):
                    self.add(a.get(key), a.get("alt"), "正文图片")
            for src in srcset_urls(a.get("srcset") or a.get("data-srcset") or ""):
                self.add(src, a.get("alt"), "响应式图片")

    def handle_data(self, data):
        if self.hidden or not data.strip():
            return
        self.text.append(data.strip())
        if self.anchor is not None:
            self.anchor[1].append(data.strip())
        if self.in_caption and self.figure is not None:
            self.figure["text"].append(data)

    def handle_endtag(self, tag):
        if self.hidden:
            if self.hidden == tag:
                self.hidden = None
            return
        if tag == "a" and self.anchor is not None:
            url, words = self.anchor
            if words:
                self.links[url] = " ".join(words)[:200]
            self.anchor = None
        elif tag == "figcaption":
            self.in_caption = False
        elif tag == "figure" and self.figure is not None:
            caption = " ".join(" ".join(self.figure["text"]).split())[:400]
            if caption:
                for image in self.figure["images"]:
                    image["figcaption"] = caption
            self.figure = None
            self.in_caption = False

    def excerpt(self):
        text = " ".join(" ".join(self.text).split())
        return text if len(text) <= 28000 else text[:18000] + " […] " + text[-10000:]

    def usage_links(self):
        terms = r"licen[cs]|copyright|permissions?|media|press|terms|polic|brand|版权|授权|转载|许可|条款|媒体"
        return [{"url": url, "label": label} for url, label in self.links.items()
                if url.startswith("https://") and re.search(terms, url + " " + label, re.IGNORECASE)][:40]


def page_images(url):
    final, mime, data = fetch_public(url, accept="text/html", limit=4 * 1024 * 1024, truncate=True)
    if "html" not in mime.lower():
        raise ValueError("头条来源未返回 HTML")
    page = PageImages(final)
    page.feed(data.decode("utf-8", errors="replace"))
    page.close()
    return page


@dataclass(frozen=True)
class Cover:
    extension: str
    data: bytes
    source_url: str
    image_url: str
    rights_url: str
    credit: str
    caption: str
    rights_basis: str


def image_format(data):
    from PIL import Image

    try:
        with Image.open(BytesIO(data)) as image:
            extension = EXTENSIONS.get(image.format)
            if not extension:
                raise ValueError("原图格式不支持")
            image.verify()
        # verify() does not decode JPEG scans. Also check that the original is readable.
        with Image.open(BytesIO(data)) as image:
            image.load()
        return extension
    except (Image.DecompressionBombError, SyntaxError, OSError) as error:
        raise ValueError("原图数据损坏或像素尺寸过大") from error


def evidence_urls(text):
    # Some fetch_url responses include Markdown image URLs omitted by the HTML parser.
    return {url.rstrip(").,，。") for url in re.findall(r"""https://[^\s<>"'\[\]\\]+""", unescape(text))}


def verify(selection, lead, candidates, fetched, evidence, key):
    if not isinstance(selection, dict):
        raise ValueError("DeepCode 选图结果格式错误")
    source = https_url(selection.get("source_url"))
    image = https_url(selection.get("image_url"))
    rights = https_url(selection.get("rights_url"))
    if key(source) != key(lead["url"]) or key(source) not in fetched:
        raise ValueError("DeepCode 未核实本期头条原文")
    if image not in candidates and image not in evidence_urls(evidence.get(key(source), "")):
        raise ValueError("头条原文中未找到这张图的地址")
    if key(rights) not in fetched:
        raise ValueError("DeepCode 未读取所引用的图片使用说明")
    def field_text(field):
        value = selection.get(field)
        if not isinstance(value, str) or not value.strip() or len(value) > 400:
            raise ValueError("图片缺少署名、图注或使用依据")
        return " ".join(value.split())
    credit, caption, basis = (field_text(field) for field in ("credit", "caption", "rights_basis"))
    _, _, data = fetch_public(image, accept="image/*", limit=20 * 1024 * 1024)
    return Cover(image_format(data), data, lead["url"], image, rights, credit, caption, basis)
