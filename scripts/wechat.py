"""Format, verify and publish a dated WeChat article and its original cover."""

import argparse
from datetime import date
from html import unescape
from pathlib import Path
import re
import shutil
import tempfile

from .source_cover import EXTENSIONS, https_url


FIRST_ISSUE = date(2026, 12, 10)
HEADING = re.compile(r"^## (.+)$", re.MULTILINE)
NUMBERED = re.compile(r"(\d+)(?:\. |｜)(.+)")
SOURCE = re.compile(r"(.+?)\n\n来源 · \[([^\n]+)\]\(<(https?://[^\s<>]+)>\)", re.DOTALL)
CREDIT = re.compile(r"^图源 · \[([^\n]+)\]\(<([^<>\s]+)>\) · \[原图\]\(<([^<>\s]+)>\)"
                    r"(?: · \[使用说明\]\(<([^<>\s]+)>\))?$", re.MULTILINE)
PENDING = "待补图"
EMPTY = "本期暂无新闻。"


def issue_number(day):
    return (day - FIRST_ISSUE).days + 1


def is_edition(markdown, day):
    return markdown.startswith(f"# AI爱好者日报 #{issue_number(day)}：")


def archive_text(text):
    """Undo plain_text escaping before rendering an archived field."""
    return unescape(re.sub(r"\\([\\`*_~\[\]|])", r"\1", text))


def archive_stories(markdown, day):
    header = markdown.split("\n## ", 1)[0]
    if not is_edition(markdown, day) and header.splitlines()[:1] != [f"# AI 新闻日报 · {day}"]:
        raise ValueError("归档日期或期号不符")
    count = re.search(r"^(?:\d{4}-\d{2}-\d{2} · )?北京时间 · 共 (\d+) 条(?: · .*)?$", header, re.MULTILINE)
    headings = list(HEADING.finditer(markdown))

    stories = []
    for i, heading in enumerate(headings):
        if heading[1] == "封面图":
            continue
        entry = NUMBERED.fullmatch(heading[1])
        if not entry or int(entry[1]) != len(stories) + 1:
            raise ValueError("归档条目序号不连续")
        end = headings[i + 1].start() if i + 1 < len(headings) else len(markdown)
        body = SOURCE.fullmatch(markdown[heading.end():end].strip())
        if not body:
            raise ValueError("归档中的条目或来源不完整")
        stories.append(dict(id=int(entry[1]), title=archive_text(entry[2]), summary=archive_text(body[1]),
                            source=archive_text(body[2]), url=body[3]))
    if (len(stories) > 10 or (count and len(stories) != int(count[1])) or
            (not stories and not count and EMPTY not in markdown)):
        raise ValueError("归档中的条目或来源不完整")
    return stories


def format_article(day, stories, edit, plain_text):
    items = edit.get("items") if isinstance(edit, dict) else None
    if not isinstance(items, list) or len(items) != len(stories):
        raise ValueError("编辑结果条数与归档不符")
    sections = []
    headline = "当天核对的来源中暂无可收录新闻"
    for source, item in zip(stories, items):
        if not isinstance(item, dict) or type(item.get("id")) is not int or item["id"] != source["id"]:
            raise ValueError("编辑结果的条目顺序与来源不符")
        title = plain_text(item.get("title"))
        raw_summary = item.get("summary")
        if not isinstance(raw_summary, str):
            raise ValueError(f"第 {item['id']} 条缺少摘要")
        raw_summary = re.sub(r"[;；]\s*", "。", raw_summary)
        if len(" ".join(raw_summary.split())) > 105:
            raise ValueError(f"第 {item['id']} 条仍太长，请只保留核心变化和一个细节")
        if not sections:
            headline = title
        sections.append(f"## {item['id']:02d}｜{title}\n\n{plain_text(raw_summary)}\n\n来源 · "
                        f"[{plain_text(source['source'])}](<{source['url']}>)")
    return "\n\n".join([f"# AI爱好者日报 #{issue_number(day)}：{headline}",
                         f"## 封面图\n\n{PENDING if stories else EMPTY}", *sections]) + "\n"


def cover_text(day, cover, plain_text):
    caption = plain_text(cover.caption)
    return (f"![{caption}]({day}.{cover.extension})\n\n{caption}\n\n"
            f"图源 · [{plain_text(cover.credit)}](<{cover.source_url}>) · "
            f"[原图](<{cover.image_url}>)")


def cover_section(markdown):
    return re.search(r"^## 封面图\n(.*?)(?=^## |\Z)", markdown, re.MULTILINE | re.DOTALL)


