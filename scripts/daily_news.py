"""Generate one dated Chinese AI news digest using the DeepCode CLI."""

import argparse
from datetime import date, datetime, timedelta
from html import escape
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

from . import source_cover, wechat
from .deepcode_cli import latest_deepcode
from .news_sources import BEIJING, collect_leads
from .publication_time import publisher_timestamp


ROOT = Path(__file__).resolve().parents[1]


def report_date(requested, anchor=None):
    if requested:
        day = date.fromisoformat(requested)
        if day.isoformat() != requested:
            raise ValueError("日报日期格式应为 YYYY-MM-DD")
        return day
    now = datetime.fromisoformat(anchor.replace("Z", "+00:00")) if anchor else datetime.now(BEIJING)
    if now.tzinfo is None:
        raise ValueError("运行时间需要包含时区")
    return now.astimezone(BEIJING).date() - timedelta(days=1)


def source_key(url):
    if not isinstance(url, str) or re.search(r"[\s<>\\]", url):
        return None
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
        return None
    return (parts.scheme, parts.netloc.lower(), parts.path.rstrip("/"), parts.query)


def read_run(events, require_fetch=True, evidence=None):
    """Bind each cited URL to a successful fetch in this particular DeepCode turn."""
    requests = {}
    fetched = set()
    report = None
    for line in events:
        item = json.loads(line)["item"]
        kind, payload = item["kind"], item["payload"]
        if kind == "tool.started" and payload["tool_name"] == "fetch_url":
            arguments = payload["arguments"]
            if isinstance(arguments, dict):
                url = arguments.get("url")
                requests[payload["tool_call_id"]] = url
                if evidence is not None and (key := source_key(url)):
                    evidence.setdefault(key, "")
        elif kind == "tool.finished" and payload["result"]["status"] == "success":
            url = requests.pop(payload["tool_call_id"], None)
            if url and (key := source_key(url)):
                fetched.add(key)
                if evidence is not None:
                    evidence[key] = json.dumps(payload["result"], ensure_ascii=False)
        elif kind == "print.result":
            report = payload
    if not report or report.get("status") != "finished":
        raise ValueError((report or {}).get("error") or "DeepCode 没有返回完整结果")
    if require_fetch and not fetched:
        raise ValueError("DeepCode 未成功读取新闻来源，请检查联网工具和 API 配置后补跑")
    answer = report["result"].strip()
    # Some models wrap even a JSON-only answer in a Markdown code fence.
    fenced = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n```", answer, re.DOTALL | re.IGNORECASE)
    return json.loads(fenced.group(1) if fenced else answer), fetched


def published_day(value):
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return date.fromisoformat(value)
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("发布时间缺少时区")
    return stamp.astimezone(BEIJING).date()


def plain_text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("缺少标题、摘要或来源名称")
    text = escape(" ".join(value.split()), quote=False)
    return re.sub(r"([\\`*_~\[\]|])", r"\\\1", text)


def render(day, answer, fetched, lookup_time=None):
    if not isinstance(answer, dict):
        raise ValueError("日报结果应为 JSON 对象")
    if answer.get("error"):
        raise ValueError(str(answer["error"]))
    items = answer.get("items")
    if answer.get("date") != day.isoformat() or not isinstance(items, list):
        raise ValueError("日报日期或条目格式错误")
    sections = []
    titles, urls = set(), set()
    for index, item in enumerate(items, start=1):
        try:
            url = item["url"]
            key = source_key(url)
            if key not in fetched:
                raise ValueError("原文链接未经本次抓取核实")
            timestamp = lookup_time(url) if lookup_time else None
            if published_day(timestamp or item["published"]) != day:
                raise ValueError("原文发布时间不在当日窗口内")
            title = plain_text(item["title"])
            summary = plain_text(item["summary"])
            source = plain_text(item["source"])
        except (KeyError, TypeError, ValueError) as error:
            print(f"略过第 {index} 条候选：{error}", file=sys.stderr)
            continue
        if title in titles or key in urls:
            continue
        titles.add(title)
        urls.add(key)
        sections.append(f"## {len(sections) + 1}. {title}\n\n{summary}\n\n来源 · [{source}](<{url}>)")
        if len(sections) == 10:
            break
    if items and not sections:
        raise ValueError("所有候选均未通过日期和来源校验")
    heading = f"# AI 新闻日报 · {day.isoformat()}\n\n北京时间 · 共 {len(sections)} 条"
    body = "\n\n".join(sections) or "当天核对的来源中没有可收录的 AI 新闻。"
    return f"{heading}\n\n{body}\n"


