"""Prepare one WeChat article and its shared cover/opening image."""

from datetime import date
from html import unescape
from pathlib import Path
import re
import shutil
import tempfile


FIRST_ISSUE = date(2026, 12, 10)
PANELS = {"research": (0, 0), "creative": (1, 0), "hardware": (0, 1), "industry": (1, 1)}
FONTS = (
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2),
    ("/System/Library/Fonts/STHeiti Medium.ttc", 0),
    ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
)
ENTRY = re.compile(
    r"^## (\d+)(?:\. |｜)([^\n]+)\n\n(.+?)\n\n来源 · \[([^\n]+)\]\(<(https?://[^\s<>]+)>\)$",
    re.MULTILINE | re.DOTALL,
)


def issue_number(day):
    return (day - FIRST_ISSUE).days + 1


def complete(directory, day):
    article = directory / f"{day}.md"
    if day < FIRST_ISSUE or not article.is_file():
        return article.is_file()
    cover = article.with_suffix(".png")
    if not cover.is_file():
        return False
    with cover.open("rb") as stream, article.open(encoding="utf-8") as text:
        return stream.read(8) == b"\x89PNG\r\n\x1a\n" and text.readline().startswith(f"# AI爱好者日报 #{issue_number(day)}：")


def archive_stories(markdown, day):
    count = re.search(r"共 (\d+) 条", markdown)
    if not count or day.isoformat() not in markdown.split("\n## ", 1)[0]:
        raise ValueError("归档日期或条目数无法识别")

    def original(text):
        return unescape(re.sub(r"\\([\\`*_~\[\]|])", r"\1", text))

    stories = []
    for match in ENTRY.finditer(markdown):
        number, title, summary, source, url = match.groups()
        if int(number) != len(stories) + 1:
            raise ValueError("归档条目序号不连续")
        stories.append(dict(id=int(number), title=original(title), summary=original(summary),
                            source=original(source), url=url))
    if len(stories) != int(count[1]) or len(stories) > 10:
        raise ValueError("归档中的条目或来源不完整")
    return stories


def format_article(day, stories, edit, plain_text):
    if not isinstance(edit, dict) or not isinstance(edit.get("theme"), str) or edit["theme"] not in PANELS:
        raise ValueError("编辑结果缺少题图类别")
    items = edit.get("items")
    if not isinstance(items, list) or len(items) != len(stories):
        raise ValueError("编辑结果条数与归档不符")
    if not isinstance(edit.get("cover_line"), str):
        raise ValueError("编辑结果缺少题图短标题")
    caption = " ".join(edit["cover_line"].split())
    if not 1 <= len(caption) <= 32:
        raise ValueError("题图短标题为空或过长")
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
        summary = plain_text(raw_summary)
        if len(" ".join(raw_summary.split())) > 105:
            raise ValueError(f"第 {item['id']} 条仍太长，请只保留核心变化和一个细节")
        if not sections:
            headline = title
        sections.append(f"## {item['id']:02d}｜{title}\n\n{summary}\n\n来源 · "
                        f"[{plain_text(source['source'])}](<{source['url']}>)")
    top = (f"# AI爱好者日报 #{issue_number(day)}：{headline}\n\n"
           f"![{plain_text(caption)}]({day}.png)\n\n"
           f"{day} · 北京时间 · 共 {len(stories)} 条 · AI 插画")
    return "\n\n".join([top, *sections]) + "\n"


def draw_cover(day, edit, artwork, destination):
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    with Image.open(artwork) as sheet:
        w, h = sheet.width // 2, sheet.height // 2
        x, y = PANELS[edit["theme"]]
        tile = sheet.crop((x*w + 2, y*h + 2, (x+1)*w - 2, (y+1)*h - 4)).convert("RGB")
        paper = sheet.crop((0, int(h * 0.81), w, int(h * 0.93))).convert("RGB")
    canvas = Image.new("RGB", (1200, 600))
    strip = paper.resize((canvas.width, round(paper.height * canvas.width / w)), Image.Resampling.LANCZOS)
    for row, top in enumerate(range(0, canvas.height, strip.height)):
        canvas.paste(strip if row % 2 == 0 else ImageOps.flip(strip), (0, top))
    motif = ImageOps.contain(tile, (1000, 600), method=Image.Resampling.LANCZOS)
    fade = [min(255, x * 12, (motif.width - 1 - x) * 12) for x in range(motif.width)]
    mask = Image.frombytes("L", (motif.width, 1), bytes(fade)).resize(motif.size)
    canvas.paste(motif, ((canvas.width - motif.width) // 2, 0), mask)
    draw = ImageDraw.Draw(canvas)
    font_path, face = next(((p, i) for p, i in FONTS if Path(p).is_file()), (None, 0))
    if not font_path:
        raise OSError("题图需要中文字体。Ubuntu 请安装 fonts-noto-cjk")
    caption = " ".join(edit["cover_line"].split())
    for size in range(48, 17, -2):
        title_font = ImageFont.truetype(font_path, size, index=face)
        if draw.textlength(caption, font=title_font) <= 650:
            break
    draw.text((600, 475), caption, font=title_font, fill="#142f36", anchor="mm")
    folio = f"AI爱好者日报  /  {issue_number(day):03d}      {day:%Y.%m.%d}"
    draw.text((600, 535), folio, font=ImageFont.truetype(font_path, 22, index=face), fill="#405957", anchor="mm")
    canvas.save(destination, format="PNG", optimize=True)


def save_edition(day, markdown, edit, directory, artwork):
    directory.mkdir(parents=True, exist_ok=True)
    article = directory / f"{day}.md"
    cover = article.with_suffix(".png")
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        staged = Path(tmp)
        (staged / article.name).write_text(markdown, encoding="utf-8")
        draw_cover(day, edit, artwork, staged / cover.name)
        previous_cover = staged / "previous.png"
        if cover.exists():
            shutil.copyfile(cover, previous_cover)
        (staged / cover.name).replace(cover)
        try:
            (staged / article.name).replace(article)
        except OSError:
            if previous_cover.exists():
                previous_cover.replace(cover)
            else:
                cover.unlink(missing_ok=True)
            raise
    return article