def with_cover(markdown, block):
    section = cover_section(markdown)
    if section:
        before, after = markdown[:section.start()], markdown[section.end():]
    else:
        # The original template put an illustration and a dateline between the title and story 01.
        before = markdown.split("\n", 1)[0] + "\n\n"
        first = HEADING.search(markdown)
        after = markdown[first.start():] if first else ""
    return before + "## 封面图\n\n" + block + ("\n\n" if after else "\n") + after


def inspect_edition(markdown, day):
    if day < FIRST_ISSUE:
        return "legacy", None
    if not is_edition(markdown, day):
        raise ValueError("归档缺少公众号刊名或期号")
    stories = archive_stories(markdown, day)
    section = cover_section(markdown)
    if not section:
        raise ValueError("归档缺少封面图栏目")
    block = section[1].strip()
    if not stories and block == EMPTY:
        return "empty", None
    if stories and block == PENDING:
        return "pending", None
    image = re.match(r"!\[[^\n]+\]\(([^)\s]+)\)\n", block)
    credit = CREDIT.search(block)
    if not stories or not image or not credit or credit[2] != stories[0]["url"]:
        raise ValueError("封面缺少头条原文或原图链接")
    for url in filter(None, credit.group(2, 3, 4)):
        https_url(url)
    if image[1] not in {f"{day}.{ext}" for ext in EXTENSIONS.values()}:
        raise ValueError("归档引用了不属于本期的图片")
    return "original", image[1]


def check_image(name, head):
    ext = name.rsplit(".", 1)[-1]
    matches = {"jpg": head.startswith(b"\xff\xd8\xff"), "png": head.startswith(b"\x89PNG\r\n\x1a\n"),
               "gif": head.startswith((b"GIF87a", b"GIF89a")), "webp": head[:4] == b"RIFF" and head[8:12] == b"WEBP"}
    if not matches.get(ext):
        raise ValueError("归档图片的内容与格式不符")


def complete(directory, day):
    article = directory / f"{day}.md"
    if day < FIRST_ISSUE:
        return article.is_file()
    try:
        state, name = inspect_edition(article.read_text(encoding="utf-8"), day)
        if name:
            with (directory / name).open("rb") as image:
                check_image(name, image.read(12))
        return state != "pending"
    except (OSError, ValueError):
        return False


def save_edition(day, markdown, data, directory, keep_text=False):
    state, name = inspect_edition(markdown, day)
    article = directory / f"{day}.md"
    if day >= FIRST_ISSUE and article.is_file() and (keep_text or state == "pending"):
        old = article.read_text(encoding="utf-8")
        if is_edition(old, day):
            old_stories = archive_stories(old, day)
            new_stories = archive_stories(markdown, day)
            same_lead = [s["url"] for s in old_stories[:1]] == [s["url"] for s in new_stories[:1]]
            if keep_text:
                if not same_lead:
                    raise ValueError("生成期间头条已更新，请用新头条重试选图")
                markdown = with_cover(old, cover_section(markdown)[1].strip())
            if state == "pending" and same_lead and complete(directory, day):
                _, name = inspect_edition(old, day)
                markdown = with_cover(markdown, cover_section(old)[1].strip())
                data = (directory / name).read_bytes()
    if name:
        if not data:
            raise ValueError("缺少本期原图文件")
        check_image(name, data[:12])
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        stage = Path(tmp)
        (stage / article.name).write_text(markdown, encoding="utf-8")
        if name:
            (stage / name).write_bytes(data)
            if (directory / name).is_file():
                shutil.copyfile(directory / name, stage / "previous")
            (stage / name).replace(directory / name)
        try:
            (stage / article.name).replace(article)
        except OSError:
            if name:
                if (stage / "previous").exists():
                    (stage / "previous").replace(directory / name)
                else:
                    (directory / name).unlink(missing_ok=True)
            raise
    if day >= FIRST_ISSUE:
        for ext in EXTENSIONS.values():
            stale = article.with_suffix("." + ext)
            if stale.name != name:
                stale.unlink(missing_ok=True)
    return article


def copy_edition(day, source, destination, keep_text=False):
    incoming = (source / f"{day}.md").read_text(encoding="utf-8")
    _, name = inspect_edition(incoming, day)
    data = (source / name).read_bytes() if name else None
    return save_edition(day, incoming, data, destination, keep_text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="校验并复制本期 Markdown 和引用的原图")
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--keep-text", action="store_true")
    args = parser.parse_args()
    copy_edition(args.day, args.source, args.destination, args.keep_text)