def ask_deepcode(binary, prompt, data, *, research, evidence=None):
    online = research or evidence is not None
    with tempfile.TemporaryDirectory() as workspace, tempfile.TemporaryFile(mode="w+", encoding="utf-8") as events:
        process = subprocess.run(
            [
                binary, "-p", prompt, "--new", "--permission-mode", "default",
                "--output-format", "stream-json", "--timeout", "900" if research else "240",
            ],
            cwd=workspace,
            env={**os.environ, "DEEP_CODE_APPROVAL_AUTO_ALLOW": "web_search,fetch_url" if online else ""},
            input=json.dumps(data, ensure_ascii=False),
            encoding="utf-8",
            stdout=events,
        )
        events.seek(0)
        result = read_run(events, require_fetch=research, evidence=evidence)
        process.check_returncode()
        return result


def generate(day, binary):
    prompt = (ROOT / "prompts/daily-news.md").read_text(encoding="utf-8")
    tomorrow = day + timedelta(days=1)
    prompt = prompt.replace("{{date}}", day.isoformat()).replace("{{next_date}}", tomorrow.isoformat())
    leads = collect_leads(day)
    print(f"已找到 {len(leads)} 条带发布时间的线索，DeepCode 正在检索和核实原文", file=sys.stderr)
    answer, fetched = ask_deepcode(binary, prompt, leads, research=True)
    feed_times = {source_key(lead["url"]): lead["published"] for lead in leads}

    def lookup_time(url):
        return feed_times.get(source_key(url)) or publisher_timestamp(url)

    return render(day, answer, fetched, lookup_time)


def archive(day, markdown, directory):
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{day.isoformat()}.md"
    with tempfile.TemporaryDirectory(dir=directory) as stage:
        staged = Path(stage) / target.name
        staged.write_text(markdown, encoding="utf-8")
        staged.replace(target)
    return target


def edit_for_wechat(day, stories, binary):
    if not stories:
        return wechat.format_article(day, stories, {"items": []}, plain_text)
    print(f"DeepCode 正在编辑 {len(stories)} 条已核验的新闻", file=sys.stderr)
    prompt = (ROOT / "prompts/wechat.md").read_text(encoding="utf-8")
    data = {"date": str(day), "items": stories}
    for attempt in range(2):
        edit, _ = ask_deepcode(binary, prompt, data, research=False)
        try:
            return wechat.format_article(day, stories, edit, plain_text)
        except ValueError as error:
            if attempt:
                raise
            print(f"请求 DeepCode 修改编辑稿：{error}", file=sys.stderr)
            prompt += f"\n请修正上一稿的问题：{error}"


