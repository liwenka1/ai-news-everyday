"""Build a static reading site from the existing daily archives."""

from datetime import date
from html import escape
from pathlib import Path
import shutil
from string import Template

from . import wechat


ROOT = Path(__file__).resolve().parents[1]
WEBSITE = ROOT / "website"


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
      <img src="{name}" alt="">
      <figcaption>{escape(caption)} <span>图源 · {" · ".join(links)}</span></figcaption>
    </figure>"""


def story_html(story):
    number = f'{story["id"]:02d}'
    return f"""<section id="news-{number}">
      <h2><span>{number}</span>{escape(story["title"])}</h2>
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


def build(archive, output):
    layout = Template((WEBSITE / "layout.html").read_text(encoding="utf-8"))
    files = sorted(archive.glob("????-??-??.md"), reverse=True)
    output.mkdir(parents=True, exist_ok=True)
    for asset in ("style.css", "sun.svg"):
        shutil.copyfile(WEBSITE / asset, output / asset)

    rows = []
    for index, path in enumerate(files):
        day = date.fromisoformat(path.stem)
        markdown = path.read_text(encoding="utf-8")
        title = escape(wechat.archive_text(markdown.partition("\n")[0].removeprefix("# ")))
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
        article = layout.substitute(
            view="issue", root="../", title=title,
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
        view="home", root="./", title="AI爱好者日报", description="每日精选 AI 新闻，按日期浏览摘要和原文。",
        heading='<h1><img src="sun.svg" alt=""><span>AI</span>爱好者日报</h1>',
        content='<ol aria-label="全部日报">' + "\n".join(rows) + "</ol>" if rows else "<p>暂无日报。</p>",
        footer=f'<span>共 {len(rows)} 篇日报</span><a href="#top">返回顶部 ↑</a>',
    )
    (output / "index.html").write_text(home, encoding="utf-8")


if __name__ == "__main__":
    build(ROOT / "daily", ROOT / "dist")
