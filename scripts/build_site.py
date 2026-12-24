"""Build the static reading site and full-text RSS feed from the daily archives."""

from datetime import date, datetime, time, timedelta
from email.utils import format_datetime
from html import escape
import os
from pathlib import Path
import shutil
from string import Template
import xml.etree.ElementTree as ET

from . import wechat
from .news_sources import BEIJING


ROOT = Path(__file__).resolve().parents[1]
WEBSITE = ROOT / "website"
SITE_URL = "https://daily.liwenkai.fun"
FEED_LIMIT = 30


def external_link(label, url):
    if not url.startswith(("https://", "http://")):
        raise ValueError("原文链接缺少 HTTP 或 HTTPS 协议")
    return f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer">{escape(label)}</a>'


def cover_figure(markdown, name):
    block = wechat.cover_section(markdown)[1]
    credit = wechat.CREDIT.search(block)
    caption = wechat.archive_text(block[:credit.start()].strip().partition("\n")[2].strip())
    links = [external_link(wechat.archive_text(credit[1]), credit[2]), external_link("原图", credit[3])]
    if credit[4]:
        links.append(external_link("使用说明", credit[4]))
    return f"""<figure>
      <img src="{escape(name)}" alt="">
      <figcaption>{escape(caption)} <span>图源 · {" · ".join(links)}</span></figcaption>
    </figure>"""


def story_html(story):
    number = f'{story["id"]:02d}'
    return f"""<section id="news-{number}">
      <h2><span>{number}</span> {escape(story["title"])}</h2>
      <p>{escape(story["summary"])}</p>
      <div class="source">来源 · {external_link(story["source"], story["url"])}</div>
    </section>"""


def navigation(files, index):
    older = newer = ""
    if index + 1 < len(files):
        older = f'<a href="../{files[index + 1].stem}/" rel="prev">← 上一期</a>'
    if index:
        newer = f'<a href="../{files[index - 1].stem}/" rel="next">下一期 →</a>'
    return f'<nav aria-label="翻阅日报">{older}<a href="../">全部日报</a>{newer}</nav>'


def write_feed(path, site_url, entries):
    rss = ET.Element("rss", {
        "version": "2.0", "xmlns:atom": "http://www.w3.org/2005/Atom",
        "xmlns:content": "http://purl.org/rss/1.0/modules/content/",
    })
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "AI爱好者日报"
    ET.SubElement(channel, "link").text = f"{site_url}/"
    ET.SubElement(channel, "description").text = "每日精选 AI 新闻，含完整日报、中文摘要和原文链接。"
    ET.SubElement(channel, "language").text = "zh-CN"
    ET.SubElement(channel, "atom:link", href=f"{site_url}/rss.xml", rel="self", type="application/rss+xml")

    for day, title, body in entries:
        url = f"{site_url}/{day}/"
        # Use the scheduled publication time even when a cover is added or an issue is rebuilt.
        published = datetime.combine(day + timedelta(days=1), time.min, BEIJING)
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = title
        ET.SubElement(item, "link").text = url
        ET.SubElement(item, "guid", isPermaLink="true").text = url
        ET.SubElement(item, "pubDate").text = format_datetime(published)
        # Some readers only display the RSS 2.0 description.
        ET.SubElement(item, "description").text = body
        ET.SubElement(item, "content:encoded").text = body

    ET.indent(rss)
    ET.ElementTree(rss).write(path, encoding="utf-8", xml_declaration=True)


def build(archive, output, site_url=SITE_URL):
    site_url = site_url.rstrip("/")
    feed_url = escape(f"{site_url}/rss.xml")
    layout = Template((WEBSITE / "layout.html").read_text(encoding="utf-8"))
    files = sorted(archive.glob("????-??-??.md"), reverse=True)
    output.mkdir(parents=True, exist_ok=True)
    for asset in ("style.css", "sun.svg"):
        shutil.copyfile(WEBSITE / asset, output / asset)

    rows = []
    entries = []
    for index, path in enumerate(files):
        day = date.fromisoformat(path.stem)
        markdown = path.read_text(encoding="utf-8")
        raw_title = wechat.archive_text(markdown.partition("\n")[0].removeprefix("# "))
        title = escape(raw_title)
        stories = wechat.archive_stories(markdown, day)
        _, image = wechat.inspect_edition(markdown, day)
        directory = output / path.stem
        directory.mkdir(exist_ok=True)

        thumbnail = figure = ""
        if image and (archive / image).is_file():
            shutil.copyfile(archive / image, directory / image)
            thumbnail = f'<img src="{day}/{image}" alt="" loading="lazy" decoding="async">'
            figure = cover_figure(markdown, image)

        stamp = "" if path.stem in title else f'<time datetime="{day}">{day:%Y.%m.%d}</time>'
        latest = '<span class="latest">最新</span>' if index == 0 else ""
        rows.append(f"""<li><a class="entry" href="{day}/">
          <div><div class="meta">{stamp}{latest}</div><h2>{title}</h2></div>
          {thumbnail}
        </a></li>""")

        news = "\n".join(map(story_html, stories)) or f"<p>{wechat.EMPTY}</p>"
        if index < FEED_LIMIT:
            cover = cover_figure(markdown, f"{site_url}/{day}/{image}") if figure else ""
            body = f"<p>{day} · {len(stories)} 条新闻</p>\n{cover}\n{news}"
            entries.append((day, raw_title, body))

        article = layout.substitute(
            view="issue", root="../", title=title, feed_url=feed_url,
            description=escape(stories[0]["summary"]) if stories else wechat.EMPTY,
            heading='<a href="../">← 全部日报</a>',
            content=f"""<article>
              <div class="meta">{stamp}<span>{len(stories)} 条新闻</span></div>
              <h1>{title}</h1>
              {figure}
              {news}
            </article>""",
            footer=navigation(files, index),
        )
        (directory / "index.html").write_text(article, encoding="utf-8")

    home = layout.substitute(
        view="home", root="./", title="AI爱好者日报", feed_url=feed_url,
        description="每日精选 AI 新闻，按日期浏览摘要和原文。",
        heading='<h1><img src="sun.svg" alt=""><span>AI</span>爱好者日报</h1>',
        content='<ol aria-label="全部日报">' + "\n".join(rows) + "</ol>" if rows else "<p>暂无日报。</p>",
        footer=f'<span>共 {len(rows)} 篇日报</span><a href="#top">返回顶部 ↑</a>',
    )
    (output / "index.html").write_text(home, encoding="utf-8")
    write_feed(output / "rss.xml", site_url, entries)


if __name__ == "__main__":
    build(ROOT / "daily", ROOT / "dist", os.environ.get("SITE_URL") or SITE_URL)