def select_cover(lead, binary):
    prompt = (ROOT / "prompts/source-cover.md").read_text(encoding="utf-8")
    data = {"lead": lead}
    candidates = {}
    page = None
    supplied = set()
    try:
        page = source_cover.page_images(lead["url"])
        candidates = page.images
        data["page_images"] = list(candidates.values())[:80]
        data["source_text"] = page.excerpt()
        data["publisher_links"] = page.usage_links()
        if data["source_text"]:
            supplied.add(source_key(lead["url"]))
    except source_cover.READ_ERRORS as error:
        print(f"未能提取头条网页图片索引，交由 DeepCode 读取原文：{error}", file=sys.stderr)
    print(f"DeepCode 正在头条原文中选图：{lead['url']}", file=sys.stderr)
    evidence = {}
    visited = set()
    for attempt in range(2):
        try:
            answer, fetched = ask_deepcode(binary, prompt, data, research=False, evidence=evidence)
            visited.update(fetched)
            if not isinstance(answer, dict):
                raise ValueError("选图结果应为 JSON 对象")
            lead_key = source_key(lead["url"])
            if lead_key not in evidence:
                raise ValueError("本轮没有通过 fetch_url 打开头条原文")
            if "read_url" in answer and attempt == 0:
                url = source_cover.https_url(answer["read_url"])
                if page is None or url not in page.links:
                    raise ValueError("申请读取的使用说明不在头条原文中")
                excerpt = source_cover.page_images(url).excerpt()
                if not excerpt:
                    raise ValueError("使用说明没有可读正文")
                data["requested_page"] = {"url": url, "text": excerpt}
                supplied.add(source_key(url))
                print(f"已按 DeepCode 的请求提供发布方使用说明：{url}", file=sys.stderr)
                continue
            if "cover" not in answer:
                raise ValueError("没有返回 cover 字段")
            if answer["cover"] is None:
                reason = answer.get("reason")
                if not isinstance(reason, str) or not reason.strip():
                    raise ValueError("缺少待补图原因")
                status = "已读取头条" if lead_key in visited else "头条读取失败"
                if lead_key in supplied:
                    status = "已提供头条正文"
                print(f"待补图（{status}）：{' '.join(reason.split())[:400]}", file=sys.stderr)
                return None
            cover = source_cover.verify(answer["cover"], lead, candidates, visited | supplied, evidence, source_key)
            print(f"已核验原图：{cover.image_url}（署名：{cover.credit}）", file=sys.stderr)
            print(f"图片使用依据：{cover.rights_basis} {cover.rights_url}", file=sys.stderr)
            return cover
        except (*source_cover.READ_ERRORS, subprocess.SubprocessError) as error:
            if attempt:
                print(f"待补图：{error}", file=sys.stderr)
            else:
                data["previous_error"] = str(error)
                print(f"请求 DeepCode 重新核对选图：{error}", file=sys.stderr)
    return None


def main():
    parser = argparse.ArgumentParser(description="生成指定日期的中文 AI 新闻日报，默认取北京时间昨天")
    parser.add_argument("date", nargs="?", help="YYYY-MM-DD")
    parser.add_argument("--plan", choices=("missing", "regenerate"), help="只输出本期需要生成的日期")
    parser.add_argument("--from-archive", action="store_true", help="沿用已归档条目和原文，保留公众号正文并重新选图")
    args = parser.parse_args()
    day = report_date(args.date, os.environ.get("AI_NEWS_RUN_CREATED_AT"))
    directory = ROOT / "daily"
    if args.plan:
        if args.plan == "regenerate" or not wechat.complete(directory, day):
            print(day.isoformat())
        return
    target = directory / f"{day}.md"
    if args.from_archive and (day < wechat.FIRST_ISSUE or not target.is_file()):
        raise ValueError("请指定已归档的公众号期次（自 2026-12-10 起）")
    with latest_deepcode() as binary:
        if day < wechat.FIRST_ISSUE:
            target = archive(day, generate(day, binary), directory)
        else:
            if args.from_archive or (target.is_file() and not wechat.complete(directory, day)):
                markdown = target.read_text(encoding="utf-8")
            else:
                markdown = generate(day, binary)
            stories = wechat.archive_stories(markdown, day)
            article = markdown if wechat.is_edition(markdown, day) else edit_for_wechat(day, stories, binary)
            cover = select_cover(stories[0], binary) if stories else None
            block = wechat.cover_text(day, cover, plain_text) if cover else (wechat.PENDING if stories else wechat.EMPTY)
            target = wechat.save_edition(day, wechat.with_cover(article, block), cover.data if cover else None, directory)
    print(target.relative_to(ROOT))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"生成日报失败：{error}")
